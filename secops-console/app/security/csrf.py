"""CSRF tokens, derived from a cookie value that other sites cannot read."""

import hashlib
import hmac

from fastapi import Request

FORM_FIELD = "csrf_token"
HEADER = "X-CSRF-Token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


def token_for(key: bytes, binding: str) -> str:
    """Return the token that belongs to a session or visitor cookie."""
    return hmac.new(key, binding.encode(), hashlib.sha256).hexdigest()


async def submitted_token(request: Request) -> str:
    """Read the token from the header or the form body."""
    if request.method in SAFE_METHODS:
        return ""
    header = request.headers.get(HEADER)
    if header is not None:
        return header
    value = (await request.form()).get(FORM_FIELD)
    return value if isinstance(value, str) else ""


def is_valid(key: bytes, binding: str | None, submitted: str) -> bool:
    """Return whether a submitted token matches the cookie it must be bound to."""
    if not binding:
        return False
    return hmac.compare_digest(token_for(key, binding).encode(), submitted.encode())
