"""Throwaway PostgreSQL databases for the `postgres` tests (ADR-0008).

Each test database is created on the server of LEDGERLENS_DATABASE_URL under a fresh
``ledgerlens_test_<hex>`` name and dropped afterwards. The development database itself is never
connected to, modified or truncated: administration goes through the ``postgres`` maintenance
database, ``guard_test_database`` refuses any other name, URL query parameters may not
override the database, and every new physical connection is checked with ``current_database()``.
"""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import URL, Connection, Engine, create_engine, event, make_url, text
from sqlalchemy.exc import OperationalError

from ledgerlens.db.engine import database_url

TEST_PREFIX = "ledgerlens_test_"
BACKEND = Path(__file__).resolve().parents[2]


# Connection parameters that could select a database other than the URL path's (libpq reads
# `service` from pg_service.conf, which may name a dbname).
DATABASE_OVERRIDES = frozenset({"dbname", "database", "service"})


def guard_test_database(name: str, development: str) -> None:
    if not name.startswith(TEST_PREFIX) or name == development:
        raise RuntimeError(f"refusing to use {name!r} as a test database")


def check_url(url: URL) -> None:
    """Refuse URLs whose query parameters could override the database name."""
    overrides = sorted(DATABASE_OVERRIDES & {key.lower() for key in url.query})
    if overrides:
        raise RuntimeError(
            f"refusing LEDGERLENS_DATABASE_URL: its query sets {', '.join(overrides)}; "
            "the database may only come from the URL path"
        )


def describe_server(url: URL) -> str:
    """Host and port only: user, password and query parameters may hold credentials."""
    return f"{url.host or 'localhost'}:{url.port or 5432}"


def verify_connections(engine: Engine, expected: str) -> None:
    """Check every new physical connection of ``engine`` with ``current_database()``, and
    connect once now so a wrong target fails before any test operation."""

    @event.listens_for(engine, "connect")
    def _check(dbapi_connection: Any, _record: Any) -> None:
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SELECT current_database()")
            row = cursor.fetchone()
        dbapi_connection.rollback()  # leave no transaction open for SQLAlchemy's own setup
        actual = row[0] if row else None
        if actual != expected:
            raise RuntimeError(
                f"connected to {actual!r}, expected {expected!r}; refusing to continue"
            )

    with engine.connect():
        pass


def new_database_name() -> str:
    return TEST_PREFIX + uuid.uuid4().hex[:12]


def admin_engine() -> tuple[Engine, str]:
    """An AUTOCOMMIT engine on the ``postgres`` maintenance database, and the development
    database's name. Fails the test explicitly (never skips) if the server is unreachable."""
    url = make_url(database_url())
    check_url(url)
    engine = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    try:
        verify_connections(engine, "postgres")
    except OperationalError as error:
        engine.dispose()
        pytest.fail(
            f"PostgreSQL is unavailable at {describe_server(url)} ({type(error).__name__}). "
            "Start it with `pnpm run db:up`; the postgres tests are mandatory at M3 handoffs.",
            pytrace=False,
        )
    except BaseException:
        engine.dispose()
        raise
    return engine, url.database or ""


@contextmanager
def throwaway_database() -> Iterator[Engine]:
    """Yield an engine on a new, empty database, verified with ``current_database()``.

    The database is dropped afterwards only if this call created it: if CREATE fails (for
    example on a name collision), the existing database is left untouched.
    """
    admin, development = admin_engine()
    try:
        name = new_database_name()
        guard_test_database(name, development)
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        try:  # from here on, `name` is ours to drop
            engine = create_engine(make_url(database_url()).set(database=name))
            try:
                verify_connections(engine, name)
                yield engine
            finally:
                engine.dispose()
        finally:
            guard_test_database(name, development)
            with admin.connect() as connection:
                connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    finally:
        admin.dispose()


def alembic_config(connection: Connection) -> Config:
    config = Config(str(BACKEND / "alembic.ini"))
    config.attributes["connection"] = connection
    config.attributes["configure_logger"] = False
    return config


def migrate(connection: Connection, revision: str = "head") -> None:
    command.upgrade(alembic_config(connection), revision)
