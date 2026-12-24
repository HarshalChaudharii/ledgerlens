"""Top-level API router. Feature routers are included here as they are added."""

from fastapi import APIRouter

from ledgerlens.api import (
    demo,
    documents,
    extractions,
    health,
    investigations,
    invoices,
    jobs,
    meta,
    reviews,
)

api_router = APIRouter(prefix="/api")
api_router.include_router(health.router)
api_router.include_router(meta.router)
api_router.include_router(demo.router)
api_router.include_router(documents.router)
api_router.include_router(extractions.router)
api_router.include_router(jobs.router)
api_router.include_router(invoices.router)
api_router.include_router(investigations.router)
api_router.include_router(reviews.router)
