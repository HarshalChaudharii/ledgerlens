"""Throwaway-database isolation against a real server (`pnpm run check:db`)."""

import pytest
from sqlalchemy import Engine, text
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


def test_verify_connected_refuses_a_different_database(empty_engine: Engine) -> None:
    with pytest.raises(RuntimeError, match="refusing to continue"):
        pg.verify_connected(empty_engine, pg.TEST_PREFIX + "someone_else")


def test_a_preexisting_database_survives_a_create_collision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    admin, _ = pg.admin_engine()
    name = pg.new_database_name()
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
        monkeypatch.setattr(pg, "new_database_name", lambda: name)  # force the collision
        with pytest.raises(ProgrammingError, match="already exists"), pg.throwaway_database():
            pytest.fail("throwaway_database yielded despite the failed CREATE")
        assert _exists(admin, name)  # not dropped: the fixture did not create it
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
