import re
import sqlite3

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from app.security.permissions import ROLE_PERMISSIONS

USERNAME_PATTERN = r"^[a-z0-9._-]{3,64}$"
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_hasher = PasswordHasher()
# Checked when the username is unknown, so both failures take about the same time.
_DUMMY_HASH = _hasher.hash("no account uses this password")


class UserExists(Exception):
    pass


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    try:
        matches = _hasher.verify(password_hash or _DUMMY_HASH, password)
    except (VerificationError, InvalidHashError):
        return False
    return matches and password_hash is not None


def validate_new_user(username: str, password: str, role: str) -> None:
    if not re.fullmatch(USERNAME_PATTERN, username):
        raise ValueError("username must be 3 to 64 characters: a-z, 0-9, dot, dash or underscore")
    if not MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH:
        raise ValueError(
            f"password must be {MIN_PASSWORD_LENGTH} to {MAX_PASSWORD_LENGTH} characters"
        )
    if role not in ROLE_PERMISSIONS:
        raise ValueError(f"role must be one of: {', '.join(ROLE_PERMISSIONS)}")


def insert_user(conn, username: str, password_hash: str, role: str) -> None:
    try:
        conn.execute(
            "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
            (username, password_hash, role),
        )
    except sqlite3.IntegrityError as exc:
        raise UserExists(username) from exc


def find_user(conn, username: str) -> dict | None:
    row = conn.execute("SELECT * FROM users WHERE username = ?", (username,)).fetchone()
    return dict(row) if row else None
