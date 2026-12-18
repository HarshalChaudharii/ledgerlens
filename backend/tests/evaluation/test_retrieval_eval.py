"""M4 retrieval evaluation: the metric definitions, on hand-ranked lists."""

import math

import pytest

from ledgerlens.evaluation.retrieval_eval import score_query

META = {"contract_id": "C-01", "applicable_versions": ["A2"]}
GRADES = {"C-01/base/2": 1, "C-01/A1/2": 1, "C-01/A2/2": 2}


def test_metrics_for_a_hand_ranked_list() -> None:
    ranked = ["C-01/A1/2", "C-02/A2/2", "C-01/A2/2"]
    result = score_query(ranked, GRADES, META)
    assert result["recall@1"] == 0.0 and result["recall@5"] == 1.0
    assert result["mrr@10"] == pytest.approx(1 / 3)
    dcg = 1 / math.log2(2) + 0 + 3 / math.log2(4)
    ideal = 3 / math.log2(2) + 1 / math.log2(3) + 1 / math.log2(4)
    assert result["ndcg@10"] == pytest.approx(dcg / ideal)
    assert result["contract@1"] == 1.0
    assert result["applicable_version@1"] == 0.0  # right contract, superseded version


def test_applicable_version_at_1_ignores_the_clause() -> None:
    result = score_query(["C-01/A2/4", "C-01/A2/2"], GRADES, META)
    assert result["applicable_version@1"] == 1.0
    assert result["recall@1"] == 0.0


def test_a_conflict_needs_both_versions_for_full_recall() -> None:
    grades = {"C-02/A2/2": 2, "C-02/A3/2": 2}
    meta = {"contract_id": "C-02", "applicable_versions": ["A2", "A3"]}
    assert score_query(["C-02/A3/2", "x/y/1"], grades, meta)["recall@1"] == 0.5
    assert score_query(["C-02/A3/2", "C-02/A2/2"], grades, meta)["recall@5"] == 1.0


def test_missing_results_score_zero() -> None:
    result = score_query([], GRADES, META)
    assert result["mrr@10"] == 0.0 and result["applicable_version@1"] == 0.0
