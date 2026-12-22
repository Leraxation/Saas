from functools import wraps

ROLE_PERMISSIONS = {
    # No "audit:read" for admin: only auditors may read the full audit log.
    "admin":   {"users:manage", "data:read", "data:write"},
    "analyst": {"data:read", "data:write"},
    "auditor": {"data:read", "audit:read"},  # read-only by design
}

class PermissionDenied(Exception):
    pass

def has_permission(user: dict, permission: str) -> bool:
    """Deny by default: missing users, malformed or unknown roles, and missing permissions return False."""
    role = user.get("role") if isinstance(user, dict) else None
    return isinstance(role, str) and permission in ROLE_PERMISSIONS.get(role, set())

def require(permission: str):
    def decorator(func):
        @wraps(func)
        def wrapper(user, *args, **kwargs):
            if not has_permission(user, permission):
                name = user.get("name") if isinstance(user, dict) else None
                raise PermissionDenied(f"{name} lacks '{permission}'")
            return func(user, *args, **kwargs)
        return wrapper
    return decorator
