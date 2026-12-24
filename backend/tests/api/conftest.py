"""Demo API tests on throwaway PostgreSQL databases (`pnpm run check:db`), with temporary file
storage and mocked live providers only: no test ever calls a paid API."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine

from ledgerlens.core.config import Settings
from ledgerlens.db.engine import make_session_factory
from ledgerlens.demo.catalogue import Catalogue
from ledgerlens.demo.extraction import LIVE_MODEL, LIVE_PROMPT_VERSION, Recordings
from ledgerlens.demo.services import Services
from ledgerlens.demo.storage import DocumentStore
from ledgerlens.evaluation.providers import ProviderError, ProviderResponse, Usage, request_hash
from ledgerlens.main import create_app
from ledgerlens.retrieval.embeddings import Embedder, HashEmbedder
from tests.db.pg import migrate, throwaway_database

ESTIMATE = Usage(10_000, 4_000)  # reserved at gpt-6-luna prices: 0.003 USD
USAGE = Usage(1_000, 200)  # charged: 0.0002 USD

_CATALOGUE = Catalogue()  # shared: manifests are read once
_RECORDINGS = Recordings(_CATALOGUE)


@dataclass
class FakeLiveProvider:
    """A mocked live extractor: returns a fixed raw output, or raises ``error``."""

    raw: Any
    error: ProviderError | None = None
    calls: list[str] = field(default_factory=list)
    name: str = "fake-live"
    model: str = LIVE_MODEL
    prompt_version: str = LIVE_PROMPT_VERSION
    deterministic: bool = False

    def estimate(self, document: bytes) -> Usage:
        return ESTIMATE

    def extract(self, document: bytes) -> ProviderResponse:
        self.calls.append(request_hash(self.prompt_version, document))
        if self.error is not None:
            raise self.error
        return ProviderResponse(
            self.raw, USAGE, request_hash(self.prompt_version, document), LIVE_MODEL
        )


def recorded_raw(case: str) -> Any:
    """A realistic raw output: the recorded gpt-6-luna output for ``case``'s PDF."""
    sha = _CATALOGUE.extraction_documents[case]
    return _RECORDINGS._index[sha]["raw"]


@dataclass
class Api:
    client: TestClient
    services: Services
    live: FakeLiveProvider
    engine: Engine

    def json(self, method: str, url: str, expected: int, **kwargs: Any) -> Any:
        response = self.client.request(method, url, **kwargs)
        assert response.status_code == expected, response.text
        return response.json() if response.content else None

    def workspace(self, case: str = "dev-matching-v2/doc-0001") -> int:
        return int(self.json("POST", "/api/workspaces", 201, json={"demo_case_id": case})["id"])

    def sample(self, workspace_id: int) -> dict[str, Any]:
        response = self.client.post(f"/api/workspaces/{workspace_id}/documents/sample")
        assert response.status_code in (200, 201), response.text
        data: dict[str, Any] = response.json()
        return data

    def extract(self, document_id: int, mode: str = "rules", **body: Any) -> dict[str, Any]:
        """Start an extraction and return its finished job (background tasks run before the
        test client returns)."""
        response = self.client.post(
            f"/api/documents/{document_id}/extractions", json={"mode": mode, **body}
        )
        assert response.status_code in (200, 202), response.text
        job: dict[str, Any] = self.json("GET", f"/api/jobs/{response.json()['id']}", 200)
        return job


MakeApi = Callable[..., Api]


@pytest.fixture
def make_api(tmp_path: Path) -> Iterator[MakeApi]:
    """``make_api(live_ai="armed", live_budget_usd="0.01", ...)``: one API per test, each on its
    own migrated throwaway database. Retrieval uses the hash embedder unless ``embedder`` is
    given (the pinned bge model is slow to embed and may not be cached)."""
    stack: list[Any] = []

    def make(embedder: Embedder | None = None, **overrides: Any) -> Api:
        context = throwaway_database()
        engine = context.__enter__()
        stack.append(context)
        with engine.begin() as connection:
            migrate(connection)
        values: dict[str, Any] = {
            "_env_file": None,
            "environment": "test",
            "log_json": False,
            "storage_dir": tmp_path / "documents",
            "live_ai": "off",
            **overrides,
        }
        if "live_budget_usd" in values:
            values["live_budget_usd"] = Decimal(values["live_budget_usd"])
        settings = Settings(**values)
        live = FakeLiveProvider(recorded_raw("doc-0001"))
        chosen = embedder if embedder is not None else HashEmbedder()
        services = Services(
            settings=settings,
            session_factory=make_session_factory(engine),
            store=DocumentStore(settings.storage_dir),
            catalogue=_CATALOGUE,
            recordings=_RECORDINGS,
            live_provider=lambda: live,
            embedder=lambda: chosen,
        )
        client = TestClient(create_app(settings, services))
        client.__enter__()
        stack.append(client)
        return Api(client, services, live, engine)

    yield make
    for item in reversed(stack):
        item.__exit__(None, None, None)


@pytest.fixture
def api(make_api: MakeApi) -> Api:
    return make_api()
