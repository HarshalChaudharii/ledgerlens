"""Alembic migrations against a throwaway PostgreSQL database (`pnpm run check:db`)."""

import pytest
from alembic import command
from sqlalchemy import Engine, text

from tests.db.pg import alembic_config, migrate

pytestmark = pytest.mark.postgres


def _extensions(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        return set(connection.scalars(text("SELECT extname FROM pg_extension")))


def test_upgrade_enables_pgvector_and_downgrade_keeps_it(empty_engine: Engine) -> None:
    assert "vector" not in _extensions(empty_engine)
    with empty_engine.begin() as connection:
        migrate(connection)
    assert "vector" in _extensions(empty_engine)
    with empty_engine.connect() as connection:
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0001"
    with empty_engine.begin() as connection:
        command.downgrade(alembic_config(connection), "base")
    # Alembic does not own pgvector (it may come from the Docker init script): ADR-0008.
    assert "vector" in _extensions(empty_engine)
    with empty_engine.connect() as connection:
        assert connection.scalar(text("SELECT count(*) FROM alembic_version")) == 0


def test_downgrade_keeps_an_extension_provisioned_before_alembic(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION vector"))  # as the Docker init script does
        migrate(connection)
        command.downgrade(alembic_config(connection), "base")
    assert "vector" in _extensions(empty_engine)


def test_upgrade_is_idempotent_when_the_extension_already_exists(empty_engine: Engine) -> None:
    with empty_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION vector"))  # as the Docker init script does
        migrate(connection)
    assert "vector" in _extensions(empty_engine)
