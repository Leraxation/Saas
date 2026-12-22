from datetime import timedelta

import pytest

from app import clock
from app.models import SystemSettings, User, UserSession
from app.security.authentication import issue_setup_token
from tests.helpers import PASSWORD, Browser

COOKIE = "__Host-secops_session"
NEW_PASSWORD = "a different long password"


def outcomes(records):
    return [(record.action, record.outcome) for record in records]


def test_analyst_signs_in_without_mfa(browser, accounts, audit_entries):
    user = accounts.create("analyst")
    session = browser()
    response = session.submit_password(user.email.upper())
    assert response.status_code == 303
    assert session.get("/account").status_code == 200
    [entry] = audit_entries("auth.login")
    assert (entry.actor_id, entry.actor_role, entry.outcome) == (user.id, "analyst", "success")
    assert entry.source_ip == "203.0.113.0/24"


def test_session_cookie_is_locked_down(browser, accounts, db):
    session = browser()
    response = session.submit_password(accounts.create("analyst").email)
    [cookie] = [c for c in response.headers.get_list("set-cookie") if c.startswith(COOKIE)]
    for attribute in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert attribute in cookie
    assert db.query(UserSession).one().token_hash not in cookie


@pytest.mark.parametrize("role", ["admin", "auditor"])
def test_mfa_is_mandatory_for_privileged_roles(browser, accounts, role):
    session = browser()
    session.submit_password(accounts.create(role).email)
    assert session.get("/account").headers["location"] == "/mfa/enroll"
    assert session.enroll().status_code == 303
    assert session.get("/account").status_code == 200


def test_second_sign_in_asks_for_a_code_once(browser, accounts, travel, audit_entries):
    user = accounts.create("admin")
    first = browser()
    first.sign_in(user.email)
    travel(minutes=1)
    second = browser()
    second.totp = first.totp
    second.submit_password(user.email)
    assert second.get("/account").headers["location"] == "/mfa"
    assert second.get("/mfa/enroll").headers["location"] == "/mfa"
    code = second.code()
    assert second.post("/mfa", {"code": code}, page="/mfa").status_code == 303
    assert second.get("/account").status_code == 200

    replay = browser()
    replay.submit_password(user.email)
    assert replay.post("/mfa", {"code": code}, page="/mfa").status_code == 401
    assert ("auth.mfa_verify", "failure") in outcomes(audit_entries())


def test_wrong_codes_lock_the_account(browser, accounts, travel):
    user = accounts.create("admin")
    first = browser()
    first.sign_in(user.email)
    travel(minutes=1)
    session = browser()
    session.totp = first.totp
    session.submit_password(user.email)
    for _ in range(5):
        assert session.post("/mfa", {"code": "000000"}, page="/mfa").status_code == 401
    assert session.post("/mfa", {"code": session.code()}, page="/mfa").status_code == 401
    assert browser().submit_password(user.email).status_code == 401


def test_session_changes_at_every_sign_in_step(browser, accounts, db):
    session = browser()
    session.http.cookies.set(COOKIE, "sos_planted", domain="testserver.local", path="/")
    user = accounts.create("admin")
    session.submit_password(user.email)
    before = session.http.cookies.get(COOKIE, domain="testserver.local")
    session.enroll()
    after = session.http.cookies.get(COOKIE, domain="testserver.local")
    assert before not in (after, "sos_planted")
    assert db.query(UserSession).count() == 1


def test_lockout_after_five_failures_and_recovery(browser, accounts, travel, audit_entries):
    user = accounts.create("analyst")
    session = browser()
    pages = [session.submit_password(user.email, "wrong password") for _ in range(5)]
    assert {page.status_code for page in pages} == {401}
    locked = session.submit_password(user.email)
    assert locked.status_code == 401
    assert "temporarily locked" in locked.text
    assert len(audit_entries("auth.lockout")) == 1
    travel(minutes=14)
    assert session.submit_password(user.email).status_code == 401
    travel(minutes=1, seconds=5)
    assert session.submit_password(user.email).status_code == 303


def test_lockout_follows_the_admin_setting(browser, accounts, db):
    db.get(SystemSettings, 1).lockout_threshold = 3
    db.commit()
    user = accounts.create("analyst")
    session = browser()
    for _ in range(3):
        session.submit_password(user.email, "wrong password")
    assert session.submit_password(user.email).status_code == 401


def test_success_clears_earlier_failures(browser, accounts):
    user = accounts.create("analyst")
    session = browser()
    for _ in range(2):
        for _ in range(4):
            session.submit_password(user.email, "wrong password")
        assert session.submit_password(user.email).status_code == 303


def test_failures_look_the_same_for_every_reason(browser, accounts):
    known = accounts.create("analyst")
    disabled = accounts.create("analyst", is_active=False)
    invited = accounts.create("analyst", password_hash=None)
    session = browser()
    pages = {
        session.submit_password(known.email, "wrong password").text,
        session.submit_password(disabled.email).text,
        session.submit_password(invited.email).text,
        session.submit_password("nobody@example.com").text,
    }
    assert len(pages) == 1


def test_idle_session_expires(signed_in, travel):
    session = signed_in("analyst")
    travel(minutes=29)
    assert session.get("/account").status_code == 200
    travel(minutes=29)
    assert session.get("/account").status_code == 200
    travel(minutes=31)
    assert session.get("/account").headers["location"] == "/login"


def test_active_session_still_expires_after_eight_hours(signed_in, travel):
    session = signed_in("analyst")
    for _ in range(19):
        travel(minutes=25)
        assert session.get("/account").status_code == 200
    travel(minutes=6)
    assert session.get("/account").headers["location"] == "/login"


def test_logout_ends_the_session_on_the_server(signed_in, audit_entries):
    session = signed_in("analyst")
    stolen = dict(session.http.cookies)
    assert session.post("/logout").headers["location"] == "/login"
    session.http.cookies.update(stolen)
    assert session.get("/account").status_code == 303
    assert len(audit_entries("auth.logout")) == 1


def test_deactivated_user_loses_access_at_once(browser, accounts, db):
    user = accounts.create("analyst")
    session = browser()
    session.sign_in(user.email)
    user.is_active = False
    db.commit()
    assert session.get("/account").status_code == 303


def test_setup_token_works_once(browser, accounts, db):
    user = accounts.create("analyst", password_hash=None)
    token = issue_setup_token(user)
    db.commit()
    session = browser()
    form = {"token": token, "password": "too short"}
    assert session.post("/setup", form, page="/setup").status_code == 422
    form["password"] = NEW_PASSWORD
    assert session.post("/setup", form, page="/setup").status_code == 303
    assert session.post("/setup", form, page="/setup").status_code == 400
    assert session.submit_password(user.email, NEW_PASSWORD).status_code == 303


def test_expired_setup_token_is_refused(browser, accounts, db):
    user = accounts.create("analyst", password_hash=None)
    token = issue_setup_token(user)
    user.setup_expires_at = clock.utcnow() - timedelta(seconds=1)
    db.commit()
    form = {"token": token, "password": NEW_PASSWORD}
    assert browser().post("/setup", form, page="/setup").status_code == 400


def test_password_change_signs_out_other_sessions(browser, accounts):
    user = accounts.create("analyst")
    here, elsewhere = browser(), browser()
    here.sign_in(user.email)
    elsewhere.sign_in(user.email)
    form = {"current_password": "wrong password", "new_password": NEW_PASSWORD}
    assert here.post("/account/password", form).status_code == 401
    form = {"current_password": PASSWORD, "new_password": "short"}
    assert here.post("/account/password", form).status_code == 422
    form["new_password"] = NEW_PASSWORD
    assert here.post("/account/password", form).status_code == 303
    assert here.get("/account").status_code == 200
    assert elsewhere.get("/account").status_code == 303
    assert browser().submit_password(user.email).status_code == 401


def test_optional_mfa_can_be_added_and_removed(signed_in, travel, audit_entries):
    session = signed_in("analyst")
    assert session.post("/account/mfa/remove", {"code": "000000"}).status_code == 303
    assert session.enroll().status_code == 303
    assert "Remove authenticator" in session.get("/account").text
    assert session.get("/mfa/enroll").headers["location"] == "/account"
    travel(minutes=1)
    assert session.post("/account/mfa/remove", {"code": "000000"}).status_code == 401
    assert session.post("/account/mfa/remove", {"code": session.code()}).status_code == 303
    assert "Set up authenticator" in session.get("/account").text
    assert len(audit_entries("auth.mfa_enable")) == len(audit_entries("auth.mfa_remove")) == 1


def test_removing_mandatory_mfa_forces_a_new_authenticator(signed_in, travel):
    session = signed_in("auditor")
    travel(minutes=1)
    session.post("/account/mfa/remove", {"code": session.code()})
    assert session.get("/account").headers["location"] == "/mfa/enroll"


def test_mfa_secret_is_encrypted_at_rest(signed_in, db):
    session = signed_in("admin")
    stored = db.query(User).one().mfa_secret_encrypted
    assert session.totp.secret not in stored


def test_wrong_enrollment_code_keeps_mfa_off(browser, accounts):
    session = browser()
    session.submit_password(accounts.create("admin").email)
    session.get("/mfa/enroll")
    assert session.post("/mfa/enroll", {"code": "000000"}, page="/mfa/enroll").status_code == 401
    assert session.get("/account").headers["location"] == "/mfa/enroll"


def test_credential_endpoints_are_rate_limited(app):
    app.state.settings = app.state.settings.model_copy(update={"rate_limit_per_minute": 3})
    session = Browser(app)
    for number in range(3):
        assert session.submit_password(f"user{number}@example.com").status_code == 401
    limited = session.submit_password("user9@example.com")
    assert limited.status_code == 429
    assert limited.headers["retry-after"] == "60"
    form = {"token": "x", "password": NEW_PASSWORD}
    assert session.post("/setup", form, page="/setup").status_code == 429
    assert Browser(app, "198.51.100.4").submit_password("a@example.com").status_code == 401
