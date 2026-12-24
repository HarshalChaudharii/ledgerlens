"""Contract chunks in PostgreSQL, and the three M4 retrieval configurations.

- ``index_contracts`` stores contract versions, chunks them by clause, and embeds every chunk
  with one ``Embedder`` (all in the caller's transaction).
- ``Retriever`` answers a query with BM25 (in memory, over the stored chunk texts), dense search
  (a pgvector cosine-distance query over the HNSW index), or hybrid RRF of the two.
- **Scope (M5).** Every search takes an optional ``scope``: the (contract id, version) pairs the
  caller may see. Out-of-scope chunks are removed **before ranking**: BM25 indexes only the
  in-scope chunks, and the dense query filters in SQL. ``scope=None`` is the M4 behaviour.
- **Workspaces (M7.3).** A ``Retriever`` reads one corpus: the evaluation corpus
  (``workspace_id`` NULL, the default) or one demo workspace's contracts, never a mix. A
  workspace's dense search is exact (a sequential scan): the HNSW index filters *after* its
  approximate scan, so with many workspaces in the table it could drop in-scope chunks.

Retrieved text is untrusted data (PRODUCT-SPEC §4): it is returned, never interpreted.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Literal

from sqlalchemy import select, text, tuple_
from sqlalchemy.orm import Session

from ledgerlens.db.models import ContractChunk, ContractVersion
from ledgerlens.retrieval.bm25 import BM25Index
from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.retrieval.embeddings import Embedder
from ledgerlens.retrieval.hybrid import reciprocal_rank_fusion

Config = Literal["bm25", "dense", "hybrid"]
Scope = frozenset[tuple[str, str]] | None  # (contract_id, version) pairs; None: everything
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
    session: Session,
    contracts: Sequence[ContractRecord],
    embedder: Embedder,
    *,
    workspace_id: int | None = None,
    supplier_ids: Sequence[int] | None = None,
) -> int:
    """Store every version and its embedded chunks. Returns the number of chunks. A demo
    workspace's contracts name their owner: ``supplier_ids`` holds one supplier per contract."""
    if (workspace_id is None) != (supplier_ids is None):
        raise ValueError("a workspace's contracts need their suppliers, and only they do")
    owners = list(supplier_ids) if supplier_ids is not None else [None] * len(contracts)
    if len(owners) != len(contracts):
        raise ValueError("one supplier per contract")
    rows = []
    texts = []
    for record, owner in zip(contracts, owners, strict=True):
        version = ContractVersion(
            workspace_id=workspace_id,
            supplier_id=owner,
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

    def __init__(
        self, session: Session, embedder: Embedder, *, workspace_id: int | None = None
    ) -> None:
        self.session = session
        self.embedder = embedder
        self.workspace_id = workspace_id
        self._corpus = (
            ContractVersion.workspace_id.is_(None)
            if workspace_id is None
            else ContractVersion.workspace_id == workspace_id
        )
        rows = session.execute(
            select(
                ContractChunk.id,
                ContractChunk.text,
                ContractChunk.clause,
                ContractVersion.contract_id,
                ContractVersion.version,
            )
            .join(ContractVersion)
            .where(ContractChunk.embedding_model == embedder.name, self._corpus)
            .order_by(ContractChunk.id)
        ).all()
        if not rows:
            raise ValueError(f"no chunks embedded with {embedder.name}")
        self._meta = {r.id: (r.contract_id, r.version, r.clause) for r in rows}
        self._texts = {r.id: r.text for r in rows}
        self._bm25 = BM25Index([r.id for r in rows], [r.text for r in rows])
        self._scoped: dict[frozenset[tuple[str, str]], BM25Index | None] = {}

    def text_of(self, chunk_id: int) -> str:
        return str(self._texts[chunk_id])

    def _index(self, scope: Scope) -> BM25Index | None:
        """The BM25 index over the in-scope chunks only (its statistics too); None if empty."""
        if scope is None:
            return self._bm25
        if scope not in self._scoped:
            ids = [i for i, (c, v, _) in self._meta.items() if (c, v) in scope]
            self._scoped[scope] = BM25Index(ids, [self._texts[i] for i in ids]) if ids else None
        return self._scoped[scope]

    def _hits(self, ranked: Sequence[tuple[int, float]], k: int) -> list[Hit]:
        return [Hit(i, *self._meta[i], score) for i, score in ranked[:k]]

    def bm25(self, query: str, k: int, scope: Scope = None) -> list[Hit]:
        index = self._index(scope)
        return self._hits(index.search(query, k), k) if index is not None else []

    def dense(self, query: str, k: int, scope: Scope = None) -> list[Hit]:
        if scope is not None and not scope:
            return []
        (vector,) = self.embedder.embed_queries([query])
        self.session.execute(text(f"SET LOCAL hnsw.ef_search = {HNSW_EF_SEARCH}"))
        distance = ContractChunk.embedding.cosine_distance(vector)
        statement = (
            select(ContractChunk.id, distance.label("distance"))
            .join(ContractVersion)
            .where(ContractChunk.embedding_model == self.embedder.name, self._corpus)
        )
        if scope is not None:
            statement = statement.where(
                tuple_(ContractVersion.contract_id, ContractVersion.version).in_(sorted(scope))
            )
        # "+ 0" is not an indexed expression: a workspace's ranking is exact (see the module)
        order = distance if self.workspace_id is None else distance + 0
        rows = self.session.execute(statement.order_by(order, ContractChunk.id).limit(k)).all()
        return self._hits([(r.id, 1.0 - float(r.distance)) for r in rows], k)

    def hybrid(self, query: str, k: int, scope: Scope = None) -> list[Hit]:
        lexical = [h.chunk_id for h in self.bm25(query, CANDIDATES, scope)]
        semantic = [h.chunk_id for h in self.dense(query, CANDIDATES, scope)]
        return self._hits(reciprocal_rank_fusion([lexical, semantic], limit=k), k)

    def search(self, config: Config, query: str, k: int, scope: Scope = None) -> list[Hit]:
        method = {"bm25": self.bm25, "dense": self.dense, "hybrid": self.hybrid}[config]
        return method(query, k, scope)
