"""Password hashing, policy, and the optional breached-password check."""

import hashlib
import logging
from functools import lru_cache

import httpx
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

MIN_LENGTH = 12
MAX_LENGTH = 128  # bounds the hashing work one request can cause
_BREACH_API = "https://api.pwnedpasswords.com/range/"

logger = logging.getLogger("secops.passwords")
_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    """Return an argon2id hash."""
    return _hasher.hash(password)


@lru_cache(maxsize=1)
def _placeholder_hash() -> str:
    return _hasher.hash("placeholder for accounts that cannot sign in")


def verify_password(stored_hash: str | None, password: str) -> bool:
    """Check a password. A missing hash costs the same time and always fails."""
    try:
        _hasher.verify(stored_hash or _placeholder_hash(), password)
    except (VerificationError, InvalidHashError):
        return False
    return bool(stored_hash)


def is_valid_hash(value: str) -> bool:
    """Return whether a value is a complete argon2id hash."""
    try:
        _hasher.check_needs_rehash(value)
    except InvalidHashError:
        return False
    return value.startswith("$argon2id$")


def policy_problem(password: str, check_breaches: bool) -> str | None:
    """Return why a new password is not acceptable, or None when it is."""
    if not MIN_LENGTH <= len(password) <= MAX_LENGTH:
        return f"Use between {MIN_LENGTH} and {MAX_LENGTH} characters."
    if check_breaches and is_breached(password):
        return "This password has appeared in a known data breach. Choose another."
    return None


def is_breached(password: str) -> bool:
    """Ask Have I Been Pwned, sending only the first five characters of the SHA-1 hash.

    An unreachable service does not block the user; it is logged instead.
    """
    digest = hashlib.sha1(password.encode(), usedforsecurity=False).hexdigest().upper()
    prefix, suffix = digest[:5], digest[5:]
    try:
        response = httpx.get(_BREACH_API + prefix, headers={"Add-Padding": "true"}, timeout=3)
        response.raise_for_status()
    except httpx.HTTPError:
        logger.warning("breach check skipped because the service did not answer")
        return False
    matches = dict(line.split(":", 1) for line in response.text.split() if ":" in line)
    return int(matches.get(suffix, "0")) > 0
