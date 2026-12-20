"""What the API's routes and background jobs share: one ``Services`` per application.

Tests build their own (a throwaway database, a temporary storage directory, mocked providers);
``default_services`` builds the real ones from settings. Nothing here opens a connection or a
network client at construction time: the live provider is built only when a live job runs.
"""

from collections.abc import Callable
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, localcontext

from sqlalchemy.orm import Session, sessionmaker

from ledgerlens.core.config import Settings
from ledgerlens.db.engine import make_engine, make_session_factory
from ledgerlens.demo.catalogue import EVALUATIONS_DIR, Catalogue
from ledgerlens.demo.extraction import LIVE_MODEL, Recordings, live_provider
from ledgerlens.demo.storage import DocumentStore
from ledgerlens.evaluation.budget import Price, load_pricing
from ledgerlens.evaluation.providers import ExtractionProvider, Usage
from ledgerlens.extraction.ocr import Tesseract, find_executable

PRICING = EVALUATIONS_DIR / "configs" / "pricing.toml"
USD_SCALE = Decimal("1E-10")  # the job and extraction cost columns' scale


def find_tesseract() -> Tesseract:
    return Tesseract(find_executable())


def live_price() -> Price:
    return load_pricing(PRICING).price(LIVE_MODEL)


def exact_cost(usage: Usage, price: Price) -> Decimal:
    """The token cost, unrounded; rounded *up* only if it needs more than 10 decimals, so the
    live budget is never under-counted."""
    with localcontext(prec=50):
        raw = (
            usage.input_tokens * price.input_usd_per_mtok
            + usage.output_tokens * price.output_usd_per_mtok
        ) / Decimal(1_000_000)
        return raw if raw == raw.quantize(USD_SCALE) else raw.quantize(USD_SCALE, ROUND_CEILING)


@dataclass
class Services:
    settings: Settings
    session_factory: sessionmaker[Session]
    store: DocumentStore
    catalogue: Catalogue
    recordings: Recordings
    tesseract: Callable[[], Tesseract] = find_tesseract
    live_provider: Callable[[], ExtractionProvider] = live_provider
    live_price: Callable[[], Price] = live_price

    @property
    def live_armed(self) -> bool:
        return self.settings.live_ai == "armed"


def default_services(settings: Settings) -> Services:
    catalogue = Catalogue()
    return Services(
        settings=settings,
        session_factory=make_session_factory(make_engine(settings.database_url.get_secret_value())),
        store=DocumentStore(settings.storage_dir),
        catalogue=catalogue,
        recordings=Recordings(catalogue),
    )
