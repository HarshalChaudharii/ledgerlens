from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, create_engine

from tests.db.pg import throwaway_database


@pytest.fixture
def empty_engine() -> Iterator[Engine]:
    """An engine on a fresh, empty throwaway database (no migrations applied)."""
    with throwaway_database() as url:
        engine = create_engine(url)
        try:
            yield engine
        finally:
            engine.dispose()
