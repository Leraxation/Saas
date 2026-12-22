import csv
import hashlib
import io
import json
from datetime import timedelta

import pytest
from sqlalchemy import text

from app import clock
from app.models import AuditRecord
from tests.security.test_audit_chain import tamper


@pytest.fixture
def auditor(signed_in):
    return signed_in("auditor")


def newest(db):
    value = db.query(AuditRecord).order_by(AuditRecord.id.desc()).first().id
    db.commit()
    return value


def test_auditor_view_is_in_its_own_result(auditor, audit_entries):
    page = auditor.get("/audit")
    assert page.status_code == 200
    [entry] = audit_entries("audit.view")
    assert entry.actor_role == "auditor"
    assert entry.hash[:12] in page.text


def test_admin_can_read_and_analyst_cannot(signed_in, audit_entries):
    assert signed_in("admin").get("/audit").status_code == 200
    analyst = signed_in("analyst")
    for path in ("/audit", "/audit/export?format=csv&through=1"):
        assert analyst.get(path).status_code == 403
    assert analyst.post("/audit/verify").status_code == 403
    assert len(audit_entries("access.denied")) == 3
    assert "Audit log" not in analyst.get("/assets").text


def test_filters(auditor, accounts, browser, db):
    analyst = accounts.create("analyst")
    session = browser()
    session.submit_password(analyst.email, "wrong password")
    session.submit_password(analyst.email)
    session.get("/audit")

    def rows(query):
        response = auditor.get(f"/audit/export?format=json&through={newest(db)}&{query}")
        assert response.status_code == 200
        return [(row["action"], row["outcome"]) for row in response.json()]

    own = [("auth.login", "success"), ("access.denied", "denied")]
    assert rows(f"actor={analyst.email.upper()}") == own
    assert rows(f"actor={analyst.id}") == own
    assert rows("actor=nobody@example.com") == []
    assert rows("actor=%C2%B2") == []
    assert rows("action=auth.login&outcome=failure") == [("auth.login", "failure")]
    today = clock.utcnow().date()
    yesterday, tomorrow = today - timedelta(days=1), today + timedelta(days=1)
    assert rows(f"date_from={yesterday}&date_to={tomorrow}&outcome=denied") == own[1:]
    assert rows(f"date_to={yesterday}") == []
    assert rows(f"date_from={tomorrow}") == []
    page = auditor.get(f"/audit?actor={analyst.email}&action=&outcome=&date_from=&direction=asc")
    assert "1 of 1, 2 in total" in page.text


@pytest.mark.parametrize("query", ["date_to=9999-12-31", "date_from=x", "action=nope", "page=0"])
def test_invalid_filters_are_rejected(auditor, query):
    assert auditor.get(f"/audit?{query}").status_code == 422


def test_verify_button_reports_an_intact_log(auditor, audit_entries):
    page = auditor.post("/audit/verify")
    assert "The log is intact" in page.text
    assert audit_entries("audit.verify")[0].outcome == "success"


def test_verify_button_reports_the_broken_id(auditor, audit_entries, owner_engine):
    auditor.get("/audit")
    tamper(owner_engine, "UPDATE audit_log SET outcome = 'failure' WHERE id = 2")
    assert "broken at entry 2." in auditor.post("/audit/verify").text
    [entry] = audit_entries("audit.verify")
    assert (entry.outcome, entry.target_id) == ("failure", "2")


@pytest.mark.parametrize("file_format", ["csv", "json"])
def test_export_checksum_matches_the_bytes(auditor, db, audit_entries, file_format):
    auditor.get("/audit")
    query = f"format={file_format}&through={newest(db)}"
    export = auditor.get(f"/audit/export?{query}")
    checksum = hashlib.sha256(export.content).hexdigest()
    assert export.headers["x-checksum-sha256"] == checksum
    name = f"audit-log-{checksum[:12]}.{file_format}"
    assert export.headers["content-disposition"] == f'attachment; filename="{name}"'
    # Built after more entries were written, yet still for the same bytes.
    sidecar = auditor.get(f"/audit/export/checksum?{query}")
    assert sidecar.text == f"{checksum}  {name}\n"
    [entry] = audit_entries("audit.export")
    assert entry.target_id == f"{file_format}:{checksum}"


def test_exports_hold_every_field(auditor, db):
    through = newest(db)
    as_json = json.loads(auditor.get(f"/audit/export?format=json&through={through}").content)
    content = auditor.get(f"/audit/export?format=csv&through={through}").text
    as_csv = list(csv.DictReader(io.StringIO(content)))
    columns = [column.key for column in AuditRecord.__table__.columns]
    assert list(as_csv[0]) == columns
    assert len(as_json) == len(as_csv) == through
    for from_json, from_csv in zip(as_json, as_csv, strict=True):
        assert set(from_json) == set(columns)
        assert from_csv == {
            key: "" if value is None else str(value) for key, value in from_json.items()
        }
    assert [row["prev_hash"] for row in as_json[1:]] == [row["hash"] for row in as_json[:-1]]


def test_export_links_keep_the_filters(auditor):
    page = auditor.get("/audit?outcome=success").text
    assert "/audit/export?outcome=success&amp;format=csv&amp;through=" in page


def test_log_page_shows_no_write_controls_except_verify(auditor):
    page = auditor.get("/audit").text
    assert page.count('method="post"') == 2  # "Verify chain" and "Sign out"


def test_no_route_can_change_the_log(auditor, engine):
    for method in ("PUT", "PATCH", "DELETE"):
        assert auditor.send(method, "/audit").status_code == 405
    with engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM audit_log")) > 0
