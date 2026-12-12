"""Typed application settings loaded from environment variables and an optional .env file."""

from functools import lru_cache
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LEDGERLENS_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    environment: Literal["development", "test", "production"] = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_json: bool = Field(
        default=True, description="Emit JSON log lines (False for human-readable)."
    )

    # Origins allowed to call the API from a browser (the Next.js dev server by default).
    cors_origins: list[str] = ["http://localhost:3000"]

    # Planned database stack: PostgreSQL + pgvector via SQLAlchemy 2 (not wired up yet).
    # SecretStr keeps the password out of repr() and logs.
    database_url: SecretStr = SecretStr(
        # Local-only default matching infra/compose.yaml; override via LEDGERLENS_DATABASE_URL.
        "postgresql+psycopg://ledgerlens:ledgerlens@localhost:5434/ledgerlens"
    )

    def database_dsn(self) -> PostgresDsn:
        """Validated DSN, for when the database layer is introduced."""
        return PostgresDsn(self.database_url.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    return Settings()
