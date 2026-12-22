"""Forms and filters for the admin console."""

from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field

from app.schemas.common import Blankable, ListQuery, SearchText
from app.security.permissions import Role


class InviteForm(BaseModel):
    """A new user, who sets their own password with a one-time token."""

    email: Annotated[EmailStr, Field(max_length=254)]
    role: Role


class RoleForm(BaseModel):
    """A user's new role."""

    role: Role


class SettingsForm(BaseModel):
    """System settings with safe bounds."""

    lockout_threshold: Annotated[int, Field(ge=3, le=10)]
    lockout_window_minutes: Annotated[int, Field(ge=5, le=1440)]
    retention_days: Annotated[int, Field(ge=1, le=365)]


class UserQuery(ListQuery):
    """Filters and sorting for the user list."""

    sort: Literal["email", "role", "created"] = "email"
    direction: Literal["asc", "desc"] = "asc"
    q: SearchText = None
    role: Annotated[Role | None, Blankable] = None
    status: Annotated[Literal["active", "inactive"] | None, Blankable] = None
