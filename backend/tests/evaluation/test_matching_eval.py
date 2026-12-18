"""M3 step 6: the matching detection evaluation (clean input and end to end)."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation import matching_eval
from ledgerlens.evaluation.matching_eval import (
    CLEAN,
    EXTRACTION_FAILED,
    LeakageError,
    Outcome,
    audit,
    detect_all,
    evaluate,
    score_source,
)
from ledgerlens.extraction.schema import Invoice
from ledgerlens.synthetic.scenarios import load_world_file
from tests.synthetic.test_scenarios import SCENARIOS_V2, SOURCE, _ground_truth

RESULTS = SCENARIOS_V2.parents[2] / "results"
RULES_RUN = RESULTS / "2026-12-15-m2-08-rules-dev" / "run"
LUNA_RUN = RESULTS / "2026-12-15-m2-08-luna-vs-rules-dev" / "luna-run"
DOCUMENTS = [f"doc-{i:04d}" for i in range(1, 51)]


def _expected(scenarios: Path = SCENARIOS_V2) -> dict[str, dict[str, Any]]:
    return {
        d: json.loads((scenarios / "expected" / f"{d}.json").read_text(encoding="utf-8"))
        for d in DOCUMENTS
    }


def _gold() -> dict[str, Invoice | None]:
    return {d: _ground_truth(d) for d in DOCUMENTS}


def test_clean_input_is_exactly_right_for_every_rule() -> None:
    result = evaluate(SCENARIOS_V2, SOURCE, {})
    clean = result["sources"][CLEAN]
    assert clean["fully_correct"] == "50/50"
    assert clean["wrong_documents"] == [] and clean["extraction_failures"] == []
    for rule, counts in clean["rules"].items():
        assert counts["fp"] == counts["fn"] == 0, rule
        assert counts["precision"] == counts["recall"] == 1.0, rule


def test_a_failed_extraction_is_counted_never_excluded() -> None:
    subjects = {CLEAN: _gold(), "broken": {**_gold(), "doc-0005": None}}
    outcomes, _ = detect_all(SCENARIOS_V2, subjects)
    assert outcomes["broken"]["doc-0005"] == Outcome(
        "doc-0005", EXTRACTION_FAILED, "manual_review", (), None
    )
    scored = score_source(outcomes["broken"], _expected())
    assert scored["documents"] == 50
    assert scored["coverage"] == "49/50"
    assert scored["extraction_failures"] == ["doc-0005"]
    assert scored["wrong_documents"] == ["doc-0005"]
    # doc-0005 expects price and authorization flags: both become false negatives.
    assert scored["rules"]["price_discrepancy"]["fn"] == 1
    assert scored["rules"]["missing_authorization"]["fn"] == 1
    assert scored["statuses"][EXTRACTION_FAILED] == 1


def test_detection_opens_only_world_files() -> None:
    _, opened = detect_all(SCENARIOS_V2, {CLEAN: _gold()})
    assert len(opened) == 50
    assert audit(opened, SCENARIOS_V2, DOCUMENTS) == []
    scorer_side = [
        str(SCENARIOS_V2 / "expected" / "doc-0001.json"),
        str(SCENARIOS_V2 / "manifest.json"),
        str(SCENARIOS_V2 / "world" / "unexpected.json"),
        str(SCENARIOS_V2 / "specs" / "doc-0001.yaml"),
    ]
    assert audit([*opened, *scorer_side], SCENARIOS_V2, DOCUMENTS) == sorted(scorer_side)


def test_reading_an_expectation_during_detection_invalidates_the_run(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    original = load_world_file

    def leaky(path: Path) -> Any:
        (path.parent.parent / "expected" / path.name).read_bytes()  # a peek at the answer
        return original(path)

    monkeypatch.setattr(matching_eval, "load_world_file", leaky)
    with pytest.raises(LeakageError, match="scorer-side"):
        evaluate(SCENARIOS_V2, SOURCE, {})


@pytest.mark.parametrize(
    "answer",
    [
        SOURCE / "ground_truth" / "doc-0001.json",
        SCENARIOS_V2.parent / "dev-matching-v1" / "expected" / "doc-0001.json",
        RULES_RUN / "scores.jsonl",
    ],
)
def test_detection_rejects_answers_outside_active_scenarios(
    monkeypatch: pytest.MonkeyPatch, answer: Path
) -> None:
    def leaky(path: Path) -> Any:
        if path.stem == "doc-0001":
            answer.read_bytes()
        return load_world_file(path)

    monkeypatch.setattr(matching_eval, "load_world_file", leaky)
    with pytest.raises(LeakageError):
        evaluate(SCENARIOS_V2, SOURCE, {"rules-v2": RULES_RUN})


def test_decimal_scale_alone_is_not_an_extraction_difference() -> None:
    invoice = _ground_truth("doc-0009")
    values = invoice.model_dump(mode="json")
    line = next(row for row in values["lines"] if row["tax_rate"] == "0")
    line["tax_rate"] = "0.00"
    other = Invoice.model_validate(values)
    assert invoice == other
    assert matching_eval._differing_fields(invoice, other) == []


def test_flipped_expectations_do_not_change_detection(tmp_path: Path) -> None:
    """Label perturbation: the outcomes never depend on the scorer-only files."""
    flipped = tmp_path / SCENARIOS_V2.name
    shutil.copytree(SCENARIOS_V2, flipped)
    for path in (flipped / "expected").glob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        for rule in data["rules"].values():
            rule["flag"] = not rule["flag"]
        data["status"], data["route"] = "unmatched_po", "clear"
        path.write_text(json.dumps(data), encoding="utf-8")
    subjects = {CLEAN: _gold()}
    assert detect_all(flipped, subjects)[0] == detect_all(SCENARIOS_V2, subjects)[0]


def test_saved_runs_end_to_end() -> None:
    """The committed M3 result, reproduced from the frozen M2 predictions (no model calls)."""
    result = evaluate(SCENARIOS_V2, SOURCE, {"rules-v2": RULES_RUN, "luna": LUNA_RUN})
    rules, luna = result["sources"]["rules-v2"], result["sources"]["luna"]
    assert (rules["extraction_identical"], luna["extraction_identical"]) == ("21/50", "46/50")
    assert rules["extraction_failures"] == ["doc-0016", "doc-0028", "doc-0048"]
    assert rules["wrong_documents"] == ["doc-0002", "doc-0016", "doc-0028", "doc-0045", "doc-0048"]
    assert {e["cause"] for e in rules["errors"]} == {"extraction"}
    assert luna["wrong_documents"] == [] and luna["extraction_failures"] == []
    assert result["leakage"]["scorer_side_opened"] == []


def test_an_unverified_scenario_set_is_refused(tmp_path: Path) -> None:
    edited = tmp_path / SCENARIOS_V2.name
    shutil.copytree(SCENARIOS_V2, edited)
    (edited / "world" / "doc-0001.json").write_bytes(b"{}\n")
    with pytest.raises(ValueError, match="does not rebuild"):
        evaluate(edited, SOURCE, {})
