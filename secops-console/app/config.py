"""Application configuration, read only from environment variables (or a local .env file)."""

import hashlib
import hmac
from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

LongSecret = Annotated[SecretStr, Field(min_length=32)]


class Settings(BaseSettings):
    """Runtime settings. Secrets have no defaults, so a missing one stops startup."""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore", hide_input_in_errors=True)

    database_url: str
    secret_key: LongSecret
    audit_anchor_key: LongSecret

    behind_tls: bool = True
    audit_ip_mode: Literal["truncate", "hash"] = "truncate"
    breached_password_check: bool = False

    session_idle_minutes: int = Field(default=30, ge=1)
    session_absolute_hours: int = Field(default=8, ge=1)
    rate_limit_per_minute: int = Field(default=20, ge=1)

    def derive_key(self, purpose: str) -> bytes:
        """Derive an independent 32-byte key for one purpose from the main secret."""
        secret = self.secret_key.get_secret_value().encode()
        return hmac.digest(secret, purpose.encode(), hashlib.sha256)


@lru_cache
def get_settings() -> Settings:
    """Load settings once per process."""
    return Settings()
