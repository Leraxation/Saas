import pytest

from app.assets import update_asset
from app.security.permissions import PermissionDenied


@pytest.mark.parametrize("role", ["auditor", "unknown", None])
def test_roles_without_write_cannot_update_assets(role):
    with pytest.raises(PermissionDenied):
        update_asset({"role": role}, {}, "a1", {})


@pytest.mark.parametrize("role", ["admin", "analyst"])
def test_update_asset_fails_loudly_until_implemented(role):
    with pytest.raises(NotImplementedError):
        update_asset({"role": role}, {}, "a1", {})
