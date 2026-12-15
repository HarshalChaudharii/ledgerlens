from collections.abc import Iterator

import pytest
from sqlalchemy import Engine

from tests.db.pg import throwaway_database


@pytest.fixture
def empty_engine() -> Iterator[Engine]:
    """An engine on a fresh, empty, verified throwaway database (no migrations applied)."""
    with throwaway_database() as engine:
        yield engine
