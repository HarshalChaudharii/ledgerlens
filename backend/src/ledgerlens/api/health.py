from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ledgerlens import __version__

router = APIRouter(tags=["health"])


class HealthResponse(BaseModel):
    status: Literal["ok"]
    version: str


@router.get("/health", operation_id="getHealth")
def health() -> HealthResponse:
    """Liveness probe. Deliberately has no dependencies (no database check)."""
    return HealthResponse(status="ok", version=__version__)
