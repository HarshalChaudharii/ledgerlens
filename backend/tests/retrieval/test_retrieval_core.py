"""M4 retrieval core: chunking, BM25, RRF, the test embedder and the model pin."""

import math
from pathlib import Path

import pytest

from ledgerlens.retrieval.bm25 import BM25Index, tokenize
from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.retrieval.embeddings import (
    BGE_SMALL,
    FastEmbedEmbedder,
    HashEmbedder,
    ModelIntegrityError,
    PinnedModel,
    verify_model,
)
from ledgerlens.retrieval.hybrid import reciprocal_rank_fusion

TEXT = """Supply agreement C-77, amendment A2, between Buyer and Acme. Effective from 2026-02-01.

1. Parties and scope
This agreement covers hard hats (item code HAT-02).

2. Price schedule
Hard hat with chin strap (HAT-02): INR 298.00 per piece.
Prices exclude GST.

3. Payment terms
The buyer pays within 45 days.
"""


def test_each_clause_is_one_chunk_with_the_header() -> None:
    chunks = chunk_contract(TEXT)
    assert [c.clause for c in chunks] == [1, 2, 3]
    header = (
        "Supply agreement C-77, amendment A2, between Buyer and Acme. Effective from 2026-02-01."
    )
    assert all(c.text.startswith(header + "\n") for c in chunks)
    assert chunks[1].text.endswith(
        "2. Price schedule\nHard hat with chin strap (HAT-02): INR 298.00 per piece.\n"
        "Prices exclude GST."
    )


def test_chunking_refuses_unnumbered_or_repeated_clauses() -> None:
    with pytest.raises(ValueError, match="without numbered clauses"):
        chunk_contract("Header\nno clauses here")
    with pytest.raises(ValueError, match="appears twice"):
        chunk_contract("Header\n1. A\nx\n1. B\ny")


def test_tokens_keep_codes_and_dates_whole_and_split() -> None:
    assert tokenize("Price of HAT-02 on 2026-02-01?") == [
        "price",
        "hat-02",
        "hat",
        "02",
        "2026-02-01",
        "2026",
        "02",
        "01",
    ]


def test_bm25_scores_follow_the_formula() -> None:
    index = BM25Index([1, 2, 3], ["toner price", "toner toner delivery", "paper"])
    n, df = 3, 2  # "toner" is in two of three documents
    idf = math.log(1 + (n - df + 0.5) / (df + 0.5))
    avgdl = (2 + 3 + 1) / 3
    expected_1 = idf * 1 * 2.2 / (1 + 1.2 * (1 - 0.75 + 0.75 * 2 / avgdl))
    scores = index.scores("toner")
    assert scores[0] == pytest.approx(expected_1)
    assert scores[2] == 0.0
    assert index.search("toner", 5)[0][0] == 2  # two occurrences beat one
    assert [i for i, _ in index.search("toner", 5)] == [2, 1]  # no zero-score hits


def test_bm25_ranks_an_exact_item_code_first() -> None:
    index = BM25Index(
        [1, 2], ["Price schedule HAT-02 INR 298.00", "Price schedule TNR-07 INR 4000"]
    )
    assert index.search("price TNR-07", 1)[0][0] == 2


def test_rrf_matches_a_hand_computed_example() -> None:
    fused = reciprocal_rank_fusion([[10, 20, 30], [30, 10]], k=60)
    expected = {10: 1 / 61 + 1 / 62, 20: 1 / 62, 30: 1 / 63 + 1 / 61}
    assert [i for i, _ in fused] == [10, 30, 20]
    assert {i: s for i, s in fused} == pytest.approx(expected)
    assert reciprocal_rank_fusion([[1], [2]], limit=1) == [(1, 1 / 61)]  # ties: lower id first
    with pytest.raises(ValueError, match="twice"):
        reciprocal_rank_fusion([[1, 1]])


def test_the_test_embedder_is_deterministic_and_normalised() -> None:
    embedder = HashEmbedder()
    a, b = embedder.embed_documents(["Payment within 45 days", "Payment within 45 days"])
    assert a == b and len(a) == 384
    assert math.isclose(sum(x * x for x in a), 1.0)
    (q,) = embedder.embed_queries(["payment days"])
    (other,) = embedder.embed_documents(["Hard hat price"])
    assert sum(x * y for x, y in zip(q, a, strict=True)) > sum(
        x * y for x, y in zip(q, other, strict=True)
    )


def test_a_model_file_that_differs_from_its_pin_is_refused(tmp_path: Path) -> None:
    pin = PinnedModel("m", "org/m", "abc", {"model.onnx": "0" * 64})
    with pytest.raises(ModelIntegrityError, match=r"missing model\.onnx"):
        verify_model(pin, tmp_path)
    (tmp_path / "model.onnx").write_bytes(b"not the pinned model")
    with pytest.raises(ModelIntegrityError, match="does not match its pinned SHA-256"):
        verify_model(pin, tmp_path)


def test_the_real_embedder_never_downloads_unless_asked(tmp_path: Path) -> None:
    with pytest.raises(ModelIntegrityError, match="missing"):
        FastEmbedEmbedder(cache_root=tmp_path)  # empty cache, no download
    assert BGE_SMALL.revision == "aa8f8b060edb00e03bfdd08813a2949946c8ba55"
    assert len(BGE_SMALL.files) == 7
