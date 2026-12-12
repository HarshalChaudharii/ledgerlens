"""Top-level API router. Feature routers are included here as they are added."""

from fastapi import APIRouter

from ledgerlens.api import health

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
