"""The only place that decides what each role may do. Anything not listed is denied."""

from collections.abc import Mapping
from enum import StrEnum
from types import MappingProxyType


class Role(StrEnum):
    """Known roles."""

    ADMIN = "admin"
    ANALYST = "analyst"
    AUDITOR = "auditor"


class Permission(StrEnum):
    """Everything a route can require."""

    USERS_MANAGE = "users:manage"
    ASSETS_READ = "assets:read"
    ASSETS_WRITE = "assets:write"
    FINDINGS_READ = "findings:read"
    FINDINGS_WRITE = "findings:write"
    INCIDENTS_READ = "incidents:read"
    INCIDENTS_WRITE = "incidents:write"
    AUDIT_READ = "audit:read"
    AUDIT_VERIFY = "audit:verify"
    AUDIT_EXPORT = "audit:export"
    SYSTEM_SETTINGS = "system:settings"


_READ = frozenset({Permission.ASSETS_READ, Permission.FINDINGS_READ, Permission.INCIDENTS_READ})
_WRITE = frozenset({Permission.ASSETS_WRITE, Permission.FINDINGS_WRITE, Permission.INCIDENTS_WRITE})
_AUDIT = frozenset({Permission.AUDIT_READ, Permission.AUDIT_VERIFY, Permission.AUDIT_EXPORT})
_ADMINISTER = frozenset({Permission.USERS_MANAGE, Permission.SYSTEM_SETTINGS})

ROLE_PERMISSIONS: Mapping[str, frozenset[Permission]] = MappingProxyType(
    {
        Role.ADMIN: _READ | _WRITE | _AUDIT | _ADMINISTER,
        Role.ANALYST: _READ | _WRITE,
        Role.AUDITOR: _READ | _AUDIT,  # read-only by design
    }
)

_MFA_REQUIRED = frozenset({Role.ADMIN, Role.AUDITOR})


def has_permission(role: str | None, permission: str) -> bool:
    """Return whether a role holds a permission. Unknown or missing roles hold none."""
    if not isinstance(role, str):
        return False
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def requires_mfa(role: str | None) -> bool:
    """Return whether MFA is mandatory. Unknown roles get the stricter answer."""
    return role in _MFA_REQUIRED or role not in ROLE_PERMISSIONS


def roles_holding(permission: Permission) -> list[str]:
    """Return every role that holds a permission."""
    return [str(role) for role, held in ROLE_PERMISSIONS.items() if permission in held]
