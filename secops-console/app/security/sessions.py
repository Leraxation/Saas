"""Server-side sessions. The cookie holds a random value; the database holds its hash."""

import hashlib
import secrets
from datetime import timedelta
from enum import StrEnum

from fastapi import Response
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, joinedload

from app import clock
from app.config import Settings
from app.models import User, UserSession

TOKEN_PREFIX = "sos_"  # noqa: S105  (lets the redaction filter recognise a leaked value)
_TOUCH_INTERVAL = timedelta(minutes=1)


class Stage(StrEnum):
    """How far through sign-in a session is. Only ACTIVE sessions can use the app."""

    MFA_VERIFY = "mfa_verify"
    MFA_ENROLL = "mfa_enroll"
    ACTIVE = "active"


def cookie_name(settings: Settings) -> str:
    """Return the session cookie name, locked to this host when TLS is in use."""
    return "__Host-secops_session" if settings.behind_tls else "secops_session"


def set_cookie(response: Response, settings: Settings, name: str, value: str) -> None:
    """Set an HttpOnly, SameSite=Strict cookie."""
    response.set_cookie(
        name,
        value,
        max_age=settings.session_absolute_hours * 3600,
        httponly=True,
        samesite="strict",
        secure=settings.behind_tls,
        path="/",
    )


def _hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode()).hexdigest()


def create_session(db: Session, user: User, stage: Stage) -> str:
    """Create a session and return the raw cookie value, which is not stored."""
    raw_token = TOKEN_PREFIX + secrets.token_urlsafe(32)
    now = clock.utcnow()
    db.add(
        UserSession(
            token_hash=_hash(raw_token),
            user_id=user.id,
            stage=stage,
            created_at=now,
            last_seen_at=now,
        )
    )
    db.flush()
    return raw_token


def load_session(db: Session, settings: Settings, raw_token: str | None) -> UserSession | None:
    """Return the live session for a cookie, or None if it is unknown, expired, or disabled."""
    if not raw_token:
        return None
    query = select(UserSession).where(UserSession.token_hash == _hash(raw_token))
    session = db.scalar(query.options(joinedload(UserSession.user)))
    if session is None or not session.user.is_active:
        return None
    now = clock.utcnow()
    idle_limit = session.last_seen_at + timedelta(minutes=settings.session_idle_minutes)
    absolute_limit = session.created_at + timedelta(hours=settings.session_absolute_hours)
    if now >= min(idle_limit, absolute_limit):
        db.delete(session)
        db.commit()
        return None
    if now - session.last_seen_at >= _TOUCH_INTERVAL:
        session.last_seen_at = now
        db.commit()
    return session


def revoke_session(db: Session, raw_token: str | None) -> None:
    """Delete one session."""
    if raw_token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _hash(raw_token)))


def revoke_user_sessions(db: Session, user_id: int) -> None:
    """Sign a user out everywhere."""
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))
