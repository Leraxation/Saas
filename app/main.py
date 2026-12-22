"""Security API. Run it with: uvicorn --factory app.main:create_app"""

import os
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, SecretStr

from app.assets import update_asset
from app.db import init_db, transaction
from app.security.audit import fetch_audit_log, verify_chain
from app.security.audit_store import AuditLog
from app.security.auth import check_secret, create_token, permitted
from app.security.permissions import PermissionDenied
from app.security.users import (
    MAX_PASSWORD_LENGTH,
    UserExists,
    find_user,
    hash_password,
    insert_user,
    validate_new_user,
    verify_password,
)


class Login(BaseModel):
    username: str = Field(max_length=64)
    password: SecretStr = Field(max_length=MAX_PASSWORD_LENGTH)


class NewUser(BaseModel):
    username: str
    password: SecretStr
    role: str


def create_app(db_path: str | None = None, jwt_secret: str | None = None) -> FastAPI:
    # The docs pages are off because every endpoint except /login needs a permission.
    app = FastAPI(title="Security API", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.jwt_secret = check_secret(jwt_secret or os.environ.get("JWT_SECRET"))
    app.state.db_path = db_path or os.environ.get("SECURITY_DB_PATH", "security.db")
    init_db(app.state.db_path)

    @app.exception_handler(PermissionDenied)
    def permission_denied(request, exc):
        return JSONResponse({"detail": "Forbidden"}, status_code=403)

    @app.exception_handler(RequestValidationError)
    def invalid_request(request, exc):
        # FastAPI's default response repeats the input, which could be a password.
        errors = [{"loc": e["loc"], "msg": e["msg"]} for e in exc.errors()]
        return JSONResponse({"detail": errors}, status_code=422)

    @app.post("/login")
    def login(body: Login):
        with transaction(app.state.db_path) as conn:
            user = find_user(conn, body.username)
        # Hashing is slow on purpose, so it runs outside the database lock.
        password_hash = user["password_hash"] if user else None
        ok = verify_password(password_hash, body.password.get_secret_value())
        # People sometimes type a password as their username, so unknown names aren't recorded.
        actor = user["username"] if user else "unknown"
        with transaction(app.state.db_path) as conn:
            AuditLog(conn).record(actor, "login", "session", "success" if ok else "failure")
        if not ok:
            raise HTTPException(401, "Incorrect username or password")
        return {
            "access_token": create_token(user["username"], app.state.jwt_secret),
            "token_type": "bearer",
        }

    @app.get("/audit")
    def read_audit(user: Annotated[dict, Depends(permitted("audit:read"))]):
        with transaction(app.state.db_path) as conn:
            entries = fetch_audit_log(user, AuditLog(conn))
        return {"chain_valid": verify_chain(entries), "entries": entries}

    @app.post("/users", status_code=201)
    def create_user(body: NewUser, user: Annotated[dict, Depends(permitted("users:manage"))]):
        password = body.password.get_secret_value()
        try:
            validate_new_user(body.username, password, body.role)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        password_hash = hash_password(password)
        try:
            with transaction(app.state.db_path) as conn:
                insert_user(conn, body.username, password_hash, body.role)
                AuditLog(conn).record(
                    user["name"], "users:manage", f"{body.username} as {body.role}", "success"
                )
        except UserExists as exc:
            raise HTTPException(409, "Username is already taken") from exc
        return {"username": body.username, "role": body.role}

    @app.patch("/assets/{asset_id}")
    def patch_asset(
        asset_id: str, changes: dict, user: Annotated[dict, Depends(permitted("data:write"))]
    ):
        try:
            # There is no asset store until the rules for update_asset are defined.
            return update_asset(user, None, asset_id, changes)
        except NotImplementedError as exc:
            raise HTTPException(501, "Updating assets is not implemented yet") from exc

    return app
