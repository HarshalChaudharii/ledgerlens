"""Database setup checks that need no running PostgreSQL (default suite)."""

import pytest
from alembic.script import ScriptDirectory
from sqlalchemy import make_url

from ledgerlens.db.base import Base
from ledgerlens.db.engine import make_engine
from tests.db import pg
from tests.db.pg import BACKEND, TEST_PREFIX, check_url, guard_test_database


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
    assert script.get_heads() == ["0010"]
    assert [r.revision for r in script.walk_revisions()] == [
        "0010",
        "0009",
        "0008",
        "0007",
        "0006",
        "0005",
        "0004",
        "0003",
        "0002",
        "0001",
    ]


def test_the_engine_never_shows_the_password() -> None:
    engine = make_engine("postgresql+psycopg://user:s3cret-pw@localhost:5434/db")
    try:
        assert "s3cret-pw" not in repr(engine) and "s3cret-pw" not in str(engine.url)
    finally:
        engine.dispose()


def test_constraint_names_follow_the_convention() -> None:
    assert Base.metadata.naming_convention["pk"] == "pk_%(table_name)s"


@pytest.mark.parametrize(
    "query", ["dbname=ledgerlens", "DBNAME=ledgerlens", "database=ledgerlens", "service=dev"]
)
def test_urls_whose_query_overrides_the_database_are_refused(query: str) -> None:
    with pytest.raises(RuntimeError, match="refusing"):
        check_url(make_url(f"postgresql+psycopg://u@localhost:5434/ledgerlens?{query}"))
    check_url(make_url("postgresql+psycopg://u@localhost:5434/ledgerlens?sslmode=disable"))


def test_a_dbname_override_is_refused_before_any_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    url = "postgresql+psycopg://u:p@127.0.0.1:1/ledgerlens?dbname=ledgerlens&password=qs-secret"
    monkeypatch.setattr(pg, "database_url", lambda: url)
    with pytest.raises(RuntimeError, match="dbname") as info, pg.throwaway_database():
        pass
    assert "qs-secret" not in str(info.value)


@pytest.mark.parametrize(
    ("url", "secret"),
    [
        ("postgresql+psycopg://alice:conv-secret@127.0.0.1:1/ledgerlens", "conv-secret"),
        ("postgresql+psycopg://127.0.0.1:1/ledgerlens?user=alice&password=qs-secret", "qs-secret"),
    ],
)
def test_the_unavailable_server_message_shows_no_credentials(
    monkeypatch: pytest.MonkeyPatch, url: str, secret: str
) -> None:
    monkeypatch.setattr(pg, "database_url", lambda: url)  # nothing listens on port 1
    with pytest.raises(pytest.fail.Exception) as info, pg.throwaway_database():
        pass
    message = str(info.value)
    assert "PostgreSQL is unavailable at 127.0.0.1:1" in message
    assert secret not in message and "alice" not in message and "password" not in message


def test_exact_numeric_refuses_values_postgres_would_round() -> None:
    from decimal import Decimal

    from ledgerlens.db.models import MONEY, RATE

    dialect = make_url("postgresql+psycopg://").get_dialect()()
    assert MONEY.process_bind_param(Decimal("42.50"), dialect) == Decimal("42.50")
    assert MONEY.process_bind_param(Decimal("7"), dialect) == Decimal("7")
    assert MONEY.process_bind_param(None, dialect) is None
    assert RATE.process_bind_param(Decimal("0.1825"), dialect) == Decimal("0.1825")
    for value, rule in [
        (Decimal("0.005"), MONEY),
        (Decimal("42.500"), MONEY),  # trailing zero still exceeds the declared scale
        (Decimal("0.18251"), RATE),
        (Decimal("NaN"), MONEY),
        (Decimal("Infinity"), MONEY),
    ]:
        with pytest.raises(ValueError, match=r"decimal places|finite"):
            rule.process_bind_param(value, dialect)
    with pytest.raises(TypeError, match="Decimal"):
        MONEY.process_bind_param(42.5, dialect)  # type: ignore[arg-type]
