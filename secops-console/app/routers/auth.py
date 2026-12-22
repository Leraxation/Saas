"""Signing in and out, first-time setup, MFA, and one's own account."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request, Response
from fastapi.responses import RedirectResponse

from app.db import DbSession
from app.models import User
from app.schemas.auth import CodeForm, LoginForm, PasswordChangeForm, SetupForm
from app.security import authentication, mfa, passwords, sessions, throttle
from app.security.audit import Action, Outcome
from app.security.context import Principal, anonymous_source, source_for
from app.security.guards import PUBLIC, SignedIn
from app.security.permissions import requires_mfa
from app.security.sessions import Stage
from app.web import redirect, render

router = APIRouter()

LOGIN_FAILED = "The email or password is wrong, or the account is temporarily locked."
CODE_FAILED = "That code was not accepted, or the account is temporarily locked."
SETUP_FAILED = "That setup token is not valid. It may have been used or have expired."

public = [Depends(PUBLIC)]
limited = [Depends(throttle.limit_by_ip)]

Member = Annotated[Principal, Depends(SignedIn())]
AnyStage = Annotated[Principal, Depends(SignedIn(*Stage))]
Verifying = Annotated[Principal, Depends(SignedIn(Stage.MFA_VERIFY))]
Enrolling = Annotated[Principal, Depends(SignedIn(Stage.MFA_ENROLL, Stage.ACTIVE))]


def _start_session(
    request: Request, db: DbSession, user: User, stage: Stage, location: str = "/"
) -> RedirectResponse:
    """Replace whatever session the browser had with a new one, then commit."""
    settings = request.app.state.settings
    name = sessions.cookie_name(settings)
    sessions.revoke_session(db, request.cookies.get(name))
    raw_token = sessions.create_session(db, user, stage)
    db.commit()
    response = redirect(location)
    sessions.set_cookie(response, settings, name, raw_token)
    return response


@router.get("/login", dependencies=public)
def login_page(request: Request, ready: bool = False) -> Response:
    """Show the sign-in form."""
    return render(request, "login.html", ready=ready)


@router.post("/login", dependencies=limited + public)
def login(request: Request, db: DbSession, form: Annotated[LoginForm, Form()]) -> Response:
    """Check the password, then start the session stage the account needs."""
    settings = request.app.state.settings
    password = form.password.get_secret_value()
    source = anonymous_source(request)
    user = authentication.check_password(db, settings, source, form.email, password)
    if user is None:
        return render(request, "login.html", status_code=401, error=LOGIN_FAILED)
    source = source_for(request, user)
    stage = authentication.next_stage(user)
    if stage is Stage.ACTIVE:
        authentication.complete_sign_in(db, settings, source, user)
    else:
        source.record(db, Action.PASSWORD_VERIFIED, "user", user.id)
    return _start_session(request, db, user, stage)


@router.post("/logout")
def logout(request: Request, db: DbSession, principal: AnyStage) -> Response:
    """End the session on the server and in the browser."""
    name = sessions.cookie_name(request.app.state.settings)
    sessions.revoke_session(db, request.cookies.get(name))
    principal.audit.record(db, Action.LOGOUT, "user", principal.user.id)
    db.commit()
    response = redirect("/login")
    response.delete_cookie(name, secure=request.app.state.settings.behind_tls, httponly=True)
    return response


@router.get("/setup", dependencies=public)
def setup_page(request: Request) -> Response:
    """Show the first-time password form."""
    return render(request, "setup.html")


@router.post("/setup", dependencies=limited + public)
def setup(request: Request, db: DbSession, form: Annotated[SetupForm, Form()]) -> Response:
    """Set the first password for the account a setup token belongs to."""
    user = authentication.find_by_setup_token(db, form.token.get_secret_value())
    if user is None:
        source = anonymous_source(request)
        source.record(db, Action.PASSWORD_SET, "user", outcome=Outcome.FAILURE)
        db.commit()
        return render(request, "setup.html", status_code=400, error=SETUP_FAILED)
    password = form.password.get_secret_value()
    problem = passwords.policy_problem(password, request.app.state.settings.breached_password_check)
    if problem:
        return render(request, "setup.html", status_code=422, error=problem)
    authentication.set_password(user, password)
    source_for(request, user).record(db, Action.PASSWORD_SET, "user", user.id)
    db.commit()
    return redirect("/login?ready=true")


@router.get("/mfa")
def verify_page(request: Request, principal: Verifying) -> Response:
    """Ask for a code from the user's authenticator."""
    return render(request, "mfa_verify.html", principal)


@router.post("/mfa", dependencies=limited)
def verify(
    request: Request, db: DbSession, principal: Verifying, form: Annotated[CodeForm, Form()]
) -> Response:
    """Finish signing in with a one-time code."""
    settings, user = request.app.state.settings, principal.user
    if not authentication.check_code(db, settings, principal.audit, user, form.code):
        return render(request, "mfa_verify.html", principal, 401, error=CODE_FAILED)
    authentication.complete_sign_in(db, settings, principal.audit, user)
    return _start_session(request, db, user, Stage.ACTIVE)


def _enroll_page(
    request: Request, db: DbSession, principal: Principal, status_code: int, error: str | None
) -> Response:
    secret = mfa.pending_secret(db, request.app.state.settings, principal.user)
    db.commit()
    qr = mfa.qr_svg(secret, principal.user.email)
    context = {"secret": secret, "qr_svg": qr, "error": error}
    return render(request, "mfa_enroll.html", principal, status_code, **context)


@router.get("/mfa/enroll")
def enroll_page(request: Request, db: DbSession, principal: Enrolling) -> Response:
    """Show the QR code for a new authenticator."""
    if principal.user.mfa_enabled:
        return redirect("/account")
    return _enroll_page(request, db, principal, 200, None)


@router.post("/mfa/enroll", dependencies=limited)
def enroll(
    request: Request, db: DbSession, principal: Enrolling, form: Annotated[CodeForm, Form()]
) -> Response:
    """Turn MFA on once the user proves their authenticator works."""
    settings, user = request.app.state.settings, principal.user
    if user.mfa_enabled or user.mfa_secret_encrypted is None:
        return redirect("/account")
    if not authentication.check_code(db, settings, principal.audit, user, form.code):
        return _enroll_page(request, db, principal, 401, CODE_FAILED)
    user.mfa_enabled = True
    principal.audit.record(db, Action.MFA_ENABLE, "user", user.id)
    if principal.stage is Stage.MFA_ENROLL:
        authentication.complete_sign_in(db, settings, principal.audit, user)
    sessions.revoke_user_sessions(db, user.id)
    return _start_session(request, db, user, Stage.ACTIVE)


@router.get("/account")
def account_page(request: Request, principal: Member) -> Response:
    """Show the user's own security settings."""
    return _account_page(request, principal)


def _account_page(
    request: Request, principal: Principal, status_code: int = 200, error: str | None = None
) -> Response:
    context = {"mfa_mandatory": requires_mfa(principal.user.role), "error": error}
    return render(request, "account.html", principal, status_code, **context)


@router.post("/account/password", dependencies=limited)
def change_password(
    request: Request, db: DbSession, principal: Member, form: Annotated[PasswordChangeForm, Form()]
) -> Response:
    """Change the password and sign out every other session."""
    settings, new_password = request.app.state.settings, form.new_password.get_secret_value()
    problem = passwords.policy_problem(new_password, settings.breached_password_check)
    if problem:
        return _account_page(request, principal, 422, problem)
    current = form.current_password.get_secret_value()
    user = authentication.check_password(
        db, settings, principal.audit, principal.user.email, current
    )
    if user is None:
        return _account_page(request, principal, 401, "The current password was not accepted.")
    authentication.set_password(user, new_password)
    principal.audit.record(db, Action.PASSWORD_SET, "user", user.id)
    sessions.revoke_user_sessions(db, user.id)
    return _start_session(request, db, user, Stage.ACTIVE, "/account")


@router.post("/account/mfa/remove", dependencies=limited)
def remove_mfa(
    request: Request, db: DbSession, principal: Member, form: Annotated[CodeForm, Form()]
) -> Response:
    """Remove the authenticator. Where MFA is mandatory, a new one must be set up at once."""
    settings, user = request.app.state.settings, principal.user
    if not user.mfa_enabled:
        return redirect("/account")
    if not authentication.check_code(db, settings, principal.audit, user, form.code):
        return _account_page(request, principal, 401, CODE_FAILED)
    mfa.clear(user)
    principal.audit.record(db, Action.MFA_REMOVE, "user", user.id)
    sessions.revoke_user_sessions(db, user.id)
    return _start_session(request, db, user, authentication.next_stage(user), "/account")
