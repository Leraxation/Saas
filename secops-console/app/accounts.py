"""Changes admins make to other people's accounts. Every change is audited."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User
from app.security.audit import Action, AuditSource
from app.security.authentication import issue_setup_token, normalise_email
from app.security.permissions import Permission, Role, has_permission, roles_holding
from app.security.sessions import revoke_user_sessions


def invite(db: Session, source: AuditSource, email: str, role: Role) -> tuple[User, str]:
    """Create a user and return their one-time token.

    Inviting an address again replaces the token, as long as it was never used.
    """
    email = normalise_email(email)
    user = db.scalar(select(User).where(User.email == email).with_for_update())
    if user is None:
        user = User(email=email, role=role)
        db.add(user)
        action = Action.USER_CREATE
    elif user.password_hash is None and user.is_active:
        action = Action.USER_REINVITE
        change_role(db, source, user, role)
    else:
        raise HTTPException(409, "An account with this email already exists.")
    token = issue_setup_token(user)
    db.flush()
    source.record(db, action, "user", user.id)
    return user, token


def change_role(db: Session, source: AuditSource, user: User, role: Role) -> None:
    """Give a user a new role and sign them out, so it applies from their next sign-in."""
    if user.role == role:
        return
    if not has_permission(role, Permission.USERS_MANAGE):
        _require_another_admin(db, user)
    user.role = role
    revoke_user_sessions(db, user.id)
    source.record(db, Action.USER_ROLE_CHANGE, "user", user.id)


def deactivate(db: Session, source: AuditSource, user: User) -> None:
    """Block a user from signing in. The account stays, so audit entries keep their actor."""
    if not user.is_active:
        return
    _require_another_admin(db, user)
    user.is_active = False
    revoke_user_sessions(db, user.id)
    source.record(db, Action.USER_DEACTIVATE, "user", user.id)


def _require_another_admin(db: Session, user: User) -> None:
    """Refuse to remove the last admin who can sign in.

    Locking the rows stops two admins from removing each other at the same moment.
    """
    if not has_permission(user.role, Permission.USERS_MANAGE):
        return
    query = select(User.id).where(
        User.role.in_(roles_holding(Permission.USERS_MANAGE)),
        User.is_active,
        User.password_hash.is_not(None),
    )
    admins = set(db.scalars(query.order_by(User.id).with_for_update()))
    if not admins - {user.id}:
        raise HTTPException(409, "This is the last active admin. Add another admin first.")
