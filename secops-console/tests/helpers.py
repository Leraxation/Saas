"""A small browser and an account factory for API tests."""

import itertools
import re

import pyotp
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app import clock
from app.models import User
from app.security import passwords

PASSWORD = "correct horse battery staple"
_CSRF = re.compile(r'name="csrf_token" value="([0-9a-f]{64})"')
_KEY = re.compile(r'<code class="wrap">([A-Z2-7]{32})</code>')


class Accounts:
    def __init__(self, db: Session) -> None:
        self.db = db
        self.numbers = itertools.count(1)

    def create(self, role: str, **fields: object) -> User:
        values = {
            "email": f"{role or 'none'}{next(self.numbers)}@example.com",
            "password_hash": passwords.hash_password(PASSWORD),
        }
        user = User(role=role, **(values | fields))
        self.db.add(user)
        self.db.commit()
        return user


class Browser:
    """Keeps cookies and fills in CSRF tokens the way a real page would."""

    def __init__(self, app, address: str = "203.0.113.77") -> None:
        self.http = TestClient(
            app,
            base_url="https://testserver",
            follow_redirects=False,
            client=(address, 50000),
            raise_server_exceptions=False,
        )
        self.totp: pyotp.TOTP | None = None

    def get(self, path: str, **options):
        return self.http.get(path, **options)

    def csrf(self, page: str) -> str:
        return _CSRF.search(self.get(page).text).group(1)

    def send(self, method: str, path: str, data: dict | None = None, page: str = "/account"):
        """Submit a form with the token found on `page`."""
        fields = {"csrf_token": self.csrf(page), **(data or {})}
        return self.http.request(method, path, data=fields)

    def post(self, path: str, data: dict | None = None, page: str = "/account"):
        return self.send("POST", path, data, page)

    def submit_password(self, email: str, password: str = PASSWORD):
        return self.post("/login", {"email": email, "password": password}, page="/login")

    def code(self) -> str:
        """Return the code for the application's current time."""
        return self.totp.at(clock.utcnow())

    def enroll(self):
        self.totp = pyotp.TOTP(_KEY.search(self.get("/mfa/enroll").text).group(1))
        return self.post("/mfa/enroll", {"code": self.code()}, page="/mfa/enroll")

    def sign_in(self, email: str) -> None:
        response = self.submit_password(email)
        assert response.status_code == 303, response.text
        if self.get("/").headers.get("location") == "/mfa/enroll":
            assert self.enroll().status_code == 303
        assert self.get("/account").status_code == 200
