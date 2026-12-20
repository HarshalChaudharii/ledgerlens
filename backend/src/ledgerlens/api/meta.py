"""``GET /meta``: versions, the extraction modes and the live AI state, for the top bar."""

from fastapi import APIRouter

from ledgerlens import __version__
from ledgerlens.api import schemas
from ledgerlens.api.problems import responses
from ledgerlens.api.views import ServicesDep, SessionDep, usd
from ledgerlens.demo.extraction import LIVE_MODEL
from ledgerlens.demo.jobs import live_budget
from ledgerlens.demo.storage import MAX_BYTES, MAX_PAGES
from ledgerlens.extraction import rules_v2

router = APIRouter(tags=["meta"])


@router.get("/meta", operation_id="getMeta", responses=responses())
def get_meta(services: ServicesDep, session: SessionDep) -> schemas.MetaOut:
    budget = services.settings.live_budget_usd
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
    )
