"""``GET /meta``: versions, the extraction and investigation modes and the live AI state."""

from fastapi import APIRouter

from ledgerlens import __version__
from ledgerlens.api import schemas
from ledgerlens.api.problems import responses
from ledgerlens.api.views import ServicesDep, SessionDep, usd
from ledgerlens.demo.extraction import LIVE_MODEL
from ledgerlens.demo.investigations import LIMITS, PROTOCOL
from ledgerlens.demo.jobs import live_budget
from ledgerlens.demo.storage import MAX_BYTES, MAX_PAGES
from ledgerlens.extraction import rules_v2

router = APIRouter(tags=["meta"])


@router.get("/meta", operation_id="getMeta", responses=responses())
def get_meta(services: ServicesDep, session: SessionDep) -> schemas.MetaOut:
    budget = services.settings.live_budget_usd
    recorded = services.investigations.embedder
    balance = live_budget(session, budget)
    try:
        services.tesseract()
        ocr = True
    except Exception:
        ocr = False
    return schemas.MetaOut(
        version=__version__,
        environment=services.settings.environment,
        live_ai=schemas.LiveStatus(
            armed=services.live_armed,
            model=LIVE_MODEL,
            budget_usd=usd(budget),
            spent_usd=usd(balance.spent),
            remaining_usd=usd(balance.remaining),
            exhausted=balance.remaining == 0,
        ),
        extraction=schemas.ExtractionInfo(
            modes=["rules", "recorded", "live"],
            rules_version=rules_v2.VERSION,
            recorded_run=services.recordings.source,
            ocr_available=ocr,
            max_upload_bytes=MAX_BYTES,
            max_pages=MAX_PAGES,
        ),
        investigation=schemas.InvestigationInfo(
            protocol=PROTOCOL.name,
            prompt_version=PROTOCOL.prompt,
            rules_version=PROTOCOL.rules,
            validator_version=PROTOCOL.validator,
            embedder=services.embedder().name,
            recorded_run=services.investigations.source if recorded is not None else None,
            recorded_embedder=recorded,
            max_tool_calls=LIMITS.max_tool_calls,
            token_budget=LIMITS.token_budget,
            wall_clock_s=LIMITS.wall_clock_s,
        ),
    )
