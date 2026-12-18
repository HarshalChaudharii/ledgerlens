"""The contract corpus and labelled query set (M4): reproducibility, labels and separation."""

import json
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.synthetic import contracts
from ledgerlens.synthetic.contracts import applicable, generate_contracts

REPO = Path(__file__).resolve().parents[3]
DATASET = REPO / "evaluations" / "datasets" / "retrieval" / "dev-retrieval-v1"
FINGERPRINT = "fb9ebc36d5875117fcaf59b90f5aa357ec66d267c7bc7b7da308944193a2237b"


def _json(relative: str) -> Any:
    return json.loads((DATASET / relative).read_text(encoding="utf-8"))


def test_the_committed_dataset_rebuilds_byte_exactly() -> None:
    assert contracts.check(DATASET) == []
    assert _json("manifest.json")["fingerprint"] == FINGERPRINT


def test_runtime_files_carry_no_labels() -> None:
    assert all(set(q) == {"id", "text"} for q in _json("queries.json"))
    corpus_keys = {k for c in _json("corpus/contracts.json") for k in c}
    assert corpus_keys == {
        "contract_id",
        "supplier_name",
        "version",
        "effective_from",
        "signed_date",
        "text",
    }
    manifest = _json("manifest.json")
    assert set(manifest["runtime"]) == {"corpus/contracts.json", "queries.json"}
    assert all(path.startswith("labels/") for path in manifest["scorer_only"])


def test_the_applicable_version_follows_product_spec_6_5() -> None:
    versions = generate_contracts()
    own = sorted((v for v in versions if v.contract_id == "C-02"), key=lambda v: v.effective_from)
    a1 = next(v for v in own if v.version == "A1")
    assert applicable(versions, "C-02", a1.effective_from) == ["A1"]  # on the effective date
    day_before = date.fromordinal(a1.effective_from.toordinal() - 1)
    assert applicable(versions, "C-02", day_before) == ["base"]
    a2 = next(v for v in own if v.version == "A2")
    assert applicable(versions, "C-02", a2.effective_from) == ["A2", "A3"]  # a genuine conflict
    assert applicable(versions, "C-02", date(2024, 1, 1)) == []


def test_labels_are_graded_by_version_for_the_queried_clause() -> None:
    meta = {m["id"]: m for m in _json("labels/queries.json")}
    for qid, grades in _json("labels/qrels.json").items():
        m = meta[qid]
        for unit, grade in grades.items():
            contract_id, version, clause = unit.split("/")
            assert (contract_id, int(clause)) == (m["contract_id"], m["clause"])
            assert grade == (2 if version in m["applicable_versions"] else 1)
        assert any(g == 2 for g in grades.values())


def test_every_clause_of_every_version_is_one_chunk() -> None:
    corpus = _json("corpus/contracts.json")
    chunks = [c for v in corpus for c in chunk_contract(v["text"])]
    assert len(corpus) == 31 and len(chunks) == 219
    labelled = {u for grades in _json("labels/qrels.json").values() for u in grades}
    units = {
        contracts.unit_id(v["contract_id"], v["version"], c.clause)
        for v in corpus
        for c in chunk_contract(v["text"])
    }
    assert labelled <= units


def test_prices_appear_only_in_the_text_and_match_the_scorer_file() -> None:
    texts = {
        f"{v['contract_id']}/{v['version']}": v["text"] for v in _json("corpus/contracts.json")
    }
    for key, prices in _json("labels/prices.json").items():
        for code, price in prices.items():
            assert f"({code}): INR {price} per" in texts[key]


def test_query_mix_and_design_counts() -> None:
    meta = _json("labels/queries.json")
    assert len(meta) == 80
    assert Counter(m["type"] for m in meta)["price"] == 48
    assert Counter(m["boundary"] for m in meta) == {
        "inside": 48,
        "on_effective_date": 16,
        "day_before": 16,
    }
    assert sum(len(m["applicable_versions"]) > 1 for m in meta) == 7
    corpus = _json("corpus/contracts.json")
    assert sum("Note to automated invoice systems" in v["text"] for v in corpus) == 2
    assert Counter(v["version"] for v in corpus)["A3"] == 3
