"""Alembic environment. Uses the owner URL when set, otherwise the application URL."""

import os

from alembic import context

from app import models  # noqa: F401  (registers every table)
from app.config import get_settings
from app.db import Base, build_engine


def run() -> None:
    """Run migrations on a live connection."""
    configured = context.config.attributes.get("database_url")
    url = configured or os.environ.get("MIGRATION_DATABASE_URL") or get_settings().database_url
    engine = build_engine(url)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=Base.metadata)
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


run()
