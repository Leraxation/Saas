"""Application factory."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import PlainTextResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError
from starlette.exceptions import HTTPException

from app.config import Settings, get_settings
from app.db import build_engine, build_session_factory, check_audit_privileges
from app.middleware import handle_request
from app.routers import admin, assets, audit, auth, findings, incidents
from app.security.audit import AuditTrail
from app.security.guards import PUBLIC, SignedIn, SignInRequired, assert_every_route_is_guarded
from app.security.redaction import configure_logging
from app.web import ROOT, error_page, redirect

ROUTERS = (
    auth.router,
    assets.router,
    findings.router,
    incidents.router,
    audit.router,
    admin.router,
)


def health() -> PlainTextResponse:
    """Answer container health checks."""
    return PlainTextResponse("ok")


def home() -> Response:
    """Send signed-in users to their start page."""
    return redirect("/assets")


def _sign_in_required(request: Request, error: SignInRequired) -> Response:
    if request.method == "GET":
        return redirect(error.location)
    return error_page(request, 401)


def _http_error(request: Request, error: HTTPException) -> Response:
    detail = error.detail if error.status_code == 409 else None
    response = error_page(request, error.status_code, detail)
    response.headers.update(error.headers or {})
    return response


def _conflict(request: Request, _error: IntegrityError) -> Response:
    return error_page(request, 409)


def _invalid_input(request: Request, error: RequestValidationError) -> Response:
    """Name the fields and the problem, but never repeat the submitted values."""
    problems = [f"{item['loc'][-1]}: {item['msg']}" for item in error.errors()]
    return error_page(request, 422, fields=problems)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the application, refusing to start if a security precondition fails."""
    settings = settings or get_settings()
    configure_logging()
    engine = build_engine(settings.database_url)
    check_audit_privileges(engine)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        yield
        engine.dispose()

    app = FastAPI(
        title="SecOps Console", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
    )
    app.state.settings = settings
    app.state.session_factory = build_session_factory(engine)
    app.state.audit_trail = AuditTrail(settings.audit_anchor_key.get_secret_value().encode())
    app.middleware("http")(handle_request)
    app.add_exception_handler(SignInRequired, _sign_in_required)
    app.add_exception_handler(HTTPException, _http_error)
    app.add_exception_handler(IntegrityError, _conflict)
    app.add_exception_handler(RequestValidationError, _invalid_input)
    app.add_api_route("/healthz", health, dependencies=[Depends(PUBLIC)])
    app.add_api_route("/", home, dependencies=[Depends(SignedIn())])
    for router in ROUTERS:
        app.include_router(router)
    app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")
    assert_every_route_is_guarded(app)
    return app
