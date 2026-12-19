"""Contract search for investigations: M4 retrieval behind a small protocol.

Tools call ``ContractSearch.search`` with the investigation's **scope**, the (contract id,
version) pairs of the supplier's visible contract versions. Out-of-scope chunks are removed
before ranking (``Retriever`` scope), so another supplier's contract can never be returned.
``ListSearch`` is the deterministic stand-in used by tests that run without PostgreSQL.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Protocol

from ledgerlens.retrieval.store import Config, Retriever


@dataclass(frozen=True)
class ChunkHit:
    contract_id: str
    version: str
    clause: int
    text: str  # untrusted


class ContractSearch(Protocol):
    def search(
        self, config: Config, query: str, k: int, scope: frozenset[tuple[str, str]]
    ) -> list[ChunkHit]: ...


class RetrieverSearch:
    """PostgreSQL + pgvector search over the indexed corpus (M4 ``Retriever``)."""

    def __init__(self, retriever: Retriever) -> None:
        self.retriever = retriever

    def search(
        self, config: Config, query: str, k: int, scope: frozenset[tuple[str, str]]
    ) -> list[ChunkHit]:
        hits = self.retriever.search(config, query, k, scope)
        return [
            ChunkHit(h.contract_id, h.version, h.clause, self.retriever.text_of(h.chunk_id))
            for h in hits
        ]


class ListSearch:
    """Returns the in-scope chunks of a fixed ranking, in order (tests only). ``rankings`` may
    give a per-config order; otherwise ``chunks`` is the ranking for every config."""

    def __init__(
        self,
        chunks: Sequence[ChunkHit],
        rankings: dict[str, Sequence[ChunkHit]] | None = None,
    ) -> None:
        self.chunks = list(chunks)
        self.rankings = rankings or {}
        self.queries: list[tuple[str, str, int]] = []

    def search(
        self, config: Config, query: str, k: int, scope: frozenset[tuple[str, str]]
    ) -> list[ChunkHit]:
        self.queries.append((config, query, k))
        ranking = self.rankings.get(config, self.chunks)
        return [c for c in ranking if (c.contract_id, c.version) in scope][:k]
