"""Engine and session factory. The URL comes from settings and is never logged."""

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from ledgerlens.core.config import get_settings


def database_url() -> str:
    return get_settings().database_url.get_secret_value()


def make_engine(url: str | None = None) -> Engine:
    """``url`` defaults to ``LEDGERLENS_DATABASE_URL``. SQLAlchemy masks the password in
    the engine's repr; never log ``url`` itself."""
    return create_engine(url or database_url(), pool_pre_ping=True)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(engine, expire_on_commit=False)
