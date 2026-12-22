import sqlite3
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app import create_user as create_user_command
from app.db import transaction
from app.main import create_app
from app.security.audit import verify_chain
from app.security.audit_store import AuditLog
from app.security.users import hash_password, insert_user

SECRET = "test-secret-that-is-long-enough-0123456789"
PASSWORD = "correct horse battery"
ROLES = ("admin", "analyst", "auditor")
WRITE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


@pytest.fixture(scope="session")
def password_hash():
    return hash_password(PASSWORD)


@pytest.fixture
def app(tmp_path, password_hash):
    app = create_app(str(tmp_path / "test.db"), SECRET)
    with transaction(app.state.db_path) as conn:
        for role in ROLES:
            insert_user(conn, f"{role}-user", password_hash, role)
    return app


@pytest.fixture
def client(app):
    return TestClient(app)


def log_in(client, role):
    response = client.post("/login", json={"username": f"{role}-user", "password": PASSWORD})
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def read_log(app):
    with transaction(app.state.db_path) as conn:
        return list(AuditLog(conn))


def tamper(app, sql):
    """Change the log the way someone with the database file could."""
    conn = sqlite3.connect(app.state.db_path)
    conn.execute("DROP TRIGGER audit_log_no_update")
    conn.execute(sql)
    conn.commit()
    conn.close()


def endpoints(app):
    """Every method and path the app serves, with path parameters filled in."""
    found = []
    for route in app.routes:
        assert isinstance(route, APIRoute), f"unexpected route: {route}"
        found += [(method, route.path.replace("{asset_id}", "a1")) for method in route.methods]
    return found


# Login


def test_password_is_stored_as_an_argon2_hash(app):
    with transaction(app.state.db_path) as conn:
        stored = [row["password_hash"] for row in conn.execute("SELECT * FROM users")]
    assert len(stored) == 3
    assert all(value.startswith("$argon2id$") for value in stored)


def test_wrong_password_and_unknown_user_look_the_same(client):
    wrong = client.post("/login", json={"username": "admin-user", "password": "wrong"})
    unknown = client.post("/login", json={"username": "nobody", "password": PASSWORD})
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()


@pytest.mark.parametrize("secret", [None, "", "too-short"])
def test_app_will_not_start_without_a_strong_secret(tmp_path, monkeypatch, secret):
    monkeypatch.delenv("JWT_SECRET", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        create_app(str(tmp_path / "test.db"), secret)


# Tokens


def token(key=SECRET, algorithm="HS256", **claims):
    return jwt.encode(claims, key, algorithm=algorithm)


LATER = datetime.now(UTC) + timedelta(hours=1)
EARLIER = datetime.now(UTC) - timedelta(seconds=1)


@pytest.mark.parametrize(
    "bad_token",
    [
        "not-a-token",
        token(sub="auditor-user", exp=EARLIER),
        token(sub="auditor-user"),
        token(exp=LATER),
        token(sub="no-such-user", exp=LATER),
        token(key="another-secret-that-is-long-enough-0123", sub="auditor-user", exp=LATER),
        token(key=None, algorithm="none", sub="auditor-user", exp=LATER),
    ],
    ids=["garbage", "expired", "no expiry", "no user", "unknown user", "wrong key", "unsigned"],
)
def test_bad_tokens_are_rejected(client, bad_token):
    response = client.get("/audit", headers={"Authorization": f"Bearer {bad_token}"})
    assert response.status_code == 401


def test_valid_token_is_accepted(client):
    good = token(sub="auditor-user", exp=LATER)
    assert client.get("/audit", headers={"Authorization": f"Bearer {good}"}).status_code == 200


def test_role_change_applies_to_tokens_already_issued(app, client):
    headers = log_in(client, "auditor")
    assert client.get("/audit", headers=headers).status_code == 200
    with transaction(app.state.db_path) as conn:
        conn.execute("UPDATE users SET role = 'analyst' WHERE username = 'auditor-user'")
    assert client.get("/audit", headers=headers).status_code == 403


# Permissions


def test_auditor_can_read_audit(client):
    response = client.get("/audit", headers=log_in(client, "auditor"))
    assert response.status_code == 200
    body = response.json()
    assert body["chain_valid"] is True
    assert [(e["actor"], e["action"], e["outcome"]) for e in body["entries"]] == [
        ("auditor-user", "login", "success")
    ]


@pytest.mark.parametrize("role", ["analyst", "admin"])
def test_other_roles_cannot_read_audit(client, role):
    response = client.get("/audit", headers=log_in(client, role))
    assert response.status_code == 403
    assert "entries" not in response.json()


def test_auditor_gets_403_on_every_write_endpoint(app, client):
    headers = log_in(client, "auditor")
    writes = [(m, p) for m, p in endpoints(app) if m in WRITE_METHODS and p != "/login"]
    assert {("POST", "/users"), ("PATCH", "/assets/a1")} <= set(writes)
    for method, path in writes:
        # An empty object is invalid for some endpoints: the permission check must come first.
        response = client.request(method, path, headers=headers, json={})
        assert response.status_code == 403, f"{method} {path}"
        last = read_log(app)[-1]
        assert (last["target"], last["outcome"]) == (f"{method} {path}", "denied")


def test_auditor_cannot_create_a_user(app, client):
    new_user = {"username": "new-admin", "password": PASSWORD, "role": "admin"}
    response = client.post("/users", headers=log_in(client, "auditor"), json=new_user)
    assert response.status_code == 403
    with transaction(app.state.db_path) as conn:
        assert conn.execute("SELECT count(*) FROM users").fetchone()[0] == len(ROLES)


def test_every_endpoint_except_login_needs_a_token(app, client):
    for method, path in endpoints(app):
        if path != "/login":
            assert client.request(method, path, json={}).status_code == 401, f"{method} {path}"


@pytest.mark.parametrize("role", ["unknown", ""])
def test_unknown_or_missing_role_is_denied_everywhere(app, client, role):
    """This also proves that every endpoint except /login checks a permission."""
    headers = log_in(client, "analyst")
    with transaction(app.state.db_path) as conn:
        conn.execute("UPDATE users SET role = ? WHERE username = 'analyst-user'", (role,))
    for method, path in endpoints(app):
        if path != "/login":
            response = client.request(method, path, headers=headers, json={})
            assert response.status_code == 403, f"{method} {path}"


@pytest.mark.parametrize("role", ["analyst", "admin"])
def test_permitted_asset_update_says_it_is_not_implemented(client, role):
    response = client.patch("/assets/a1", headers=log_in(client, role), json={"name": "x"})
    assert response.status_code == 501


# Users


def test_admin_can_create_a_user_who_can_log_in(client):
    new_user = {"username": "dana", "password": PASSWORD, "role": "analyst"}
    headers = log_in(client, "admin")
    response = client.post("/users", headers=headers, json=new_user)
    assert response.status_code == 201
    assert response.json() == {"username": "dana", "role": "analyst"}
    login = client.post("/login", json={"username": "dana", "password": PASSWORD})
    assert login.status_code == 200
    assert client.post("/users", headers=headers, json=new_user).status_code == 409


@pytest.mark.parametrize(
    "change", [{"username": "No Spaces"}, {"password": "short"}, {"role": "superuser"}]
)
def test_invalid_new_users_are_rejected(client, change):
    new_user = {"username": "dana", "password": PASSWORD, "role": "analyst"} | change
    response = client.post("/users", headers=log_in(client, "admin"), json=new_user)
    assert response.status_code == 422


def test_command_creates_the_first_admin(tmp_path, monkeypatch):
    path = str(tmp_path / "new.db")
    monkeypatch.setenv("SECURITY_DB_PATH", path)
    monkeypatch.setattr("getpass.getpass", lambda prompt: PASSWORD)
    create_user_command.main(["first-admin", "admin"])
    client = TestClient(create_app(path, SECRET))
    login = client.post("/login", json={"username": "first-admin", "password": PASSWORD})
    assert login.status_code == 200


# Audit log


def test_verify_chain_is_false_after_an_entry_is_tampered_with(app, client):
    client.post("/login", json={"username": "admin-user", "password": "wrong"})
    headers = log_in(client, "auditor")
    assert verify_chain(read_log(app)) is True
    tamper(app, "UPDATE audit_log SET outcome = 'success' WHERE seq = 1")
    assert verify_chain(read_log(app)) is False
    assert client.get("/audit", headers=headers).json()["chain_valid"] is False


@pytest.mark.parametrize("sql", ["UPDATE audit_log SET actor = 'x'", "DELETE FROM audit_log"])
def test_database_refuses_to_change_the_log(app, client, sql):
    log_in(client, "admin")
    before = read_log(app)
    with (
        pytest.raises(sqlite3.IntegrityError, match="append-only"),
        transaction(app.state.db_path) as conn,
    ):
        conn.execute(sql)
    assert read_log(app) == before


def test_existing_database_file_is_made_private(app):
    path = Path(app.state.db_path)
    path.chmod(0o644)
    create_app(str(path), SECRET)
    assert path.stat().st_mode & 0o777 == 0o600


def test_log_survives_a_restart_and_the_chain_continues(app, client):
    log_in(client, "admin")
    restarted = create_app(app.state.db_path, SECRET)
    log_in(TestClient(restarted), "admin")
    entries = read_log(restarted)
    assert len(entries) == 2
    assert verify_chain(entries)


def test_simultaneous_writes_keep_the_chain_intact(app):
    def write(n):
        with transaction(app.state.db_path) as conn:
            AuditLog(conn).record("dana", "test", str(n), "success")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(write, range(100)))
    entries = read_log(app)
    assert len(entries) == 100
    assert verify_chain(entries)


def test_denied_requests_are_recorded(app, client):
    client.get("/audit", headers=log_in(client, "analyst"))
    last = read_log(app)[-1]
    assert (last["actor"], last["action"], last["target"], last["outcome"]) == (
        "analyst-user",
        "audit:read",
        "GET /audit",
        "denied",
    )


def test_passwords_and_tokens_never_reach_logs_or_error_responses(app, client, caplog, capfd):
    caplog.set_level("DEBUG")
    secret = "typed-in-the-wrong-box"
    client.post("/login", json={"username": secret, "password": secret})
    headers = log_in(client, "admin")
    new_user = {"username": "dana", "password": PASSWORD, "role": "analyst"}
    client.post("/users", headers=headers, json=new_user)
    invalid = client.post("/login", json={"username": "admin-user", "password": [secret]})
    assert invalid.status_code == 422
    assert secret not in invalid.text
    output = capfd.readouterr()
    logs = str(read_log(app)) + caplog.text + output.out + output.err
    for value in (secret, PASSWORD, "$argon2", headers["Authorization"].removeprefix("Bearer ")):
        assert value not in logs
