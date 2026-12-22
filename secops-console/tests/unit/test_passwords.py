import hashlib

import httpx
import pytest

from app.security import passwords

BREACHED = "password123456"


@pytest.fixture
def breach_service(monkeypatch):
    requested = []

    def answer(url, **_options):
        requested.append(url)
        suffix = hashlib.sha1(BREACHED.encode()).hexdigest().upper()[5:]
        body = f"{'0' * 35}:0\r\n{suffix}:42"
        return httpx.Response(200, text=body, request=httpx.Request("GET", url))

    monkeypatch.setattr(httpx, "get", answer)
    return requested


def test_hash_is_argon2id_and_verifies():
    stored = passwords.hash_password("long enough password")
    assert stored.startswith("$argon2id$")
    assert passwords.verify_password(stored, "long enough password")
    assert not passwords.verify_password(stored, "something else")


@pytest.mark.parametrize("stored", [None, "", "not a hash"])
def test_unusable_hash_never_verifies(stored):
    assert not passwords.verify_password(stored, "placeholder for accounts that cannot sign in")


@pytest.mark.parametrize(
    ("length", "accepted"), [(11, False), (12, True), (128, True), (129, False)]
)
def test_length_policy(length, accepted):
    assert (passwords.policy_problem("x" * length, check_breaches=False) is None) is accepted


def test_breach_check_sends_only_a_hash_prefix(breach_service):
    assert "breach" in passwords.policy_problem(BREACHED, check_breaches=True)
    assert passwords.policy_problem("an unusual long password", check_breaches=True) is None
    prefix = hashlib.sha1(BREACHED.encode()).hexdigest().upper()[:5]
    assert breach_service[0] == f"https://api.pwnedpasswords.com/range/{prefix}"


def test_breach_check_is_off_by_default(breach_service, settings):
    assert settings.breached_password_check is False
    assert passwords.policy_problem(BREACHED, settings.breached_password_check) is None
    assert breach_service == []


def test_unreachable_breach_service_does_not_block(monkeypatch):
    def fail(*_args, **_options):
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(httpx, "get", fail)
    assert passwords.policy_problem(BREACHED, check_breaches=True) is None


def test_hash_format_check():
    assert passwords.is_valid_hash(passwords.hash_password("x"))
    assert not passwords.is_valid_hash("plain text")
