import pytest
from pydantic import ValidationError
from sqlalchemy import select

from app import seed as seed_module
from app.models import User
from app.security.passwords import hash_password
from app.seed import SeedSettings, seed

VALID = {
    "admin_email": "Admin@Example.com",
    "admin_setup_token": "t" * 40,
    "auditor_email": "auditor@example.com",
}


def configure(**values):
    return SeedSettings(_env_file=None, **(VALID | values))


def test_first_run_creates_one_admin_and_one_auditor(db, trail):
    password_hash = hash_password("auditor password")
    assert seed(db, trail, configure(auditor_password_hash=password_hash))
    users = {user.role: user for user in db.scalars(select(User))}
    assert set(users) == {"admin", "auditor"}
    assert db.query(User).count() == 2
    assert users["admin"].email == "admin@example.com"
    assert users["admin"].password_hash is None
    assert "t" * 40 not in users["admin"].setup_token_hash
    assert users["auditor"].password_hash == password_hash
    result = trail.verify_chain(db)
    assert result.ok
    assert result.checked == 3


def test_second_run_changes_nothing(db, trail):
    accounts = configure(auditor_setup_token="u" * 40)
    assert seed(db, trail, accounts)
    assert not seed(db, trail, accounts)
    assert db.query(User).filter_by(role="auditor").count() == 1


@pytest.mark.parametrize(
    "values",
    [
        {},
        {"auditor_setup_token": "short"},
        {"auditor_password_hash": "plain text password"},
        {"auditor_setup_token": "u" * 40, "auditor_password_hash": "x"},
        {"auditor_setup_token": "u" * 40, "auditor_email": "admin@example.com"},
        {"auditor_setup_token": "u" * 40, "auditor_email": "not an email"},
    ],
)
def test_unusable_configuration_is_refused(values):
    with pytest.raises(ValidationError):
        configure(**values)


def test_command_seeds_the_configured_database(settings, db, monkeypatch, capsys):
    monkeypatch.setattr(seed_module, "get_settings", lambda: settings)
    monkeypatch.setattr(
        seed_module, "SeedSettings", lambda: configure(auditor_setup_token="u" * 40)
    )
    seed_module.main()
    seed_module.main()
    assert capsys.readouterr().out.splitlines() == [
        "Created the first admin and auditor.",
        "Already set up.",
    ]
