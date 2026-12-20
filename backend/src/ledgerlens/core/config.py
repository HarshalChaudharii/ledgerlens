"""Typed application settings loaded from environment variables and an optional .env file."""

from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, PostgresDsn, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[3]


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

    # M7 demo application (ADR-0012). Uploaded and sample PDFs, content-addressed, git-ignored.
    storage_dir: Path = BACKEND_DIR / "var" / "documents"
    # Live (paid) AI is off unless the server is started with LEDGERLENS_LIVE_AI=armed; every
    # live request must then also confirm, and fit in the remaining live budget (USD).
    live_ai: Literal["off", "armed"] = "off"
    live_budget_usd: Decimal = Decimal("0.25")

    @field_validator("live_budget_usd", mode="before")
    @classmethod
    def _budget_is_decimal_text(cls, value: object) -> object:
        if isinstance(value, float):
            raise ValueError("must be a decimal string, not a float")
        return value

    @field_validator("live_budget_usd")
    @classmethod
    def _budget_is_bounded(cls, value: Decimal) -> Decimal:
        if not value.is_finite() or value < 0 or value > Decimal("5"):
            raise ValueError("must be a finite amount from 0 to 5 USD")
        return value

    def database_dsn(self) -> PostgresDsn:
        """Validated DSN, for when the database layer is introduced."""
        return PostgresDsn(self.database_url.get_secret_value())


@lru_cache
def get_settings() -> Settings:
    return Settings()
