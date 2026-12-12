"""FastAPI application entry point."""

import logging

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from ledgerlens import __version__
from ledgerlens.api.router import api_router
from ledgerlens.core.config import Settings, get_settings
from ledgerlens.core.logging import configure_logging

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)

    app = FastAPI(
        title="LedgerLens API",
        version=__version__,
        # Interactive docs are useful locally but should not be exposed in production.
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    app.include_router(api_router)
    logger.info("application configured", extra={"environment": settings.environment})
    return app


app = create_app()
