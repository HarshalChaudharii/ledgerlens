"""Alembic environment: online migrations only. The URL never appears in logs."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import Connection

from ledgerlens.db import models  # noqa: F401  (registers the tables on Base.metadata)
from ledgerlens.db.base import Base
from ledgerlens.db.engine import make_engine

config = context.config
if config.config_file_name is not None and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

target_metadata = Base.metadata


def _run(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connection = config.attributes.get("connection")
    if connection is not None:  # a caller (the tests) supplies its own connection
        _run(connection)
        return
    engine = make_engine()
    try:
        with engine.connect() as connection:
            _run(connection)
    finally:
        engine.dispose()


if context.is_offline_mode():
    raise SystemExit("offline (SQL script) migrations are not supported")
run_migrations_online()
