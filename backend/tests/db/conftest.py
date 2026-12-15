from collections.abc import Iterator

import pytest
from sqlalchemy import Engine

from tests.db.pg import migrate, throwaway_database


@pytest.fixture
def empty_engine() -> Iterator[Engine]:
    """An engine on a fresh, empty, verified throwaway database (no migrations applied)."""
    with throwaway_database() as engine:
        yield engine


@pytest.fixture
def migrated_engine(empty_engine: Engine) -> Engine:
    """``empty_engine`` upgraded to the latest migration."""
    with empty_engine.begin() as connection:
        migrate(connection)
    return empty_engine
