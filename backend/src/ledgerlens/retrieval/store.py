"""Contract chunks in PostgreSQL, and the three M4 retrieval configurations.

- ``index_contracts`` stores contract versions, chunks them by clause, and embeds every chunk
  with one ``Embedder`` (all in the caller's transaction).
- ``Retriever`` answers a query with BM25 (in memory, over the stored chunk texts), dense search
  (a pgvector cosine-distance query over the HNSW index), or hybrid RRF of the two.

Retrieved text is untrusted data (PRODUCT-SPEC §4): it is returned, never interpreted.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from ledgerlens.db.models import ContractChunk, ContractVersion
from ledgerlens.retrieval.bm25 import BM25Index
from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.retrieval.embeddings import Embedder
from ledgerlens.retrieval.hybrid import reciprocal_rank_fusion

Config = Literal["bm25", "dense", "hybrid"]
CONFIGS: tuple[Config, ...] = ("bm25", "dense", "hybrid")
CANDIDATES = 50  # depth of each ranking fed to RRF
HNSW_EF_SEARCH = 100  # >= CANDIDATES, so the HNSW scan can return them all


@dataclass(frozen=True)
class ContractRecord:
    contract_id: str
    supplier_name: str
    version: str
    effective_from: date
    signed_date: date
    text: str


@dataclass(frozen=True)
class Hit:
    chunk_id: int
    contract_id: str
    version: str
    clause: int
    score: float


def index_contracts(
    session: Session, contracts: Sequence[ContractRecord], embedder: Embedder
) -> int:
    """Store every version and its embedded chunks. Returns the number of chunks."""
    rows = []
    texts = []
    for record in contracts:
        version = ContractVersion(
            contract_id=record.contract_id,
            supplier_name=record.supplier_name,
            version=record.version,
            effective_from=record.effective_from,
            signed_date=record.signed_date,
            text=record.text,
        )
        for chunk in chunk_contract(record.text):
            row = ContractChunk(clause=chunk.clause, text=chunk.text, embedding_model=embedder.name)
            version.chunks.append(row)
            rows.append(row)
            texts.append(chunk.text)
        session.add(version)
    for row, vector in zip(rows, embedder.embed_documents(texts), strict=True):
        if len(vector) != embedder.dimensions:
            raise ValueError("an embedding has the wrong dimensions")
        row.embedding = vector
    session.flush()
    return len(rows)


class Retriever:
    """Search over the chunks stored in ``session``, for one embedder."""

    def __init__(self, session: Session, embedder: Embedder) -> None:
        self.session = session
        self.embedder = embedder
        rows = session.execute(
            select(
                ContractChunk.id,
                ContractChunk.text,
                ContractChunk.clause,
                ContractVersion.contract_id,
                ContractVersion.version,
            )
            .join(ContractVersion)
            .where(ContractChunk.embedding_model == embedder.name)
            .order_by(ContractChunk.id)
        ).all()
        if not rows:
            raise ValueError(f"no chunks embedded with {embedder.name}")
        self._meta = {r.id: (r.contract_id, r.version, r.clause) for r in rows}
        self._bm25 = BM25Index([r.id for r in rows], [r.text for r in rows])

    def _hits(self, ranked: Sequence[tuple[int, float]], k: int) -> list[Hit]:
        return [Hit(i, *self._meta[i], score) for i, score in ranked[:k]]

    def bm25(self, query: str, k: int) -> list[Hit]:
        return self._hits(self._bm25.search(query, k), k)

    def dense(self, query: str, k: int) -> list[Hit]:
        (vector,) = self.embedder.embed_queries([query])
        self.session.execute(text(f"SET LOCAL hnsw.ef_search = {HNSW_EF_SEARCH}"))
        distance = ContractChunk.embedding.cosine_distance(vector)
        rows = self.session.execute(
            select(ContractChunk.id, distance.label("distance"))
            .where(ContractChunk.embedding_model == self.embedder.name)
            .order_by(distance, ContractChunk.id)
            .limit(k)
        ).all()
        return self._hits([(r.id, 1.0 - float(r.distance)) for r in rows], k)

    def hybrid(self, query: str, k: int) -> list[Hit]:
        lexical = [h.chunk_id for h in self.bm25(query, CANDIDATES)]
        semantic = [h.chunk_id for h in self.dense(query, CANDIDATES)]
        return self._hits(reciprocal_rank_fusion([lexical, semantic], limit=k), k)

    def search(self, config: Config, query: str, k: int) -> list[Hit]:
        return {"bm25": self.bm25, "dense": self.dense, "hybrid": self.hybrid}[config](query, k)
