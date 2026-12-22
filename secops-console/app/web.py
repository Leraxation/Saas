"""Shared helpers for rendering pages and errors."""

import secrets
from datetime import datetime
from http import HTTPStatus
from pathlib import Path

from fastapi import Request, Response
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates

from app.security import csrf, sessions
from app.security.context import Principal
from app.security.guards import visitor_cookie_name
from app.security.permissions import Permission

ROOT = Path(__file__).parent
# Label, path, and the permission that makes the link visible.
NAVIGATION: tuple[tuple[str, str, Permission], ...] = (
    ("Assets", "/assets", Permission.ASSETS_READ),
    ("Findings", "/findings", Permission.FINDINGS_READ),
    ("Incidents", "/incidents", Permission.INCIDENTS_READ),
    ("Audit log", "/audit", Permission.AUDIT_READ),
    ("Users", "/admin/users", Permission.USERS_MANAGE),
    ("Settings", "/admin/settings", Permission.SYSTEM_SETTINGS),
)

templates = Jinja2Templates(directory=ROOT / "templates")
templates.env.globals["navigation"] = NAVIGATION


def _with_query(request: Request, path: str | None = None, **changes: object) -> str:
    """Return an address with the current query, after changing some parameters."""
    return f"{path or request.url.path}?{request.url.include_query_params(**changes).query}"


def _format_utc(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S UTC")


templates.env.globals["with_query"] = _with_query
templates.env.filters["utc"] = _format_utc

_ERROR_TEXT = {
    400: "The request could not be read.",
    401: "Sign in to continue.",
    403: "You do not have access to this, or the form has expired. Go back, reload, and try again.",
    404: "There is nothing at this address.",
    405: "This address does not support that action.",
    409: "This conflicts with existing data.",
    422: "Some of the values are not valid.",
    429: "Too many attempts. Wait a minute, then try again.",
}


def render(
    request: Request,
    name: str,
    principal: Principal | None = None,
    status_code: int = 200,
    **context: object,
) -> Response:
    """Render a page with the CSRF token its forms need."""
    if principal is not None:
        context |= {"principal": principal, "csrf_token": principal.csrf_token}
        return templates.TemplateResponse(request, name, context, status_code)
    settings = request.app.state.settings
    cookie_name = visitor_cookie_name(request)
    visitor = request.cookies.get(cookie_name) or secrets.token_urlsafe(32)
    context["csrf_token"] = csrf.token_for(settings.derive_key("csrf"), visitor)
    response = templates.TemplateResponse(request, name, context, status_code)
    sessions.set_cookie(response, settings, cookie_name, visitor)
    return response


def redirect(location: str) -> RedirectResponse:
    """Send the browser to another page after a form was handled."""
    return RedirectResponse(location, status_code=303)


def error_page(
    request: Request, status_code: int, detail: str | None = None, fields: list[str] | None = None
) -> Response:
    """Render a generic error that carries nothing internal except the request ID."""
    context = {
        "title": HTTPStatus(status_code).phrase,
        "message": detail or _ERROR_TEXT.get(status_code, "Something went wrong on our side."),
        "fields": fields or [],
        "request_id": request.state.request_id,
    }
    return templates.TemplateResponse(request, "error.html", context, status_code)
