import pytest

from app.assets import update_asset
from app.audit import fetch_audit_log
from app.security.permissions import PermissionDenied


def test_auditor_gets_a_copy_of_the_audit_log():
    store = [{"event": "login"}]
    result = fetch_audit_log({"role": "auditor"}, store)
    assert result == store
    assert result is not store


@pytest.mark.parametrize("role", ["admin", "analyst", "unknown", None])
def test_everyone_else_is_denied_the_audit_log(role):
    with pytest.raises(PermissionDenied):
        fetch_audit_log({"role": role}, [])


@pytest.mark.parametrize("role", ["auditor", "unknown", None])
def test_roles_without_write_cannot_update_assets(role):
    with pytest.raises(PermissionDenied):
        update_asset({"role": role}, {}, "a1", {})


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_update_asset_fails_loudly_until_implemented(role):
    with pytest.raises(NotImplementedError):
        update_asset({"role": role}, {}, "a1", {})
