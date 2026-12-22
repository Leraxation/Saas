from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from argon2 import PasswordHasher
from sqlalchemy import Engine, select
from sqlalchemy.orm import Session

from app import clock
from app.config import Settings
from app.db import build_engine, build_session_factory
from app.main import create_app
from app.models import AuditRecord
from app.security import passwords
from app.security.audit import AuditSource, AuditTrail
from tests.databases import POSTGRES_URL, PostgresDatabases, SqliteDatabases
from tests.helpers import Accounts, Browser


@pytest.fixture(scope="session")
def databases(tmp_path_factory):
    if POSTGRES_URL:
        manager = PostgresDatabases(POSTGRES_URL)
    else:
        manager = SqliteDatabases(tmp_path_factory.mktemp("db"))
    yield manager
    manager.close()


@pytest.fixture
def database_urls(databases) -> Iterator[tuple[str, str]]:
    with databases.copy() as urls:
        yield urls


@pytest.fixture
def settings(database_urls) -> Settings:
    return Settings(
        _env_file=None,
        database_url=database_urls[0],
        secret_key="s" * 40,
        audit_anchor_key="a" * 40,
        rate_limit_per_minute=1000,
    )


@pytest.fixture
def engine(settings) -> Iterator[Engine]:
    engine = build_engine(settings.database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def owner_engine(database_urls) -> Iterator[Engine]:
    """The table owner's connection, standing in for an attacker with database access."""
    engine = build_engine(database_urls[1])
    yield engine
    engine.dispose()


@pytest.fixture
def db(engine) -> Iterator[Session]:
    with build_session_factory(engine)() as session:
        yield session


@pytest.fixture
def trail(settings) -> AuditTrail:
    return AuditTrail(settings.audit_anchor_key.get_secret_value().encode())


@pytest.fixture
def source(trail) -> AuditSource:
    return AuditSource(trail, actor_id=1, actor_role="admin", request_id="r-1", source_ip=None)


@pytest.fixture(autouse=True)
def fast_hashing(monkeypatch):
    """Use cheap argon2 parameters; the algorithm and format stay the same."""
    cheap = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)
    monkeypatch.setattr(passwords, "_hasher", cheap)
    passwords._placeholder_hash.cache_clear()


@pytest.fixture
def travel(monkeypatch):
    """Move the application's clock forward."""
    offset = timedelta()

    def move(**delta):
        nonlocal offset
        offset += timedelta(**delta)

    monkeypatch.setattr(clock, "utcnow", lambda: datetime.now(UTC) + offset)
    return move


@pytest.fixture
def app(settings, db, trail):
    trail.initialise(db)
    db.commit()
    return create_app(settings)


@pytest.fixture
def accounts(db) -> Accounts:
    return Accounts(db)


@pytest.fixture
def browser(app) -> Callable[[], Browser]:
    return lambda: Browser(app)


@pytest.fixture
def signed_in(browser, accounts) -> Callable[[str], Browser]:
    """Return a browser that has completed sign-in, MFA included, for a role."""

    def sign_in(role: str) -> Browser:
        user = accounts.create(role)
        session = browser()
        session.sign_in(user.email)
        return session

    return sign_in


@pytest.fixture
def audit_entries(db):
    """Read the log as (action, outcome) pairs, or as records."""

    def read(action: str | None = None) -> list[AuditRecord]:
        db.commit()
        query = select(AuditRecord).order_by(AuditRecord.id)
        records = list(db.scalars(query.where(AuditRecord.action == action) if action else query))
        db.commit()
        return records

    return read
