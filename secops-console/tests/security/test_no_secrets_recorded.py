"""Drives every credential flow, then searches all logs and audit rows for the values."""

import logging

from sqlalchemy import inspect

from app.models import AuditRecord
from app.security.authentication import issue_setup_token
from tests.helpers import PASSWORD, Browser

SENTINEL = "S3ntinel-Password-77"


def test_credentials_never_reach_logs_or_audit_rows(app, accounts, db, audit_entries, travel):
    lines = []
    handler = logging.Handler(logging.DEBUG)
    handler.emit = lambda record: lines.append(logging.Formatter().format(record))
    for name in ("", "secops"):  # raw capture, before any redaction filter
        logging.getLogger(name).addHandler(handler)
    logging.getLogger("sqlalchemy.engine").setLevel(logging.INFO)
    try:
        secrets = drive_credential_flows(app, accounts, db, travel)
    finally:
        logging.getLogger("sqlalchemy.engine").setLevel(logging.NOTSET)
        for name in ("", "secops"):
            logging.getLogger(name).removeHandler(handler)

    columns = [column.key for column in inspect(AuditRecord).columns]
    rows = [str(getattr(row, column)) for row in audit_entries() for column in columns]
    assert any("auth" in row for row in rows)
    assert any("audit entry" in line for line in lines)
    haystack = "\n".join(lines + rows)
    for name, secret in secrets.items():
        assert secret not in haystack, f"{name} was recorded"


def drive_credential_flows(app, accounts, db, travel) -> dict[str, str]:
    user = accounts.create("admin", password_hash=None)
    setup_token = issue_setup_token(user)
    db.commit()
    session = Browser(app)
    session.submit_password(SENTINEL, SENTINEL)  # a password typed into the email field
    session.post("/setup", {"token": setup_token, "password": SENTINEL}, page="/setup")
    session.submit_password(user.email, SENTINEL)
    pending_cookie = session.http.cookies["__Host-secops_session"]
    session.enroll()
    travel(minutes=1)
    code = session.code()
    csrf_token = session.csrf("/account")
    form = {"current_password": SENTINEL, "new_password": PASSWORD}
    assert session.post("/account/password", form).status_code == 303
    active_cookie = session.http.cookies["__Host-secops_session"]
    session.http.post("/logout", data={"csrf_token": SENTINEL})
    assert session.post("/account/mfa/remove", {"code": code}).status_code == 303
    return {
        "old password": SENTINEL,
        "new password": PASSWORD,
        "setup token": setup_token,
        "pending session": pending_cookie,
        "active session": active_cookie,
        "CSRF token": csrf_token,
        "MFA secret": session.totp.secret,
        "MFA code": code,
    }
