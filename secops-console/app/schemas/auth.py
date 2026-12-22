"""Forms for signing in and managing one's own account."""

from typing import Annotated

from pydantic import BaseModel, Field, SecretStr

from app.schemas.common import CleanText
from app.security.passwords import MAX_LENGTH

Password = Annotated[SecretStr, Field(min_length=1, max_length=MAX_LENGTH)]
Code = Annotated[str, Field(min_length=6, max_length=10)]


class LoginForm(BaseModel):
    """Email and password."""

    email: Annotated[CleanText, Field(min_length=1, max_length=254)]
    password: Password


class SetupForm(BaseModel):
    """A one-time setup token and the password to set with it."""

    token: Annotated[SecretStr, Field(min_length=1, max_length=200)]
    password: Password


class CodeForm(BaseModel):
    """A one-time code from an authenticator app."""

    code: Code


class PasswordChangeForm(BaseModel):
    """A password change, confirmed with the current password."""

    current_password: Password
    new_password: Password
