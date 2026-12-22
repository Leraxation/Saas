"""Database engine, session handling, and column types shared by all models."""

from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import Depends, Request
from sqlalchemy import DateTime, Dialect, Engine, create_engine, event, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.types import TypeDecorator


class Base(DeclarativeBase):
    """Base class for all ORM models."""


class UtcDateTime(TypeDecorator[datetime]):
    """A timezone-aware UTC datetime that round-trips on both PostgreSQL and SQLite."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Convert to UTC before storing, and refuse naive values."""
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetimes are not allowed")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Return an aware UTC value, since SQLite drops the timezone."""
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def build_engine(url: str) -> Engine:
    """Create an engine. Statement parameters are hidden so errors never log user data."""
    if not url.startswith("sqlite"):
        return create_engine(url, hide_parameters=True, pool_pre_ping=True)
    engine = create_engine(
        url, hide_parameters=True, connect_args={"check_same_thread": False, "timeout": 30}
    )
    event.listen(engine, "connect", _configure_sqlite)
    event.listen(engine, "begin", _begin_immediate)
    return engine


def _configure_sqlite(connection: Any, _record: object) -> None:  # noqa: ANN401
    connection.isolation_level = None  # SQLAlchemy, not the driver, issues BEGIN
    connection.execute("PRAGMA foreign_keys = ON")


def _begin_immediate(connection: Any) -> None:  # noqa: ANN401
    """Take the write lock up front, which gives SQLite a single writer path."""
    connection.exec_driver_sql("BEGIN IMMEDIATE")


def build_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create the session factory used by the app and its scripts."""
    return sessionmaker(engine, expire_on_commit=False)


def get_db(request: Request) -> Iterator[Session]:
    """Yield one database session per request."""
    with request.app.state.session_factory() as session:
        yield session


DbSession = Annotated[Session, Depends(get_db)]


def lock_for_transaction(db: Session, name: str) -> None:
    """Hold a named lock until the transaction ends.

    SQLite needs nothing here, because every transaction already holds its write lock.
    """
    if db.get_bind().dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:name, 0))"), {"name": name})


def check_audit_privileges(engine: Engine) -> None:
    """Refuse to run on PostgreSQL with a role that could change audit rows."""
    if engine.dialect.name != "postgresql":
        return
    query = text(
        "SELECT bool_or(has_table_privilege(current_user, 'audit_log', p))"
        " FROM unnest(ARRAY['UPDATE', 'DELETE', 'TRUNCATE']) AS p"
    )
    with engine.connect() as connection:
        if connection.scalar(query):
            raise RuntimeError(
                "the application database role must not be able to change audit rows"
            )
