"""Time-based one-time passwords (RFC 6238), with secrets encrypted at rest."""

import base64
import hmac

import pyotp
import segno
from cryptography.fernet import Fernet
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.models import User

ISSUER = "SecOps Console"
_STEP_SECONDS = 30


def _cipher(settings: Settings) -> Fernet:
    return Fernet(base64.urlsafe_b64encode(settings.derive_key("mfa-encryption")))


def pending_secret(db: Session, settings: Settings, user: User) -> str:
    """Return the secret being enrolled, creating it the first time."""
    if user.mfa_secret_encrypted is None:
        encrypted = _cipher(settings).encrypt(pyotp.random_base32().encode())
        user.mfa_secret_encrypted = encrypted.decode()
        db.flush()
    return _decrypt(settings, user)


def _decrypt(settings: Settings, user: User) -> str:
    if user.mfa_secret_encrypted is None:
        raise ValueError("the user has no MFA secret")
    return _cipher(settings).decrypt(user.mfa_secret_encrypted.encode()).decode()


def qr_svg(secret: str, email: str) -> str:
    """Return an inline SVG QR code for authenticator apps."""
    uri = pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=ISSUER)
    return segno.make(uri).svg_inline(omitsize=True, dark="#000", light="#fff")


def accept_code(db: Session, settings: Settings, user: User, code: str) -> bool:
    """Check a code, allowing one step of clock drift and refusing any reuse."""
    totp = pyotp.TOTP(_decrypt(settings, user))
    current_step = int(clock.utcnow().timestamp()) // _STEP_SECONDS
    submitted = code.replace(" ", "").encode()
    for step in (current_step, current_step - 1, current_step + 1):
        if hmac.compare_digest(totp.at(step * _STEP_SECONDS).encode(), submitted):
            return _claim_step(db, user, step)
    return False


def _claim_step(db: Session, user: User, step: int) -> bool:
    """Mark a step used in one atomic statement, so two requests cannot share a code."""
    unused = or_(User.mfa_last_step.is_(None), User.mfa_last_step < step)
    claim = update(User).where(User.id == user.id, unused).values(mfa_last_step=step)
    return db.execute(claim).rowcount == 1


def clear(user: User) -> None:
    """Remove a user's authenticator."""
    user.mfa_secret_encrypted = None
    user.mfa_enabled = False
    user.mfa_last_step = None
