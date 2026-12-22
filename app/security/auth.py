"""Tokens, and the dependencies that turn a request into a permitted user."""

from datetime import UTC, datetime, timedelta
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import transaction
from app.security.audit_store import AuditLog
from app.security.permissions import PermissionDenied, require
from app.security.users import find_user

ALGORITHM = "HS256"
TOKEN_LIFETIME = timedelta(minutes=30)
MIN_SECRET_BYTES = 32

_bearer = HTTPBearer(auto_error=False)


def check_secret(secret: str | None) -> str:
    if not secret or len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise RuntimeError(f"JWT_SECRET must be set to at least {MIN_SECRET_BYTES} random bytes")
    return secret


def create_token(username: str, secret: str) -> str:
    now = datetime.now(UTC)
    claims = {"sub": username, "iat": now, "exp": now + TOKEN_LIFETIME}
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


def current_user(
    request: Request,
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
) -> dict:
    unauthorized = HTTPException(401, "Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    if credentials is None:
        raise unauthorized
    try:
        claims = jwt.decode(
            credentials.credentials,
            request.app.state.jwt_secret,
            algorithms=[ALGORITHM],
            options={"require": ["sub", "exp"]},
        )
    except jwt.InvalidTokenError as exc:
        raise unauthorized from exc
    # The role comes from the database, not the token, so role changes apply at once.
    with transaction(request.app.state.db_path) as conn:
        user = find_user(conn, claims["sub"])
    if user is None:
        raise unauthorized
    return {"name": user["username"], "role": user["role"]}


def permitted(permission: str):
    """A dependency that gives the endpoint its user only if `require(permission)` allows it.

    It runs before the request fields are validated, and records each denial.
    """

    @require(permission)
    def check(user):
        return user

    def dependency(request: Request, user: Annotated[dict, Depends(current_user)]) -> dict:
        try:
            return check(user)
        except PermissionDenied:
            with transaction(request.app.state.db_path) as conn:
                AuditLog(conn).record(
                    user["name"], permission, f"{request.method} {request.url.path}", "denied"
                )
            raise

    return dependency
