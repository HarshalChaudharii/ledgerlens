"""Throwaway-database isolation against a real server (`pnpm run check:db`)."""

from typing import Any

import psycopg
import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.exc import ProgrammingError

from tests.db import pg

pytestmark = pytest.mark.postgres


def _exists(admin: Engine, name: str) -> bool:
    with admin.connect() as connection:
        query = text("SELECT count(*) FROM pg_database WHERE datname = :name")
        return bool(connection.scalar(query, {"name": name}) == 1)


def test_the_yielded_engine_is_verified_and_the_database_is_dropped_afterwards() -> None:
    admin, _ = pg.admin_engine()
    try:
        with pg.throwaway_database() as engine, engine.connect() as connection:
            name = connection.scalar(text("SELECT current_database()"))
            assert isinstance(name, str) and name.startswith(pg.TEST_PREFIX)
            assert _exists(admin, name)
        assert not _exists(admin, name)
    finally:
        admin.dispose()


def test_every_physical_connection_is_verified() -> None:
    """A pool whose second physical connection reaches another database is refused."""
    with pg.throwaway_database() as engine:
        name = engine.url.database
        assert name is not None
        libpq = engine.url.set(drivername="postgresql")
        targets = iter([libpq, libpq.set(database="postgres")])

        def connect() -> psycopg.Connection[Any]:
            return psycopg.connect(next(targets).render_as_string(hide_password=False))

        switching = create_engine("postgresql+psycopg://", creator=connect)
        try:
            pg.verify_connections(switching, name)  # the first connection: the right database
            # Hold the verified pooled connection, so the next one must be a new physical one.
            with (
                switching.connect(),
                pytest.raises(RuntimeError, match=r"'postgres'.*refusing to continue"),
            ):
                switching.connect()  # a second physical connection: the wrong database
        finally:
            switching.dispose()


def test_a_preexisting_database_survives_a_create_collision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, _ = pg.admin_engine()
    try:
        with pg.throwaway_database() as existing:  # created, and later dropped, by its owner
            name = existing.url.database
            assert name is not None
            with existing.begin() as connection:
                connection.execute(text("CREATE TABLE marker (id integer)"))
            monkeypatch.setattr(pg, "new_database_name", lambda: name)  # force the collision
            with pytest.raises(ProgrammingError, match="already exists"), pg.throwaway_database():
                pytest.fail("throwaway_database yielded despite the failed CREATE")
            assert _exists(admin, name)  # the failed fixture did not drop it
            with existing.connect() as connection:  # and its contents are intact
                assert connection.scalar(text("SELECT to_regclass('marker')")) == "marker"
    finally:
        admin.dispose()
