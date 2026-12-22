import pytest

from app.security.permissions import (
    ROLE_PERMISSIONS,
    PermissionDenied,
    has_permission,
    require,
)


def test_role_permissions_are_exactly_as_agreed():
    assert ROLE_PERMISSIONS == {
        "admin": {"users:manage", "data:read", "data:write"},
        "analyst": {"data:read", "data:write"},
        "auditor": {"data:read", "audit:read"},
    }


def test_only_auditor_can_read_the_audit_log():
    allowed = {role for role in ROLE_PERMISSIONS if has_permission({"role": role}, "audit:read")}
    assert allowed == {"auditor"}


def test_auditor_is_read_only():
    assert all(p.endswith(":read") for p in ROLE_PERMISSIONS["auditor"])


@pytest.mark.parametrize(
    "user",
    [None, "admin", {}, {"role": None}, {"role": "unknown"}, {"role": "Admin"}, {"role": ["admin"]}, {"role": {}}],
)
def test_missing_or_malformed_users_and_roles_are_denied(user):
    assert not has_permission(user, "data:read")
    with pytest.raises(PermissionDenied):
        require("data:read")(lambda user: "secret")(user)


def test_unknown_permission_is_denied():
    assert not has_permission({"role": "admin"}, "data:delete")


def test_require_calls_the_function_when_allowed():
    @require("data:write")
    def save(user, value, *, suffix=""):
        """Save a value."""
        return value + suffix

    assert save({"role": "analyst"}, "a", suffix="b") == "ab"
    assert save.__name__ == "save"
    assert save.__doc__ == "Save a value."


def test_require_blocks_the_function_when_denied():
    calls = []

    @require("data:write")
    def save(user):
        calls.append(user)

    with pytest.raises(PermissionDenied, match="Dana lacks 'data:write'"):
        save({"name": "Dana", "role": "auditor"})
    assert calls == []
