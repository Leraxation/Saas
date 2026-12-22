"""The admin console: users and system settings."""

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Query, Request, Response
from sqlalchemy import Select, select

from app import accounts
from app.db import DbSession
from app.listing import get_or_404, paginate
from app.models import SystemSettings, User
from app.schemas.admin import InviteForm, RoleForm, SettingsForm, UserQuery
from app.schemas.common import PathId
from app.security.audit import Action
from app.security.authentication import SETUP_TOKEN_LIFETIME
from app.security.context import Principal
from app.security.guards import require
from app.security.permissions import Permission, Role
from app.web import redirect, render

router = APIRouter(prefix="/admin")

UserManager = Annotated[Principal, Depends(require(Permission.USERS_MANAGE))]
SettingsManager = Annotated[Principal, Depends(require(Permission.SYSTEM_SETTINGS))]

SORT_COLUMNS = {"email": User.email, "role": User.role, "created": User.created_at}


def _filtered(query: UserQuery) -> Select[tuple[User]]:
    statement = select(User)
    if query.q:
        statement = statement.where(User.email.icontains(query.q, autoescape=True))
    if query.role:
        statement = statement.where(User.role == query.role)
    if query.status:
        statement = statement.where(User.is_active.is_(query.status == "active"))
    return statement


@router.get("/users")
def list_users(
    request: Request, db: DbSession, principal: UserManager, query: Annotated[UserQuery, Query()]
) -> Response:
    """List users."""
    page = paginate(db, _filtered(query), User, SORT_COLUMNS[query.sort], query)
    context = {"page": page, "query": query, "roles": list(Role)}
    return render(request, "admin/users.html", principal, **context)


@router.post("/users")
def create_user(
    request: Request, db: DbSession, principal: UserManager, form: Annotated[InviteForm, Form()]
) -> Response:
    """Create a user and show their setup token once."""
    user, token = accounts.invite(db, principal.audit, form.email, form.role)
    db.commit()
    context = {"user": user, "token": token, "days": SETUP_TOKEN_LIFETIME.days}
    return render(request, "admin/invited.html", principal, 201, **context)


@router.put("/users/{user_id}")
@router.post("/users/{user_id}")
def update_user(
    db: DbSession, principal: UserManager, user_id: PathId, form: Annotated[RoleForm, Form()]
) -> Response:
    """Change a user's role."""
    accounts.change_role(db, principal.audit, get_or_404(db, User, user_id), form.role)
    db.commit()
    return redirect("/admin/users")


@router.delete("/users/{user_id}")
@router.post("/users/{user_id}/deactivate")
def deactivate_user(db: DbSession, principal: UserManager, user_id: PathId) -> Response:
    """Deactivate a user. Accounts are never erased."""
    accounts.deactivate(db, principal.audit, get_or_404(db, User, user_id))
    db.commit()
    return redirect("/admin/users")


@router.get("/settings")
def settings_page(
    request: Request, db: DbSession, principal: SettingsManager, saved: bool = False
) -> Response:
    """Show system settings."""
    values = db.get_one(SystemSettings, 1)
    return render(request, "admin/settings.html", principal, values=values, saved=saved)


@router.put("/settings")
@router.post("/settings")
def update_settings(
    db: DbSession, principal: SettingsManager, form: Annotated[SettingsForm, Form()]
) -> Response:
    """Save system settings."""
    values = db.get_one(SystemSettings, 1)
    for name, value in form.model_dump().items():
        setattr(values, name, value)
    principal.audit.record(db, Action.SETTINGS_UPDATE, "settings", values.id)
    db.commit()
    return redirect("/admin/settings?saved=true")
