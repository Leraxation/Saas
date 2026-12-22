import pytest
from sqlalchemy import update

from app.models import Asset, Finding, Incident, User

PAGES = ["/assets", "/assets/1", "/findings", "/findings/1", "/incidents", "/incidents/1"]
WRITE_ROUTES = [
    (method, path)
    for name in ("assets", "findings", "incidents")
    for method, path in [
        ("POST", f"/{name}"),
        ("POST", f"/{name}/1"),
        ("PUT", f"/{name}/1"),
        ("DELETE", f"/{name}/1"),
        ("POST", f"/{name}/1/delete"),
        ("GET", f"/{name}/new"),
        ("GET", f"/{name}/1/edit"),
    ]
] + [("POST", "/incidents/1/comments")]


@pytest.fixture
def records(db):
    asset = Asset(id=1, name="A", owner="O", criticality="low", environment="test")
    finding = Finding(id=1, asset=asset, title="F", severity=5, description="", evidence_notes="")
    db.add_all([finding, Incident(id=1, title="I", severity="low", findings=[finding])])
    db.commit()


@pytest.mark.parametrize(("method", "path"), WRITE_ROUTES)
def test_auditor_cannot_write(signed_in, records, audit_entries, method, path):
    auditor = signed_in("auditor")
    data = {"name": "x", "title": "x", "body": "x"}
    response = auditor.get(path) if method == "GET" else auditor.send(method, path, data)
    assert response.status_code == 403
    [entry] = audit_entries("access.denied")
    assert (entry.actor_role, entry.outcome) == ("auditor", "denied")
    assert entry.target_id.startswith(method)


@pytest.mark.parametrize("path", PAGES)
def test_auditor_reads_everything_and_sees_no_write_controls(signed_in, records, path):
    page = signed_in("auditor").get(path)
    assert page.status_code == 200
    for control in ("/new", "/edit", "/delete", "/comments"):
        assert control not in page.text
    assert page.text.count('method="post"') == 1  # only "Sign out"


@pytest.mark.parametrize("path", PAGES)
def test_analyst_sees_write_controls(signed_in, records, path):
    page = signed_in("analyst").get(path).text
    assert "/new" in page or "/edit" in page


@pytest.mark.parametrize("role", ["", "root", "ADMIN"])
@pytest.mark.parametrize("path", PAGES)
def test_missing_or_unknown_role_is_denied(signed_in, records, db, role, path):
    session = signed_in("admin")
    db.execute(update(User).values(role=role))
    db.commit()
    assert session.get(path).status_code == 403
    assert session.send("DELETE", path).status_code in {403, 405}
