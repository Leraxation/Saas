"""Reading the audit log: filtering it and exporting it to files with stable bytes."""

import csv
import hashlib
import io
import json
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta

from sqlalchemy import Select, func, select
from sqlalchemy.orm import Session

from app.models import AuditRecord, User
from app.schemas.audit import AuditFilter, ExportQuery
from app.security.audit import record_body
from app.security.authentication import normalise_email

_COLUMNS = [column.key for column in AuditRecord.__table__.columns]
_BATCH_SIZE = 1000


@dataclass(frozen=True)
class ExportFile:
    """An export and the checksum of its exact bytes."""

    content: bytes
    checksum: str
    name: str
    media_type: str


def _start_of(day: date) -> datetime:
    return datetime.combine(day, time.min, tzinfo=UTC)


def filtered_records(filters: AuditFilter) -> Select[tuple[AuditRecord]]:
    """Return the query for the entries that match the filters."""
    statement = select(AuditRecord)
    if filters.actor:
        statement = statement.where(_matches_actor(filters.actor))
    if filters.action:
        statement = statement.where(AuditRecord.action == filters.action)
    if filters.outcome:
        statement = statement.where(AuditRecord.outcome == filters.outcome)
    if filters.date_from:
        statement = statement.where(AuditRecord.timestamp >= _start_of(filters.date_from))
    if filters.date_to:
        end = _start_of(filters.date_to + timedelta(days=1))
        statement = statement.where(AuditRecord.timestamp < end)
    return statement


def _matches_actor(actor: str):  # noqa: ANN202  (SQLAlchemy's expression type adds nothing here)
    if actor.isascii() and actor.isdigit() and len(actor) < 10:
        return AuditRecord.actor_id == int(actor)
    user = select(User.id).where(User.email == normalise_email(actor)).scalar_subquery()
    return AuditRecord.actor_id == user


def actor_emails(db: Session, records: Iterable[AuditRecord]) -> dict[int, str]:
    """Return the email for each actor on a page of entries."""
    ids = {record.actor_id for record in records if record.actor_id is not None}
    return {user_id: email for user_id, email in db.execute(_emails_query(ids))}


def _emails_query(ids: set[int]) -> Select[tuple[int, str]]:
    return select(User.id, User.email).where(User.id.in_(ids))


def newest_id(db: Session) -> int:
    """Return the ID of the latest entry."""
    return db.scalar(select(func.max(AuditRecord.id))) or 0


def build_export(db: Session, query: ExportQuery) -> ExportFile:
    """Build an export. The same query always gives the same bytes, because rows never change."""
    statement = filtered_records(query).where(AuditRecord.id <= query.through)
    records = db.scalars(
        statement.order_by(AuditRecord.id).execution_options(yield_per=_BATCH_SIZE)
    )
    rows = ({**record_body(record), "hash": record.hash} for record in records)
    content = _to_csv(rows) if query.format == "csv" else _to_json(rows)
    checksum = hashlib.sha256(content).hexdigest()
    media_type = "text/csv; charset=utf-8" if query.format == "csv" else "application/json"
    return ExportFile(content, checksum, f"audit-log-{checksum[:12]}.{query.format}", media_type)


def _to_csv(rows: Iterable[dict[str, object]]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=_COLUMNS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue().encode()


def _to_json(rows: Iterable[dict[str, object]]) -> bytes:
    return (json.dumps(list(rows), indent=2) + "\n").encode()
