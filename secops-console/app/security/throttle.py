"""Counts attempts in the database, so limits hold across processes and restarts."""

import hashlib
import hmac
from dataclasses import dataclass
from datetime import timedelta

from fastapi import HTTPException, Request
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.db import DbSession, lock_for_transaction
from app.models import SystemSettings, ThrottleEvent, UserSession


@dataclass(frozen=True)
class Attempt:
    """An accepted attempt and how many more fit in the window."""

    event_id: int
    remaining: int


def _key(settings: Settings, scope: str, value: str) -> str:
    """Hash the subject, because people sometimes type passwords into the email field."""
    message = f"{scope}:{value.strip().lower()}".encode()
    return hmac.new(settings.derive_key("throttle"), message, hashlib.sha256).hexdigest()


def _begin(db: Session, key: str, limit: int, window: timedelta) -> Attempt | None:
    """Count an attempt before it runs, so parallel requests cannot slip past the limit."""
    lock_for_transaction(db, key)
    now = clock.utcnow()
    query = select(func.count()).where(
        ThrottleEvent.key == key, ThrottleEvent.occurred_at > now - window
    )
    used = db.scalar(query) or 0
    if used >= limit:
        db.commit()
        return None
    event = ThrottleEvent(key=key, occurred_at=now)
    db.add(event)
    db.commit()
    return Attempt(event.id, limit - used - 1)


def begin_account_attempt(db: Session, settings: Settings, email: str) -> Attempt | None:
    """Reserve one credential attempt for an account, or return None while it is locked."""
    limits = db.get_one(SystemSettings, 1)
    window = timedelta(minutes=limits.lockout_window_minutes)
    return _begin(db, _key(settings, "account", email), limits.lockout_threshold, window)


def release_attempt(db: Session, attempt: Attempt) -> None:
    """Stop counting an attempt whose credential was correct."""
    db.execute(delete(ThrottleEvent).where(ThrottleEvent.id == attempt.event_id))


def clear_account_attempts(db: Session, settings: Settings, email: str) -> None:
    """Forget an account's failures after a complete sign-in."""
    key = _key(settings, "account", email)
    db.execute(delete(ThrottleEvent).where(ThrottleEvent.key == key))


def limit_by_ip(request: Request, db: DbSession) -> None:
    """Dependency that limits how often one address can call credential endpoints."""
    settings: Settings = request.app.state.settings
    address = request.client.host if request.client else "unknown"
    key = _key(settings, "address", address)
    if _begin(db, key, settings.rate_limit_per_minute, timedelta(minutes=1)) is None:
        raise HTTPException(429, headers={"Retry-After": "60"})


def purge_expired(db: Session) -> None:
    """Apply the retention setting to old sessions and attempts. Audit rows are never purged."""
    cutoff = clock.utcnow() - timedelta(days=db.get_one(SystemSettings, 1).retention_days)
    db.execute(delete(ThrottleEvent).where(ThrottleEvent.occurred_at < cutoff))
    db.execute(delete(UserSession).where(UserSession.last_seen_at < cutoff))
