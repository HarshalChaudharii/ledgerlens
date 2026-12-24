"""What the API's routes and background jobs share: one ``Services`` per application.

Tests build their own (a throwaway database, a temporary storage directory, mocked providers);
``default_services`` builds the real ones from settings. Nothing here opens a connection or a
network client at construction time: the live provider is built only when a live job runs.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from decimal import ROUND_CEILING, Decimal, localcontext
from functools import cache, cached_property
from threading import Lock

from sqlalchemy.orm import Session, sessionmaker

from ledgerlens.core.config import Settings
from ledgerlens.db.engine import make_engine, make_session_factory
from ledgerlens.demo.catalogue import EVALUATIONS_DIR, Catalogue
from ledgerlens.demo.extraction import LIVE_MODEL, Recordings, live_provider
from ledgerlens.demo.recorded import InvestigationRecordings
from ledgerlens.demo.storage import DocumentStore
from ledgerlens.evaluation.budget import Price, load_pricing
from ledgerlens.evaluation.providers import ExtractionProvider, Usage
from ledgerlens.extraction.ocr import Tesseract, find_executable
from ledgerlens.investigation.providers import AgentProvider
from ledgerlens.retrieval.embeddings import Embedder, FastEmbedEmbedder, HashEmbedder

logger = logging.getLogger(__name__)

PRICING = EVALUATIONS_DIR / "configs" / "pricing.toml"
USD_SCALE = Decimal("1E-10")  # the job and extraction cost columns' scale


def find_tesseract() -> Tesseract:
    return Tesseract(find_executable())


class MemoEmbedder:
    """Embeds each document text once per process. Every investigation case has the same
    contract corpus, so only the first workspace pays (about 25 s on a laptop CPU with bge);
    the same model gives the same vector for the same text, so reuse changes nothing."""

    def __init__(self, inner: Embedder) -> None:
        self.inner = inner
        self.name = inner.name
        self.dimensions = inner.dimensions
        self._documents: dict[str, list[float]] = {}
        self._lock = Lock()

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        with self._lock:
            missing = list(dict.fromkeys(t for t in texts if t not in self._documents))
            if missing:
                self._documents.update(
                    zip(missing, self.inner.embed_documents(missing), strict=True)
                )
            return [list(self._documents[t]) for t in texts]

    def embed_queries(self, texts: Sequence[str]) -> list[list[float]]:
        return self.inner.embed_queries(texts)


@cache
def default_embedder() -> Embedder:
    """The pinned bge model the evaluation used, from the local cache (never downloaded here).
    Without it, the hash embedder: investigations still run, but a recording made with bge
    cannot be replayed (its retrieved chunks would differ), and the API says so."""
    try:
        return MemoEmbedder(FastEmbedEmbedder())
    except Exception as error:  # a missing or unverifiable model cache
        logger.warning("bge is unavailable, using the hash embedder: %s", type(error).__name__)
        return HashEmbedder()


def live_agent_provider() -> AgentProvider:
    """The live investigation model, with the evaluation's settings. Needs OPENAI_API_KEY
    (backend/.env), read by ``make_client`` and never logged or returned."""
    from ledgerlens.evaluation.openai_provider import make_client
    from ledgerlens.investigation.providers import OpenAIAgentProvider

    return OpenAIAgentProvider(make_client(), LIVE_MODEL)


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
    live_agent_provider: Callable[[], AgentProvider] = live_agent_provider
    live_price: Callable[[], Price] = live_price
    embedder: Callable[[], Embedder] = default_embedder

    @cached_property
    def investigations(self) -> InvestigationRecordings:
        """The frozen dev-v4 investigation run, verified once (M7.3)."""
        return InvestigationRecordings(self.catalogue)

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
