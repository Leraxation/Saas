from app.security.permissions import require


@require("audit:read")
def fetch_audit_log(user, store):
    return list(store)
