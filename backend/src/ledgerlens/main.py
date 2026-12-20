"""FastAPI application entry point."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from sqlalchemy.exc import OperationalError

from ledgerlens import __version__
from ledgerlens.api import problems
from ledgerlens.api.limits import BodyLimit
from ledgerlens.api.router import api_router
from ledgerlens.core.config import Settings, get_settings
from ledgerlens.core.logging import configure_logging
from ledgerlens.demo.jobs import interrupt_active_jobs
from ledgerlens.demo.services import Services, default_services

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    """``services`` defaults to the real ones built from ``settings``; tests pass their own.
    Nothing connects to the database until a request (or the startup step) needs it."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, json_output=settings.log_json)
    services = services or default_services(settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            count = interrupt_active_jobs(services.session_factory)
        except OperationalError:
            logger.warning("database unavailable at startup: stale jobs not checked")
        else:
            if count:
                logger.warning("jobs interrupted by a restart", extra={"count": count})
        yield

    app = FastAPI(
        title="LedgerLens API",
        version=__version__,
        # Interactive docs are useful locally but should not be exposed in production.
        docs_url=None if settings.environment == "production" else "/docs",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.services = services
    app.add_middleware(BodyLimit)  # inside CORS, so a 413 still carries the CORS headers
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["*"],
    )
    problems.install(app)
    app.include_router(api_router)

    def openapi() -> dict[str, Any]:
        if app.openapi_schema is None:
            schema = get_openapi(title=app.title, version=app.version, routes=app.routes)
            app.openapi_schema = problems.use_problem_media_type(schema)
        return app.openapi_schema

    app.openapi = openapi  # type: ignore[method-assign]
    logger.info("application configured", extra={"environment": settings.environment})
    return app


app = create_app()
