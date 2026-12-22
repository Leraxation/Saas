import pytest

from app.security.audit import GENESIS_HASH, append_event, fetch_audit_log, verify_chain
from app.security.permissions import PermissionDenied

AUDITOR = {"role": "auditor"}


@pytest.fixture
def store():
    log = []
    for n in range(3):
        append_event(log, "dana", "login", f"host-{n}", "success")
    return log


def test_entries_are_chained(store):
    assert [r["prev"] for r in store] == [GENESIS_HASH, store[0]["hash"], store[1]["hash"]]
    assert verify_chain(store)
    assert verify_chain([])


@pytest.mark.parametrize("field", ["ts", "actor", "action", "target", "outcome", "prev", "hash"])
def test_editing_or_dropping_any_field_is_detected(store, field):
    original = store[1][field]
    store[1][field] = "changed"
    assert not verify_chain(store)
    store[1][field] = original
    assert verify_chain(store)
    del store[1][field]
    assert not verify_chain(store)


@pytest.mark.parametrize("index", [0, 1])
def test_removing_an_entry_before_the_last_is_detected(store, index):
    del store[index]
    assert not verify_chain(store)


def test_reordering_is_detected(store):
    store[0], store[1] = store[1], store[0]
    assert not verify_chain(store)


def test_known_limit_removal_from_the_end_is_not_detected(store):
    store.pop()
    assert verify_chain(store)


def test_known_limit_full_rewrite_is_not_detected(store):
    forged = []
    for r in store:
        append_event(forged, "someone-else", r["action"], r["target"], r["outcome"])
    assert verify_chain(forged)


def test_returned_records_cannot_change_the_log(store):
    append_event(store, "dana", "logout", "host-0", "success")["actor"] = "changed"
    fetched = fetch_audit_log(AUDITOR, store)
    assert fetched == store
    fetched[0]["actor"] = "changed"
    fetched.clear()
    assert len(store) == 4
    assert verify_chain(store)


@pytest.mark.parametrize("role", ["admin", "analyst", "unknown", None])
def test_only_auditors_can_fetch_the_log(store, role):
    with pytest.raises(PermissionDenied):
        fetch_audit_log({"role": role}, store)
