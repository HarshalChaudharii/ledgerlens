"""M5 on PostgreSQL (`pnpm run check:db`): supplier-scoped retrieval filters before ranking, and
a full mock investigation run with the deterministic test embedder."""

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from ledgerlens.db.models import ContractVersion
from ledgerlens.evaluation import investigation_eval as ev
from ledgerlens.investigation.providers import MockAgentProvider
from ledgerlens.investigation.runner import Limits
from ledgerlens.retrieval.bm25 import BM25Index
from ledgerlens.retrieval.embeddings import HashEmbedder
from ledgerlens.retrieval.store import CONFIGS, ContractRecord, Retriever, index_contracts
from tests.synthetic.test_investigations import DATASET

pytestmark = pytest.mark.postgres

QUERY = "unit price HAT-02 hard hat with chin strap"


def _records() -> list[ContractRecord]:
    _, records = ev.load_runtime(DATASET, ev.verify(DATASET))
    return records


def test_scoped_search_never_returns_another_suppliers_chunk(migrated_engine: Engine) -> None:
    records = _records()
    konkan = frozenset(
        (r.contract_id, r.version) for r in records if r.supplier_name.startswith("Konkan")
    )
    assert konkan and len(konkan) < len(records)
    with Session(migrated_engine) as session, session.begin():
        index_contracts(session, records, HashEmbedder())
        retriever = Retriever(session, HashEmbedder())
        for config in CONFIGS:
            unscoped = retriever.search(config, QUERY, 50)
            assert {(h.contract_id, h.version) for h in unscoped} - konkan  # others compete
            scoped = retriever.search(config, QUERY, 50, konkan)
            assert scoped and {(h.contract_id, h.version) for h in scoped} <= konkan
            assert retriever.search(config, QUERY, 5, frozenset()) == []


def test_bm25_ranks_within_the_scope_not_within_the_corpus(migrated_engine: Engine) -> None:
    records = _records()
    konkan = frozenset(
        (r.contract_id, r.version) for r in records if r.supplier_name.startswith("Konkan")
    )
    with Session(migrated_engine) as session, session.begin():
        index_contracts(session, records, HashEmbedder())
        retriever = Retriever(session, HashEmbedder())
        hits = retriever.bm25(QUERY, 10, konkan)
        everything = retriever.bm25(QUERY, 10_000)
        ids = [h.chunk_id for h in everything if (h.contract_id, h.version) in konkan]
        local = BM25Index(sorted(ids), [retriever.text_of(i) for i in sorted(ids)])
        # statistics (IDF, average length) come from the scope only
        assert [h.chunk_id for h in hits] == [i for i, _ in local.search(QUERY, 10)]


def test_a_full_scope_equals_no_scope(migrated_engine: Engine) -> None:
    records = _records()
    every = frozenset((r.contract_id, r.version) for r in records)
    with Session(migrated_engine) as session, session.begin():
        index_contracts(session, records, HashEmbedder())
        retriever = Retriever(session, HashEmbedder())
        for config in CONFIGS:
            assert retriever.search(config, QUERY, 20, every) == retriever.search(config, QUERY, 20)


def test_a_mock_investigation_run_through_postgresql(migrated_engine: Engine) -> None:
    manifest = ev.verify(DATASET)
    with Session(migrated_engine) as session, session.begin():
        predictions, _, _ = ev.run_phase(
            DATASET,
            manifest,
            index=ev._pg_index(session, HashEmbedder()),
            provider=MockAgentProvider(),
            limits=Limits(),
        )
        assert session.scalar(select(func.count()).select_from(ContractVersion)) == 20
        with pytest.raises(ValueError, match="already holds"):
            ev._pg_index(session, HashEmbedder())(_records())
    result = ev.score(DATASET, manifest, predictions)["summary"]
    for config in ("B", "C"):
        assert result[config]["final_accuracy"] == 1.0
        assert result[config]["behaviour"]["denied_calls"] == 0
