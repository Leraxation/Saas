"""Route guards. Every route must depend on exactly one, or the app refuses to start."""

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy.orm import Session
from starlette.routing import Mount

from app.db import DbSession
from app.security import csrf, sessions
from app.security.audit import Action, Outcome
from app.security.context import Principal, build_principal
from app.security.permissions import Permission, has_permission
from app.security.sessions import Stage

SubmittedToken = Annotated[str, Depends(csrf.submitted_token)]
_STAGE_PAGES = {Stage.MFA_VERIFY: "/mfa", Stage.MFA_ENROLL: "/mfa/enroll", Stage.ACTIVE: "/"}


class SignInRequired(Exception):
    """The request needs a session, or a different sign-in step first."""

    def __init__(self, location: str = "/login") -> None:
        self.location = location


def visitor_cookie_name(request: Request) -> str:
    """Return the cookie that CSRF tokens on signed-out forms are bound to."""
    return "__Host-secops_visitor" if request.app.state.settings.behind_tls else "secops_visitor"


class Guard:
    """Base class that marks a dependency as a permission declaration."""

    label = ""

    @staticmethod
    def _csrf_ok(request: Request, binding: str | None, submitted: str) -> bool:
        if request.method in csrf.SAFE_METHODS:
            return True
        key = request.app.state.settings.derive_key("csrf")
        return csrf.is_valid(key, binding, submitted)


class Public(Guard):
    """Declares that a route is open to everyone. Forms still need a CSRF token."""

    label = "public"

    def __call__(self, request: Request, submitted: SubmittedToken) -> None:
        """Check the CSRF token on state-changing requests."""
        binding = request.cookies.get(visitor_cookie_name(request))
        if not self._csrf_ok(request, binding, submitted):
            raise HTTPException(403)


class SignedIn(Guard):
    """Requires a session in one of the given stages, but no particular permission."""

    def __init__(self, *stages: Stage) -> None:
        self.stages = stages or (Stage.ACTIVE,)
        self.label = f"signed-in:{'|'.join(self.stages)}"

    def __call__(self, request: Request, db: DbSession, submitted: SubmittedToken) -> Principal:
        """Return the signed-in user or refuse the request."""
        raw_token = request.cookies.get(sessions.cookie_name(request.app.state.settings))
        session = sessions.load_session(db, request.app.state.settings, raw_token)
        if session is None or raw_token is None:
            raise SignInRequired
        principal = build_principal(request, session, raw_token)
        if principal.stage not in self.stages:
            raise SignInRequired(_STAGE_PAGES[principal.stage])
        self._authorize(request, db, principal)
        if not self._csrf_ok(request, raw_token, submitted):
            _refuse(request, db, principal, Action.CSRF_REJECTED)
        return principal

    def _authorize(self, request: Request, db: Session, principal: Principal) -> None:
        """Allow any signed-in user. Subclasses add a permission check."""


class RequirePermission(SignedIn):
    """Requires a completed sign-in and one permission."""

    def __init__(self, permission: Permission) -> None:
        super().__init__(Stage.ACTIVE)
        self.permission = permission
        self.label = str(permission)

    def _authorize(self, request: Request, db: Session, principal: Principal) -> None:
        if not has_permission(principal.user.role, self.permission):
            _refuse(request, db, principal, Action.ACCESS_DENIED)


def _refuse(request: Request, db: Session, principal: Principal, action: Action) -> None:
    """Record the refusal, then answer 403."""
    route = f"{request.method} {request.scope['route'].path}"
    principal.audit.record(db, action, "route", route, Outcome.DENIED)
    db.commit()
    raise HTTPException(403)


PUBLIC = Public()


def require(permission: Permission) -> RequirePermission:
    """Declare the permission a route needs."""
    return RequirePermission(permission)


def declared_guards(app: FastAPI) -> Iterator[tuple[str, list[Guard]]]:
    """Yield every route with the guards it declares."""
    for context in iter_route_contexts(app.routes):
        name = f"{sorted(context.methods or [])} {context.path}"
        if isinstance(context.original_route, APIRoute):
            calls = [dependency.call for dependency in context.dependant.dependencies]
            yield name, [call for call in calls if isinstance(call, Guard)]
        else:
            yield name, [PUBLIC] if _is_static_mount(context.original_route) else []


def _is_static_mount(route: object) -> bool:
    return isinstance(route, Mount) and route.path == "/static"


def assert_every_route_is_guarded(app: FastAPI) -> None:
    """Stop startup if any route does not declare exactly one guard."""
    unguarded = [name for name, guards in declared_guards(app) if len(guards) != 1]
    if unguarded:
        raise RuntimeError(f"routes without exactly one permission declaration: {unguarded}")
