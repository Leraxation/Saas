import pytest

from app.security.permissions import (
    ROLE_PERMISSIONS,
    Permission,
    Role,
    has_permission,
    requires_mfa,
)

READS = {"assets:read", "findings:read", "incidents:read"}
WRITES = {"assets:write", "findings:write", "incidents:write"}
AUDIT = {"audit:read", "audit:verify", "audit:export"}
EXPECTED = {
    "admin": READS | WRITES | AUDIT | {"users:manage", "system:settings"},
    "analyst": READS | WRITES,
    "auditor": READS | AUDIT,
}


@pytest.mark.parametrize("role", EXPECTED)
@pytest.mark.parametrize("permission", list(Permission))
def test_matrix_matches_the_specification(role, permission):
    assert has_permission(role, permission) is (permission in EXPECTED[role])


@pytest.mark.parametrize("role", [None, "", "root", "ADMIN", "admin ", 1, ["admin"]])
def test_unknown_or_missing_roles_hold_nothing(role):
    assert not any(has_permission(role, permission) for permission in Permission)


def test_unknown_permission_is_denied():
    assert not has_permission(Role.ADMIN, "everything")


def test_auditor_holds_no_write_or_admin_permission():
    held = {str(permission) for permission in ROLE_PERMISSIONS[Role.AUDITOR]}
    assert not held & (WRITES | {"users:manage", "system:settings"})


def test_role_table_cannot_be_changed_at_runtime():
    with pytest.raises(TypeError):
        ROLE_PERMISSIONS[Role.AUDITOR] = frozenset(Permission)


def test_mfa_is_mandatory_for_admin_and_auditor():
    assert requires_mfa("admin")
    assert requires_mfa("auditor")
    assert requires_mfa("root")
    assert not requires_mfa("analyst")
