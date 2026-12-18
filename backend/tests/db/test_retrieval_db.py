"""M4 retrieval on PostgreSQL (`pnpm run check:db`): pgvector search and a full evaluation run
with the deterministic test embedder (the real model is used only by evaluation runs)."""

from datetime import date
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from ledgerlens.db.models import ContractChunk
from ledgerlens.evaluation import retrieval_eval
from ledgerlens.evaluation.retrieval_eval import LeakageError, evaluate
from ledgerlens.retrieval.embeddings import HashEmbedder
from ledgerlens.retrieval.store import ContractRecord, Retriever, index_contracts
from tests.synthetic.test_contracts import DATASET

pytestmark = pytest.mark.postgres


def test_dense_search_orders_by_exact_cosine_similarity(migrated_engine: Engine) -> None:
    embedder = HashEmbedder()
    records, _ = retrieval_eval.load_runtime(DATASET)
    with Session(migrated_engine) as session, session.begin():
        index_contracts(session, records[:6], embedder)
        retriever = Retriever(session, embedder)
        query = "payment terms days invoice"
        hits = retriever.dense(query, 10)
        (q,) = embedder.embed_queries([query])
        rows = session.execute(select(ContractChunk.id, ContractChunk.text)).all()
        exact = sorted(
            rows,
            key=lambda r: (
                -sum(a * b for a, b in zip(q, embedder.embed_documents([r.text])[0], strict=True)),
                r.id,
            ),
        )
        assert [h.chunk_id for h in hits] == [r.id for r in exact[:10]]
        assert len(retriever.hybrid(query, 10)) == 10


def test_a_full_run_with_the_test_embedder(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        result = evaluate(DATASET, session, HashEmbedder())
        assert session.scalar(select(func.count()).select_from(ContractChunk)) == 219
    assert result["corpus"] == {"versions": 31, "chunks": 219, "queries": 80}
    assert result["leakage"]["scorer_side_opened"] == []
    for config in ("bm25", "dense", "hybrid"):
        summary = result["summary"][config]["all"]
        assert summary["queries"] == 80
        assert 0.0 <= summary["recall@10"] <= 1.0
    assert result["summary"]["bm25"]["all"]["recall@10"] > 0.5  # lexical search works
    assert set(result["latency_ms"]) == {"bm25", "dense", "hybrid"}


def test_reading_labels_during_retrieval_invalidates_the_run(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    original = Retriever.search

    def leaky(self: Retriever, config: Any, query: str, k: int) -> Any:
        (DATASET / "labels" / "qrels.json").read_bytes()
        return original(self, config, query, k)

    monkeypatch.setattr(Retriever, "search", leaky)
    with (
        Session(migrated_engine) as session,
        session.begin(),
        pytest.raises(LeakageError, match="scorer-side"),
    ):
        evaluate(DATASET, session, HashEmbedder())


def test_a_database_with_contracts_is_refused(migrated_engine: Engine) -> None:
    day = date(2026, 1, 1)
    record = ContractRecord("C-99", "Acme", "base", day, day, "H\n1. A\nx")
    with Session(migrated_engine) as session, session.begin():
        index_contracts(session, [record], HashEmbedder())
        with pytest.raises(ValueError, match="already holds contract versions"):
            evaluate(DATASET, session, HashEmbedder())
