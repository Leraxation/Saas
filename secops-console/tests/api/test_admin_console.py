import re
import threading

import pytest

from app import accounts as account_changes
from app.db import build_session_factory
from app.models import SystemSettings, ThrottleEvent, User
from tests.helpers import PASSWORD

USERS = "/admin/users"
USER_ROUTES = [
    ("POST", USERS),
    ("POST", f"{USERS}/1"),
    ("PUT", f"{USERS}/1"),
    ("DELETE", f"{USERS}/1"),
    ("POST", f"{USERS}/1/deactivate"),
    ("POST", "/admin/settings"),
    ("PUT", "/admin/settings"),
]


@pytest.fixture
def admin(signed_in):
    return signed_in("admin")


def invite(admin, email, role="analyst"):
    return admin.post(USERS, {"email": email, "role": role})


def token_in(page):
    return re.search(r"sot_[\w-]+", page.text).group()


@pytest.mark.parametrize("role", ["auditor", "analyst"])
def test_only_admins_reach_the_console(signed_in, role):
    session = signed_in(role)
    for method, path in USER_ROUTES:
        assert session.send(method, path, {"role": "admin"}).status_code == 403
    for path in (USERS, "/admin/settings"):
        assert session.get(path).status_code == 403


def test_new_user_sets_their_own_password(admin, browser, audit_entries, db):
    page = invite(admin, "New@Example.com")
    assert page.status_code == 201
    token = token_in(page)
    assert token not in admin.get(USERS).text
    person = browser()
    form = {"token": token, "password": PASSWORD}
    assert person.post("/setup", form, page="/setup").status_code == 303
    person.sign_in("new@example.com")
    user = db.query(User).filter_by(email="new@example.com").one()
    db.commit()
    assert [entry.target_id for entry in audit_entries("user.create")] == [str(user.id)]


def test_inviting_again_replaces_an_unused_token(admin, browser, audit_entries):
    first = token_in(invite(admin, "new@example.com"))
    second = token_in(invite(admin, "new@example.com", role="auditor"))
    person = browser()
    stale = {"token": first, "password": PASSWORD}
    assert person.post("/setup", stale, page="/setup").status_code == 400
    assert person.post("/setup", stale | {"token": second}, page="/setup").status_code == 303
    assert len(audit_entries("user.reinvite")) == len(audit_entries("user.role_change")) == 1
    assert invite(admin, "new@example.com").status_code == 409


@pytest.mark.parametrize("form", [{"email": "nope"}, {"role": "root"}, {"role": ""}])
def test_invalid_users_are_rejected(admin, form):
    data = {"email": "ok@example.com", "role": "analyst"} | form
    assert admin.post(USERS, data).status_code == 422


def test_role_change_applies_at_once_and_is_audited(admin, browser, accounts, audit_entries):
    user = accounts.create("analyst")
    user_id, email = user.id, user.email
    session = browser()
    session.sign_in(email)
    assert admin.send("PUT", f"{USERS}/{user_id}", {"role": "auditor"}).status_code == 303
    assert session.get("/assets").headers["location"] == "/login"
    session.submit_password(email)
    assert session.get("/assets").headers["location"] == "/mfa/enroll"
    [entry] = audit_entries("user.role_change")
    assert (entry.actor_role, entry.target_id) == ("admin", str(user_id))
    admin.post(f"{USERS}/{user_id}", {"role": "auditor"})
    assert len(audit_entries("user.role_change")) == 1


def test_deactivation_blocks_sign_in_and_keeps_the_account(admin, browser, accounts, db):
    user = accounts.create("analyst")
    user_id, email = user.id, user.email
    assert admin.send("DELETE", f"{USERS}/{user_id}").status_code == 303
    assert admin.post(f"{USERS}/{user_id}/deactivate").status_code == 303
    assert browser().submit_password(email).status_code == 401
    db.expire_all()
    assert db.get(User, user_id).is_active is False


@pytest.mark.parametrize("action", ["demote", "deactivate"])
def test_last_active_admin_is_protected(admin, accounts, db, action):
    accounts.create("admin", is_active=False)
    accounts.create("admin", password_hash=None)  # invited, so nobody can sign in with it yet
    admin_id = db.query(User).order_by(User.id).first().id
    db.commit()

    def attempt():
        if action == "demote":
            return admin.post(f"{USERS}/{admin_id}", {"role": "analyst"})
        return admin.post(f"{USERS}/{admin_id}/deactivate")

    response = attempt()
    assert response.status_code == 409
    assert "last active admin" in response.text
    accounts.create("admin")
    assert attempt().status_code == 303


def test_two_admins_cannot_remove_each_other_at_once(app, accounts, source, engine):
    ids = [accounts.create("admin").id for _ in range(2)]
    factory = build_session_factory(engine)
    barrier = threading.Barrier(2)

    def remove(user_id):
        with factory() as session:
            barrier.wait()
            try:
                account_changes.deactivate(session, source, session.get(User, user_id))
                session.commit()
            except Exception:
                session.rollback()

    threads = [threading.Thread(target=remove, args=(user_id,)) for user_id in ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    with factory() as session:
        assert session.query(User).filter_by(is_active=True).count() == 1


def test_user_list_filters(admin, accounts):
    accounts.create("analyst", email="zed@example.com")
    accounts.create("auditor", email="gone@example.com", is_active=False)
    active = admin.get(f"{USERS}?q=EXAMPLE&role=analyst&status=active&sort=created").text
    assert "zed@example.com" in active
    assert "gone@example.com" not in active
    assert "gone@example.com" in admin.get(f"{USERS}?status=inactive&role=").text


def test_settings_are_saved_audited_and_applied(admin, browser, accounts, db, audit_entries):
    form = {"lockout_threshold": "3", "lockout_window_minutes": "10", "retention_days": "7"}
    assert admin.send("PUT", "/admin/settings", form).status_code == 303
    assert "Settings saved" in admin.get("/admin/settings?saved=true").text
    db.expire_all()
    assert db.get(SystemSettings, 1).retention_days == 7
    db.commit()
    assert len(audit_entries("settings.update")) == 1
    email = accounts.create("analyst").email
    for _ in range(3):
        browser().submit_password(email, "wrong password")
    assert browser().submit_password(email).status_code == 401


@pytest.mark.parametrize(
    "change",
    [{"lockout_threshold": "0"}, {"lockout_window_minutes": "1"}, {"retention_days": "0"}],
)
def test_unsafe_settings_are_rejected(admin, change):
    form = {"lockout_threshold": "5", "lockout_window_minutes": "15", "retention_days": "30"}
    assert admin.post("/admin/settings", form | change).status_code == 422


def test_retention_never_touches_the_audit_log(admin, signed_in, travel, trail, db, audit_entries):
    before = len(audit_entries())
    travel(days=400)
    signed_in("analyst")
    assert db.query(ThrottleEvent).count() == 1  # only this sign-in's rate-limit entry
    db.commit()
    assert len(audit_entries()) > before
    assert trail.verify_chain(db).ok
