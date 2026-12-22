from collections.abc import Iterator

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app.config import Settings
from app.db import build_engine, build_session_factory
from app.security.audit import AuditSource, AuditTrail
from tests.databases import POSTGRES_URL, PostgresDatabases, SqliteDatabases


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
