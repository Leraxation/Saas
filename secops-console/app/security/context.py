"""Works out who is making a request, for both access checks and the audit log."""

import hashlib
import hmac
import ipaddress
from dataclasses import dataclass, replace

from fastapi import Request

from app.config import Settings
from app.models import User, UserSession
from app.security import csrf
from app.security.audit import AuditSource
from app.security.permissions import has_permission
from app.security.sessions import Stage


@dataclass(frozen=True)
class Principal:
    """The signed-in user, as seen by one request."""

    user: User
    stage: Stage
    audit: AuditSource
    csrf_token: str

    def can(self, permission: str) -> bool:
        """Return whether the user holds a permission. Templates use this to hide controls."""
        return has_permission(self.user.role, permission)


def mask_ip(settings: Settings, address: str | None) -> str | None:
    """Shorten or hash an address so the log does not hold a full one."""
    try:
        ip = ipaddress.ip_address(address or "")
    except ValueError:
        return None
    if settings.audit_ip_mode == "hash":
        key = settings.derive_key("ip-address")
        return hmac.new(key, ip.packed, hashlib.sha256).hexdigest()
    prefix = 24 if ip.version == 4 else 48
    return str(ipaddress.ip_network((ip, prefix), strict=False))


def anonymous_source(request: Request) -> AuditSource:
    """Describe a request from someone who has not signed in."""
    state = request.app.state
    address = request.client.host if request.client else None
    return AuditSource(
        trail=state.audit_trail,
        actor_id=None,
        actor_role="anonymous",
        request_id=request.state.request_id,
        source_ip=mask_ip(state.settings, address),
    )


def source_for(request: Request, user: User) -> AuditSource:
    """Describe a request made by a known user."""
    return replace(anonymous_source(request), actor_id=user.id, actor_role=user.role or "none")


def build_principal(request: Request, session: UserSession, raw_token: str) -> Principal:
    """Combine a live session with the request it arrived on."""
    return Principal(
        user=session.user,
        stage=Stage(session.stage),
        audit=source_for(request, session.user),
        csrf_token=csrf.token_for(request.app.state.settings.derive_key("csrf"), raw_token),
    )
