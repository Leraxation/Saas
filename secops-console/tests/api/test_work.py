import re

import pytest

from app.models import Asset, AssetTag, Finding, Incident, IncidentComment
from app.models.work import FINDING_TRANSITIONS, FindingStatus

ASSET = {
    "name": "Payments API",
    "owner": "Platform",
    "criticality": "high",
    "environment": "production",
    "tags": "PCI, internet-facing, pci",
}


@pytest.fixture
def analyst(signed_in):
    return signed_in("analyst")


def create(session, path, data):
    response = session.post(path, data)
    assert response.status_code == 303, response.text
    return response.headers["location"]


def finding_form(asset_path, **values):
    fields = {
        "asset_id": asset_path.rsplit("/", 1)[1],
        "title": "Outdated TLS",
        "severity": "7.5",
        "description": "d",
        "evidence_notes": "e",
    }
    return fields | values


def test_asset_lifecycle_is_audited(analyst, db, audit_entries):
    path = create(analyst, "/assets", ASSET)
    page = analyst.get(path).text
    assert "Payments API" in page
    assert page.count(">pci<") == 1
    updated = ASSET | {"name": "Billing API", "tags": "pci, new"}
    assert analyst.send("PUT", path, updated).status_code == 303
    assert "Billing API" in analyst.get(path).text
    assert {tag.name for tag in db.query(AssetTag)} == {"pci", "new"}
    db.commit()
    assert analyst.send("DELETE", path).headers["location"] == "/assets"
    assert analyst.get(path).status_code == 404
    entries = [entry for entry in audit_entries() if entry.target_type == "asset"]
    assert [entry.action for entry in entries] == ["asset.create", "asset.update", "asset.delete"]
    assert {entry.target_id for entry in entries} == {path.rsplit("/", 1)[1]}


def test_html_forms_can_edit_and_delete(analyst):
    path = create(analyst, "/assets", ASSET)
    assert 'value="Payments API"' in analyst.get(f"{path}/edit").text
    assert analyst.post(path, ASSET | {"owner": "Finance"}).status_code == 303
    assert "Finance" in analyst.get(path).text
    assert analyst.post(f"{path}/delete").status_code == 303


@pytest.mark.parametrize(
    "change",
    [
        {"name": ""},
        {"name": "   "},
        {"name": "x" * 201},
        {"name": "nul\x00byte"},
        {"criticality": "extreme"},
        {"environment": "moon"},
        {"tags": "x" * 51},
        {"tags": ",".join(str(number) for number in range(21))},
    ],
)
def test_invalid_assets_are_rejected(analyst, db, change):
    assert analyst.post("/assets", ASSET | change).status_code == 422
    assert db.query(Asset).count() == 0


@pytest.mark.parametrize("severity", ["-0.1", "10.1", "5.55", "high", "NaN", ""])
def test_invalid_severity_is_rejected(analyst, severity):
    asset = create(analyst, "/assets", ASSET)
    form = finding_form(asset, severity=severity)
    assert analyst.post("/findings", form).status_code == 422


def test_finding_lifecycle(analyst, audit_entries):
    asset = create(analyst, "/assets", ASSET)
    assert "Payments API" in analyst.get(f"/findings/new?asset_id={asset.rsplit('/')[-1]}").text
    path = create(analyst, "/findings", finding_form(asset))
    page = analyst.get(path).text
    assert "7.5 High" in page
    assert "Open" in page
    assert analyst.get(f"{path}/edit").status_code == 200
    changed = finding_form(asset, severity="0.0", status="triaged")
    assert analyst.send("PUT", path, changed).status_code == 303
    assert "0.0 Low" in analyst.get(path).text
    assert analyst.post(f"{asset}/delete").status_code == 409
    assert analyst.send("DELETE", path).status_code == 303
    assert analyst.post(f"{asset}/delete").status_code == 303
    actions = [entry.action for entry in audit_entries() if entry.target_type == "finding"]
    assert actions == ["finding.create", "finding.update", "finding.delete"]


def test_finding_needs_an_existing_asset(analyst):
    assert "Add an asset first" in analyst.get("/findings/new").text
    assert analyst.post("/findings", finding_form("/assets/99")).status_code == 409
    assert analyst.post("/findings", finding_form("/assets/99999999999")).status_code == 422


@pytest.mark.parametrize("start", list(FindingStatus))
def test_finding_status_follows_the_workflow(analyst, db, start):
    asset = create(analyst, "/assets", ASSET)
    path = create(analyst, "/findings", finding_form(asset))
    for target in FindingStatus:
        db.query(Finding).update({"status": start})
        db.commit()
        allowed = target == start or target in FINDING_TRANSITIONS[start]
        response = analyst.post(path, finding_form(asset, status=target))
        assert response.status_code == (303 if allowed else 409)


def test_incident_lifecycle(analyst, db, audit_entries):
    asset = create(analyst, "/assets", ASSET)
    finding = create(analyst, "/findings", finding_form(asset)).rsplit("/", 1)[1]
    form = {"title": "Suspicious login", "severity": "high", "finding_ids": [finding]}
    path = create(analyst, "/incidents", form)
    assert "Outdated TLS" in analyst.get(path).text
    assert "Suspicious login" in analyst.get(f"/findings/{finding}").text
    assert f'value="{finding}" selected' in analyst.get(f"{path}/edit").text
    assert "Outdated TLS" in analyst.get("/incidents/new").text
    assert analyst.post(f"{path}/comments", {"body": "Reset the account"}).status_code == 303
    assert analyst.post(f"{path}/comments", {"body": "  "}).status_code == 422
    assert "Reset the account" in analyst.get(path).text
    unlinked = {"title": "Suspicious login", "severity": "low", "status": "contained"}
    assert analyst.send("PUT", path, unlinked).status_code == 303
    assert "Outdated TLS" not in analyst.get(path).text
    assert analyst.post(path, form | {"finding_ids": ["999"]}).status_code == 409
    assert analyst.post(path, form).status_code == 303
    assert analyst.send("DELETE", path).status_code == 303
    assert (db.query(Incident).count(), db.query(IncidentComment).count()) == (0, 0)
    assert db.query(Finding).count() == 1
    db.commit()
    actions = [entry.action for entry in audit_entries() if entry.target_type == "incident"]
    assert actions == [
        "incident.create",
        "incident.comment",
        "incident.update",
        "incident.update",
        "incident.delete",
    ]


def test_a_rejected_change_leaves_no_trace(analyst, db, audit_entries):
    asset = create(analyst, "/assets", ASSET)
    path = create(analyst, "/findings", finding_form(asset))
    before = len(audit_entries())
    form = finding_form(asset, title="Renamed", status="mitigated")
    assert analyst.post(path, form).status_code == 409
    assert db.query(Finding).one().title == "Outdated TLS"
    db.commit()
    assert len(audit_entries()) == before


def test_output_is_escaped(analyst):
    payload = '<script>alert(1)</script>"><img src=x>'
    path = create(analyst, "/assets", ASSET | {"name": payload, "tags": "<b>"})
    for page in (path, f"{path}/edit", "/assets", "/assets?q=%22%3E%3Cscript%3E"):
        text = analyst.get(page).text
        assert "<script>" not in text
        assert "<img" not in text
        assert "<b>" not in text


@pytest.fixture
def many_assets(db):
    levels = ["low", "critical", "medium", "high"]
    for number in range(30):
        db.add(
            Asset(
                name=f"asset-{number:02}",
                owner="Ops" if number % 2 else "Dev_Team",
                criticality=levels[number % 4],
                environment="test" if number < 3 else "production",
                tags=[AssetTag(name="edge")] if number == 7 else [],
            )
        )
    db.commit()


def names(page):
    return re.findall(r">(asset-\d\d)<", page.text)


def test_asset_list_pages_sorts_and_filters(analyst, many_assets):
    first = analyst.get("/assets?sort=name&direction=asc")
    assert names(first) == [f"asset-{number:02}" for number in range(25)]
    assert "Page 1 of 2, 30 in total" in first.text
    second = analyst.get("/assets?sort=name&direction=asc&page=2")
    assert len(names(second)) == 5
    assert names(analyst.get("/assets?environment=test&sort=name&direction=asc")) == [
        "asset-00",
        "asset-01",
        "asset-02",
    ]
    assert names(analyst.get("/assets?tag=EDGE")) == ["asset-07"]
    assert names(analyst.get("/assets?q=ASSET-1&criticality=critical&sort=name")) == [
        "asset-17",
        "asset-13",
    ]
    assert len(names(analyst.get("/assets?q=v_t"))) == 15
    assert names(analyst.get("/assets?q=%25")) == []
    top = names(analyst.get("/assets?sort=criticality"))[:7]
    assert all(int(name[-2:]) % 4 == 1 for name in top)
    assert "No assets match" in analyst.get("/assets?page=99").text


@pytest.mark.parametrize("query", ["sort=password", "direction=up", "page=0", "criticality=x"])
def test_unknown_list_options_are_rejected(analyst, query):
    assert analyst.get(f"/assets?{query}").status_code == 422


@pytest.mark.parametrize("sort", ["title", "asset", "severity", "status", "updated"])
def test_finding_list(analyst, sort):
    asset = create(analyst, "/assets", ASSET)
    create(analyst, "/findings", finding_form(asset, title="Minor", severity="2.0"))
    create(analyst, "/findings", finding_form(asset, title="Major", severity="9.8"))
    asset_id = asset.rsplit("/", 1)[1]
    everything = analyst.get(f"/findings?sort={sort}&status=&min_severity=&asset_id={asset_id}")
    assert "Minor" in everything.text
    filtered = analyst.get(f"/findings?sort={sort}&min_severity=9&status=open&q=maj").text
    assert "Major" in filtered
    assert "Minor" not in filtered


@pytest.mark.parametrize("sort", ["title", "severity", "status", "created", "updated"])
def test_incident_list(analyst, sort):
    create(analyst, "/incidents", {"title": "Phishing wave", "severity": "low"})
    create(analyst, "/incidents", {"title": "Data leak", "severity": "critical"})
    assert "Phishing wave" in analyst.get(f"/incidents?sort={sort}").text
    filtered = analyst.get(f"/incidents?sort={sort}&severity=critical&status=open&q=leak").text
    assert "Data leak" in filtered
    assert "Phishing wave" not in filtered


@pytest.mark.parametrize("path", ["/assets/1", "/findings/1", "/incidents/1", "/nowhere"])
def test_missing_records_answer_404(analyst, path):
    assert analyst.get(path).status_code == 404


def test_oversized_ids_are_rejected(analyst):
    assert analyst.get("/assets/99999999999999").status_code == 422
