"""Sign-in decisions: passwords, one-time codes, lockout, and one-time setup tokens."""

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.models import User
from app.security import mfa, passwords, throttle
from app.security.audit import Action, AuditSource, Outcome
from app.security.permissions import requires_mfa
from app.security.sessions import Stage
from app.security.throttle import Attempt

SETUP_TOKEN_PREFIX = "sot_"  # noqa: S105  (lets the redaction filter recognise a leaked value)
SETUP_TOKEN_LIFETIME = timedelta(days=7)


def normalise_email(email: str) -> str:
    """Return the form in which emails are stored and compared."""
    return email.strip().lower()


def check_password(
    db: Session, settings: Settings, source: AuditSource, email: str, password: str
) -> User | None:
    """Return the user if the password is right and the account is not locked."""
    user = db.scalar(select(User).where(User.email == normalise_email(email)))
    stored_hash = user.password_hash if user and user.is_active else None
    attempt = throttle.begin_account_attempt(db, settings, email)
    # Always verify, so the time taken does not reveal unknown or locked accounts.
    matches = passwords.verify_password(stored_hash, password)
    if attempt is None or user is None or not matches:
        _record_failure(db, source, Action.LOGIN, user, attempt)
        return None
    throttle.release_attempt(db, attempt)
    return user


def check_code(db: Session, settings: Settings, source: AuditSource, user: User, code: str) -> bool:
    """Check a one-time code. Wrong codes count towards the same lockout as passwords."""
    attempt = throttle.begin_account_attempt(db, settings, user.email)
    if attempt is None or not mfa.accept_code(db, settings, user, code):
        _record_failure(db, source, Action.MFA_VERIFY, user, attempt)
        return False
    throttle.release_attempt(db, attempt)
    source.record(db, Action.MFA_VERIFY, "user", user.id)
    return True


def _record_failure(
    db: Session, source: AuditSource, action: Action, user: User | None, attempt: Attempt | None
) -> None:
    target_id = user.id if user else None
    source.record(db, action, "user", target_id, Outcome.FAILURE)
    if attempt is not None and attempt.remaining == 0:
        source.record(db, Action.LOCKOUT, "user", target_id)
    db.commit()


def next_stage(user: User) -> Stage:
    """Return what a user must do after a correct password."""
    if user.mfa_enabled:
        return Stage.MFA_VERIFY
    return Stage.MFA_ENROLL if requires_mfa(user.role) else Stage.ACTIVE


def complete_sign_in(db: Session, settings: Settings, source: AuditSource, user: User) -> None:
    """Record a finished sign-in and forget earlier failures."""
    throttle.clear_account_attempts(db, settings, user.email)
    throttle.purge_expired(db)
    source.record(db, Action.LOGIN, "user", user.id)


def hash_setup_token(raw_token: str) -> str:
    """Return the stored form of a setup token."""
    return hashlib.sha256(raw_token.strip().encode()).hexdigest()


def issue_setup_token(user: User) -> str:
    """Give a user a new one-time setup token and return it. Only its hash is stored."""
    raw_token = SETUP_TOKEN_PREFIX + secrets.token_urlsafe(32)
    user.setup_token_hash = hash_setup_token(raw_token)
    user.setup_expires_at = clock.utcnow() + SETUP_TOKEN_LIFETIME
    return raw_token


def find_by_setup_token(db: Session, raw_token: str) -> User | None:
    """Return the active user a live setup token belongs to."""
    unexpired = or_(User.setup_expires_at.is_(None), User.setup_expires_at > clock.utcnow())
    query = select(User).where(
        User.setup_token_hash == hash_setup_token(raw_token), User.is_active, unexpired
    )
    return db.scalar(query.with_for_update())


def set_password(user: User, password: str) -> None:
    """Store a new password and use up any setup token."""
    user.password_hash = passwords.hash_password(password)
    user.setup_token_hash = None
    user.setup_expires_at = None
