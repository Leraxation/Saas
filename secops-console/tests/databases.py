"""Creates one migrated template database, then a fast private copy for each test."""

import os
import shutil
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

ROOT = Path(__file__).resolve().parent.parent
APP_ROLE_PASSWORD = "test-only"
# Owner URL of a disposable PostgreSQL server, for example postgresql+psycopg://postgres@/postgres
POSTGRES_URL = os.environ.get("TEST_POSTGRES_URL")


def migrate(url: str) -> None:
    config = Config(ROOT / "alembic.ini")
    config.attributes["database_url"] = url
    command.upgrade(config, "head")


class SqliteDatabases:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.template = directory / "template.db"
        migrate(f"sqlite:///{self.template}")

    @contextmanager
    def copy(self) -> Iterator[tuple[str, str]]:
        path = self.directory / f"{uuid.uuid4().hex}.db"
        shutil.copy(self.template, path)
        yield f"sqlite:///{path}", f"sqlite:///{path}"
        path.unlink()

    def close(self) -> None:
        self.template.unlink()


class PostgresDatabases:
    """Tests run as the restricted application role; tampering uses the owner."""

    def __init__(self, server_url: str) -> None:
        self.server = make_url(server_url)
        self.admin = create_engine(self.server, isolation_level="AUTOCOMMIT")
        self.template = f"secops_template_{uuid.uuid4().hex[:8]}"
        self._run(f"CREATE DATABASE {self.template}")
        migrate(self._url(self.template))
        self._run(f"ALTER ROLE secops_app LOGIN PASSWORD '{APP_ROLE_PASSWORD}'")

    def _run(self, statement: str) -> None:
        with self.admin.connect() as connection:
            connection.execute(text(statement))

    def _url(self, name: str) -> str:
        return self.server.set(database=name).render_as_string(hide_password=False)

    @contextmanager
    def copy(self) -> Iterator[tuple[str, str]]:
        name = f"secops_test_{uuid.uuid4().hex[:12]}"
        self._run(f"CREATE DATABASE {name} TEMPLATE {self.template}")
        owner = self.server.set(database=name)
        app = owner.set(username="secops_app", password=APP_ROLE_PASSWORD)
        yield app.render_as_string(hide_password=False), self._url(name)
        self._run(f"DROP DATABASE {name} WITH (FORCE)")

    def close(self) -> None:
        self._run(f"DROP DATABASE {self.template} WITH (FORCE)")
        self.admin.dispose()
