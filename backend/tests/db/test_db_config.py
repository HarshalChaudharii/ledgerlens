"""Database setup checks that need no running PostgreSQL (default suite)."""

import pytest
from alembic.script import ScriptDirectory

from ledgerlens.db.base import Base
from ledgerlens.db.engine import make_engine
from tests.db.pg import BACKEND, TEST_PREFIX, guard_test_database


def test_the_test_database_guard_refuses_anything_but_a_throwaway_name() -> None:
    guard_test_database(TEST_PREFIX + "0123abcd", "ledgerlens")
    for name in ("ledgerlens", "postgres", "ledgerlens_dev", ""):
        with pytest.raises(RuntimeError, match="refusing"):
            guard_test_database(name, "ledgerlens")
    with pytest.raises(RuntimeError, match="refusing"):  # even a prefixed dev database
        guard_test_database(TEST_PREFIX + "x", TEST_PREFIX + "x")


def test_migrations_form_one_linear_history() -> None:
    from alembic.config import Config

    script = ScriptDirectory.from_config(Config(str(BACKEND / "alembic.ini")))
    assert script.get_heads() == ["0001"]
    assert [r.revision for r in script.walk_revisions()] == ["0001"]


def test_the_engine_never_shows_the_password() -> None:
    engine = make_engine("postgresql+psycopg://user:s3cret-pw@localhost:5434/db")
    try:
        assert "s3cret-pw" not in repr(engine) and "s3cret-pw" not in str(engine.url)
    finally:
        engine.dispose()


def test_constraint_names_follow_the_convention() -> None:
    assert Base.metadata.naming_convention["pk"] == "pk_%(table_name)s"
