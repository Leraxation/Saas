"""First-run setup: creates the first admin and exactly one auditor from the environment.

Run with `python -m app.seed`. It does nothing once any user exists.
"""

import sys
import uuid

from pydantic import EmailStr, Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import build_engine, build_session_factory
from app.models import User
from app.security.audit import Action, AuditSource, AuditTrail
from app.security.authentication import hash_setup_token, normalise_email
from app.security.passwords import is_valid_hash
from app.security.permissions import Role


class SeedSettings(BaseSettings):
    """The two first accounts. Each needs a password hash or a one-time setup token."""

    model_config = SettingsConfigDict(
        env_file=".env", extra="ignore", env_ignore_empty=True, hide_input_in_errors=True
    )

    admin_email: EmailStr
    admin_password_hash: SecretStr | None = None
    admin_setup_token: SecretStr | None = Field(default=None, min_length=32)
    auditor_email: EmailStr
    auditor_password_hash: SecretStr | None = None
    auditor_setup_token: SecretStr | None = Field(default=None, min_length=32)

    @model_validator(mode="after")
    def check_credentials(self) -> "SeedSettings":
        """Require one usable credential per account and two different people."""
        if normalise_email(self.admin_email) == normalise_email(self.auditor_email):
            raise ValueError("the admin and the auditor must be different accounts")
        for role in (Role.ADMIN, Role.AUDITOR):
            password_hash, token = self.credentials(role)
            if (password_hash is None) == (token is None):
                raise ValueError(f"set exactly one of the {role} password hash and setup token")
            if password_hash and not is_valid_hash(password_hash):
                raise ValueError(f"the {role} password hash is not a valid argon2id hash")
        return self

    def credentials(self, role: Role) -> tuple[str | None, str | None]:
        """Return the password hash and setup token configured for a seeded role."""
        password_hash = getattr(self, f"{role}_password_hash")
        token = getattr(self, f"{role}_setup_token")
        return (
            password_hash.get_secret_value() if password_hash else None,
            token.get_secret_value() if token else None,
        )


def seed(db: Session, trail: AuditTrail, accounts: SeedSettings) -> bool:
    """Create the first accounts. Return False if the system was already set up."""
    if db.scalar(select(func.count()).select_from(User)):
        return False
    trail.initialise(db)
    source = AuditSource(trail, None, "system", request_id=str(uuid.uuid4()), source_ip=None)
    source.record(db, Action.SYSTEM_SEED)
    for role, email in ((Role.ADMIN, accounts.admin_email), (Role.AUDITOR, accounts.auditor_email)):
        password_hash, token = accounts.credentials(role)
        user = User(
            email=normalise_email(email),
            role=role,
            password_hash=password_hash,
            setup_token_hash=hash_setup_token(token) if token else None,
        )
        db.add(user)
        db.flush()
        source.record(db, Action.USER_CREATE, "user", user.id)
    db.commit()
    return True


def main() -> None:
    """Seed the configured database."""
    settings = get_settings()
    engine = build_engine(settings.database_url)
    trail = AuditTrail(settings.audit_anchor_key.get_secret_value().encode())
    with build_session_factory(engine)() as db:
        created = seed(db, trail, SeedSettings())
    message = "Created the first admin and auditor." if created else "Already set up."
    sys.stdout.write(message + "\n")


if __name__ == "__main__":
    main()
