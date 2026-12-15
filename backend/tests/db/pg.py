"""Throwaway PostgreSQL databases for the `postgres` tests (ADR-0008).

Each test database is created on the server of LEDGERLENS_DATABASE_URL under a fresh
``ledgerlens_test_<hex>`` name and dropped afterwards. The development database itself is never
connected to, modified or truncated: administration goes through the ``postgres`` maintenance
database, and ``guard_test_database`` refuses any other name.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Connection, Engine, create_engine, make_url, text
from sqlalchemy.exc import OperationalError

from ledgerlens.db.engine import database_url

TEST_PREFIX = "ledgerlens_test_"
BACKEND = Path(__file__).resolve().parents[2]


def guard_test_database(name: str, development: str) -> None:
    if not name.startswith(TEST_PREFIX) or name == development:
        raise RuntimeError(f"refusing to use {name!r} as a test database")


def _admin_engine() -> tuple[Engine, str]:
    url = make_url(database_url())
    development = url.database or ""
    engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        with engine.connect():
            pass
    except OperationalError as error:  # fail explicitly, never skip
        engine.dispose()
        shown = url.render_as_string(hide_password=True)
        pytest.fail(
            f"PostgreSQL is unavailable at {shown} ({type(error).__name__}). "
            "Start it with `pnpm run db:up`; the postgres tests are mandatory at M3 handoffs.",
            pytrace=False,
        )
    return engine, development


@contextmanager
def throwaway_database() -> Iterator[str]:
    """Yield the URL of a new, empty database; drop it afterwards."""
    admin, development = _admin_engine()
    name = TEST_PREFIX + uuid.uuid4().hex[:12]
    guard_test_database(name, development)
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        yield make_url(database_url()).set(database=name).render_as_string(hide_password=False)
    finally:
        guard_test_database(name, development)
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def alembic_config(connection: Connection) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def migrate(connection: Connection, revision: str = "head") -> None:
    command.upgrade(alembic_config(connection), revision)
