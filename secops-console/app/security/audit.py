"""The hash-chained audit log: writing, verifying, and signing its latest entry."""

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from enum import StrEnum

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import clock
from app.db import lock_for_transaction
from app.models import AuditAnchor, AuditRecord
from app.security.redaction import redact

GENESIS_HASH = "0" * 64
_BATCH_SIZE = 1000
_HASHED_FIELDS = tuple(
    column.key for column in AuditRecord.__table__.columns if column.key != "hash"
)

logger = logging.getLogger("secops.audit")


class Action(StrEnum):
    """Every kind of event the application records."""

    SYSTEM_SEED = "system.seed"
    LOGIN = "auth.login"
    LOGOUT = "auth.logout"
    LOCKOUT = "auth.lockout"
    PASSWORD_VERIFIED = "auth.password_verified"  # noqa: S105
    PASSWORD_SET = "auth.password_set"  # noqa: S105
    MFA_VERIFY = "auth.mfa_verify"
    MFA_ENABLE = "auth.mfa_enable"
    MFA_REMOVE = "auth.mfa_remove"
    ACCESS_DENIED = "access.denied"
    CSRF_REJECTED = "access.csrf_rejected"
    ASSET_CREATE = "asset.create"
    ASSET_UPDATE = "asset.update"
    ASSET_DELETE = "asset.delete"
    FINDING_CREATE = "finding.create"
    FINDING_UPDATE = "finding.update"
    FINDING_DELETE = "finding.delete"
    INCIDENT_CREATE = "incident.create"
    INCIDENT_UPDATE = "incident.update"
    INCIDENT_DELETE = "incident.delete"
    INCIDENT_COMMENT = "incident.comment"
    USER_CREATE = "user.create"
    USER_REINVITE = "user.reinvite"
    USER_ROLE_CHANGE = "user.role_change"
    USER_DEACTIVATE = "user.deactivate"
    SETTINGS_UPDATE = "settings.update"
    AUDIT_VIEW = "audit.view"
    AUDIT_VERIFY = "audit.verify"
    AUDIT_EXPORT = "audit.export"


class Outcome(StrEnum):
    """How a recorded event ended."""

    SUCCESS = "success"
    FAILURE = "failure"
    DENIED = "denied"


@dataclass(frozen=True)
class VerificationResult:
    """The result of checking the whole chain."""

    checked: int
    broken_id: int | None = None
    reason: str | None = None

    @property
    def ok(self) -> bool:
        """Return whether the log is intact."""
        return self.broken_id is None


def record_body(record: AuditRecord) -> dict[str, object]:
    """Return the hashed fields of a record as JSON-ready values."""
    body = {name: getattr(record, name) for name in _HASHED_FIELDS}
    body["timestamp"] = record.timestamp.isoformat(timespec="microseconds")
    return body


def compute_hash(record: AuditRecord) -> str:
    """Return SHA-256 over the canonical JSON of a record, excluding its own hash."""
    canonical = json.dumps(record_body(record), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


class AuditTrail:
    """Writes and verifies the log. Holds the key that signs the latest entry."""

    def __init__(self, anchor_key: bytes) -> None:
        self._key = anchor_key

    def initialise(self, db: Session) -> None:
        """Create the anchor for an empty log. Only the first-run seed calls this."""
        db.add(AuditAnchor(id=1, last_id=0, last_hash=GENESIS_HASH, signature=self._sign(0)))
        db.flush()

    def append(self, db: Session, source: "AuditSource", event: "AuditEvent") -> AuditRecord:
        """Add one entry inside the caller's transaction, which also holds the writer lock."""
        lock_for_transaction(db, "audit_log")
        anchor = self._load_anchor(db)
        trusted = self._signature_valid(anchor)
        record = AuditRecord(
            id=anchor.last_id + 1,
            timestamp=clock.utcnow(),
            actor_id=source.actor_id,
            actor_role=source.actor_role,
            action=event.action,
            target_type=event.target_type,
            target_id=None if event.target_id is None else redact(str(event.target_id)),
            outcome=event.outcome,
            request_id=source.request_id,
            source_ip=source.source_ip,
            prev_hash=anchor.last_hash,
        )
        record.hash = compute_hash(record)
        db.add(record)
        self._advance(anchor, record, trusted)
        db.flush()
        logger.info("audit entry id=%s hash=%s", record.id, record.hash)
        return record

    def verify_chain(self, db: Session) -> VerificationResult:
        """Check every entry and report the first ID that is altered or missing."""
        lock_for_transaction(db, "audit_log")
        anchor = db.get(AuditAnchor, 1, populate_existing=True)
        newest_id = db.scalar(select(func.max(AuditRecord.id))) or 0
        db.commit()  # release the lock so writers are not blocked during the walk
        if anchor is None:
            return VerificationResult(0, newest_id + 1, "the signed latest-entry record is missing")
        result, last_hash = self._walk(db, anchor.last_id)
        if not result.ok:
            return result
        return self._check_end(anchor, newest_id, last_hash, result)

    def _walk(self, db: Session, last_id: int) -> tuple[VerificationResult, str]:
        previous_hash, checked = GENESIS_HASH, 0
        query = select(AuditRecord).where(AuditRecord.id <= last_id).order_by(AuditRecord.id)
        for record in db.scalars(query.execution_options(yield_per=_BATCH_SIZE)):
            expected_id = checked + 1
            if record.id != expected_id:
                reason = "this entry is missing"
                return VerificationResult(checked, expected_id, reason), previous_hash
            if record.prev_hash != previous_hash or record.hash != compute_hash(record):
                reason = "this entry was altered"
                return VerificationResult(checked, record.id, reason), previous_hash
            previous_hash, checked = record.hash, expected_id
        if checked != last_id:
            return VerificationResult(checked, checked + 1, "this entry is missing"), previous_hash
        return VerificationResult(checked), previous_hash

    def _check_end(
        self, anchor: AuditAnchor, newest_id: int, last_hash: str, result: VerificationResult
    ) -> VerificationResult:
        next_id = result.checked + 1
        if not self._signature_valid(anchor):
            reason = "the latest-entry signature is invalid, so entries may be missing from here"
            return VerificationResult(result.checked, next_id, reason)
        if last_hash != anchor.last_hash:
            return VerificationResult(result.checked, result.checked, "this entry was altered")
        if newest_id > anchor.last_id:
            reason = "this entry was not written by the application"
            return VerificationResult(result.checked, next_id, reason)
        return result

    def _load_anchor(self, db: Session) -> AuditAnchor:
        anchor = db.get(AuditAnchor, 1, populate_existing=True)
        if anchor is None:
            raise RuntimeError("the audit log is not initialised; run `python -m app.seed`")
        return anchor

    def _advance(self, anchor: AuditAnchor, record: AuditRecord, trusted: bool) -> None:
        anchor.last_id, anchor.last_hash = record.id, record.hash
        if trusted:
            anchor.signature = self._sign(record.id, record.hash)
        else:
            # Never re-sign after tampering: that would erase the evidence.
            logger.critical("audit anchor signature is invalid at entry id=%s", record.id)

    def _sign(self, last_id: int, last_hash: str = GENESIS_HASH) -> str:
        return hmac.new(self._key, f"{last_id}:{last_hash}".encode(), hashlib.sha256).hexdigest()

    def _signature_valid(self, anchor: AuditAnchor) -> bool:
        expected = self._sign(anchor.last_id, anchor.last_hash)
        return hmac.compare_digest(expected, anchor.signature)


@dataclass(frozen=True)
class AuditEvent:
    """What happened, and to what."""

    action: Action
    target_type: str | None = None
    target_id: str | int | None = None
    outcome: Outcome = Outcome.SUCCESS


@dataclass(frozen=True)
class AuditSource:
    """Who is acting and from where. Bound to a trail so callers can simply record events."""

    trail: AuditTrail
    actor_id: int | None
    actor_role: str
    request_id: str
    source_ip: str | None

    def record(
        self,
        db: Session,
        action: Action,
        target_type: str | None = None,
        target_id: str | int | None = None,
        outcome: Outcome = Outcome.SUCCESS,
    ) -> AuditRecord:
        """Append one event to the log in the current transaction."""
        event = AuditEvent(action, target_type, target_id, outcome)
        return self.trail.append(db, self, event)
