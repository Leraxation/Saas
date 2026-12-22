import logging

import pytest
from fastapi import FastAPI

from app.main import create_app
from app.security.guards import Guard, assert_every_route_is_guarded, declared_guards
from app.security.permissions import Permission
from app.security.redaction import configure_logging
from tests.helpers import Browser

OPEN_ROUTES = {"/healthz", "/login", "/setup", "/static"}
SIGNED_IN_ROUTES = {
    "/",
    "/logout",
    "/mfa",
    "/mfa/enroll",
    "/account",
    "/account/password",
    "/account/mfa/remove",
}


def test_every_route_declares_exactly_one_permission(app):
    known = {str(permission) for permission in Permission}
    for name, guards in declared_guards(app):
        assert len(guards) == 1, name
        path = name.split("] ")[1]
        label = guards[0].label
        if path in OPEN_ROUTES:
            assert label == "public", name
        elif path in SIGNED_IN_ROUTES:
            assert label.startswith("signed-in:"), name
        else:
            assert label in known, name


def test_startup_fails_for_an_undeclared_route():
    app = FastAPI(openapi_url=None)
    app.add_api_route("/oops", lambda: None)
    with pytest.raises(RuntimeError, match="/oops"):
        assert_every_route_is_guarded(app)
    assert Guard.label == ""


def test_signed_out_requests_are_refused(browser):
    session = browser()
    assert session.get("/account").headers["location"] == "/login"
    assert session.http.post("/account/password").status_code == 401


@pytest.mark.parametrize("token", [None, "", "0" * 64, "é"])
def test_state_changes_need_a_valid_csrf_token(signed_in, audit_entries, token):
    session = signed_in("analyst")
    data = {} if token is None else {"csrf_token": token}
    assert session.http.post("/logout", data=data).status_code == 403
    assert session.get("/account").status_code == 200
    assert [entry.outcome for entry in audit_entries("access.csrf_rejected")] == ["denied"]


def test_login_form_needs_a_csrf_token(browser, accounts):
    session = browser()
    form = {"email": accounts.create("analyst").email, "password": "x"}
    assert session.http.post("/login", data=form).status_code == 403
    session.get("/login")
    assert session.http.post("/login", data=form).status_code == 403


def test_csrf_token_from_another_session_is_refused(signed_in):
    first, second = signed_in("analyst"), signed_in("analyst")
    response = first.http.post("/logout", data={"csrf_token": second.csrf("/account")})
    assert response.status_code == 403


def test_csrf_header_is_accepted(signed_in):
    session = signed_in("analyst")
    headers = {"X-CSRF-Token": session.csrf("/account")}
    assert session.http.post("/logout", headers=headers).status_code == 303


@pytest.mark.parametrize("path", ["/login", "/nothing-here", "/static/app.css"])
def test_security_headers(browser, path):
    headers = browser().get(path).headers
    policy = headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "unsafe" not in policy
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["x-frame-options"] == "DENY"
    assert headers["referrer-policy"] == "same-origin"
    assert headers["strict-transport-security"].startswith("max-age=")


def test_plain_http_has_no_hsts_and_usable_cookies(settings, app, accounts):
    local = Browser(create_app(settings.model_copy(update={"behind_tls": False})))
    local.http.base_url = "http://localhost"
    response = local.get("/login")
    assert "strict-transport-security" not in response.headers
    local.sign_in(accounts.create("analyst").email)


def test_unexpected_errors_stay_out_of_the_response(app, browser, monkeypatch, caplog):
    def explode(*_args, **_options):
        raise ValueError("internal detail password=S3ntinel")

    monkeypatch.setattr("app.routers.auth.render", explode)
    logging.getLogger("secops").addHandler(caplog.handler)
    response = browser().get("/login")
    logging.getLogger("secops").removeHandler(caplog.handler)
    assert response.status_code == 500
    assert "internal detail" not in response.text
    assert response.headers["x-request-id"] in response.text
    assert response.headers["x-frame-options"] == "DENY"
    assert "internal detail" in caplog.text


def test_validation_errors_do_not_repeat_the_input(browser):
    form = {"email": "a@example.com", "password": "S3ntinel" * 30}
    response = browser().post("/login", form, page="/login")
    assert response.status_code == 422
    assert "password" in response.text
    assert "S3ntinel" not in response.text


def test_server_logs_pass_through_the_redaction_filter(capsys):
    server = logging.getLogger("uvicorn")
    handler = logging.StreamHandler()
    server.addHandler(handler)
    try:
        configure_logging()
        server.error("cookie: S3ntinel")
        logging.getLogger("secops.any").error("token=%s", "S3ntinel")
    finally:
        server.removeHandler(handler)
    output = capsys.readouterr().err
    assert output.count("[REDACTED]") == 2
    assert "S3ntinel" not in output
