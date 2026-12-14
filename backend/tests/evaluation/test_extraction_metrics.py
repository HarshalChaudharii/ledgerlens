"""Extraction metrics on hand-authored cases (EVALUATION section 5).

Every expected count was worked out by hand from the EVALUATION tables, not produced by the code
under test. The gold documents are written here directly, not drawn from the generator.
"""

import json
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation.extraction_metrics import (
    Counts,
    aggregate,
    align_lines,
    score_document,
)
from ledgerlens.extraction.schema import Invoice


def line(code: str, desc: str, qty: int, price: str, net: str, **extra: str) -> dict[str, Any]:
    return {
        "item_code": code,
        "description": desc,
        "qty": qty,
        "unit_price": price,
        "tax_rate": extra.pop("rate", "0.18"),
        "line_net": net,
        **extra,
    }


BOLT = line("A1", "Hex bolt M8", 10, "50.00", "500.00", line_tax="90.00")
WASHER = line("B2", "Steel washer", 20, "50.00", "1000.00", line_tax="180.00")

GOLD_HEADER: dict[str, Any] = {
    "invoice_number": "INV-100",
    "invoice_date": "2026-03-12",
    "supplier_name": "Acme Tools",
    "supplier_tax_id": "SYN-1",
    "po_ref": "PO-1",
    "subtotal": "1500.00",
    "tax_total": "270.00",
    "total": "1770.00",
}


def inv(lines: list[dict[str, Any]] | None = None, **changes: Any) -> Invoice:
    data = {**GOLD_HEADER, "lines": [BOLT, WASHER] if lines is None else lines, **changes}
    return Invoice.model_validate({k: v for k, v in data.items() if v is not None})


GOLD = inv()


# --- header tuples --------------------------------------------------------------------------


def test_perfect_prediction() -> None:
    score = score_document("d", GOLD, inv())

    assert score.header == Counts(tp=8)
    assert score.lines == Counts(tp=2)
    assert score.exact_match and score.total_match
    assert score.validation_outcome == "valid"


def test_spec_example_one_wrong_total() -> None:
    # EVALUATION: 7 correct header fields + 1 wrong total -> P = R = 7/8, F1 = 0.875.
    score = score_document("d", GOLD, inv(total="1770.01"))

    assert score.header == Counts(tp=7, fp=1, fn=1)
    assert score.header.precision == score.header.recall == score.header.f1 == 0.875
    assert score.header_by_field["total"] == Counts(fp=1, fn=1)
    assert not score.total_match and not score.exact_match
    assert score.lines == Counts(tp=2)  # header errors do not touch line scores


def test_normalisation_case_whitespace_and_amount_scale() -> None:
    predicted = inv(supplier_name="ACME   tools", invoice_number="inv-100", subtotal="1500.0")

    assert score_document("d", GOLD, predicted).header == Counts(tp=8)


def test_missing_optional_field_is_an_omission() -> None:
    score = score_document("d", GOLD, inv(supplier_tax_id=None))

    assert score.header == Counts(tp=7, fn=1)
    assert score.header.precision == 1.0
    assert score.header.recall == 7 / 8


def test_hallucinated_optional_field_is_spurious() -> None:
    gold = inv(supplier_tax_id=None)  # the document prints no tax id

    score = score_document("d", gold, inv())

    assert score.header == Counts(tp=7, fp=1)
    assert score.header_by_field["supplier_tax_id"] == Counts(fp=1)


def test_schema_failure_counts_every_gold_field_and_line_as_missed() -> None:
    score = score_document("d", GOLD, None)

    assert score.header == Counts(fn=8)
    assert score.lines == Counts(fn=2)
    assert score.header.f1 == 0.0
    assert score.schema_failure and not score.total_match and not score.exact_match
    assert score.validation_outcome == "invalid"


def test_schema_failure_without_optional_gold_field() -> None:
    assert score_document("d", inv(supplier_tax_id=None), None).header == Counts(fn=7)


def test_gold_is_what_is_printed_not_the_recomputed_amount() -> None:
    # The supplier rounded tax on the whole invoice: printed 3.69 / 24.19, while the spec's
    # per-line recomputation gives 3.70 / 24.20. An extractor that "corrects" it is wrong.
    a = line("A", "Cable tie pack", 41, "0.25", "10.25")
    b = line("B", "Cable tie pack, black", 41, "0.25", "10.25")
    gold = inv([a, b], subtotal="20.50", tax_total="3.69", total="24.19")
    corrected = inv([a, b], subtotal="20.50", tax_total="3.70", total="24.20")

    score = score_document("d", gold, corrected)

    assert score.header == Counts(tp=6, fp=2, fn=2)
    assert not score.total_match
    assert score.validation_outcome == "valid"  # arithmetic validity is a separate question


# --- lines ----------------------------------------------------------------------------------


def test_aligned_line_with_wrong_price_is_one_fp_and_one_fn() -> None:
    # EVALUATION: same code and qty, price 550 instead of 500.
    wrong = line("A1", "Hex bolt M8", 10, "55.00", "550.00", line_tax="99.00")

    score = score_document("d", GOLD, inv([wrong, WASHER]))

    assert score.lines == Counts(tp=1, fp=1, fn=1)
    assert score.line_fields["unit_price"].correct == 1
    assert score.line_fields["unit_price"].total == 2
    assert score.line_fields["qty"].accuracy == 1.0


def test_missing_line() -> None:
    assert score_document("d", GOLD, inv([BOLT])).lines == Counts(tp=1, fn=1)


def test_hallucinated_line() -> None:
    oil = line("C3", "Cutting oil 5 L", 1, "400.00", "400.00")

    score = score_document("d", GOLD, inv([BOLT, WASHER, oil]))

    assert score.lines == Counts(tp=2, fp=1)
    assert not score.exact_match


def test_duplicated_predicted_line_counts_once() -> None:
    score = score_document("d", GOLD, inv([BOLT, BOLT, WASHER]))

    assert score.lines == Counts(tp=2, fp=1)
    assert [(p.gold, p.predicted) for p in score.alignment] == [(0, 0), (1, 2)]


A_SMALL = line("A", "Bolt", 10, "5.00", "50.00")
A_LARGE = line("A", "Bolt", 20, "7.00", "140.00")


def test_repeated_item_code_aligns_by_values_not_order() -> None:
    score = score_document("d", inv([A_SMALL, A_LARGE]), inv([A_LARGE, A_SMALL]))

    assert score.lines == Counts(tp=2)
    assert [(p.gold, p.predicted) for p in score.alignment] == [(0, 1), (1, 0)]


def test_repeated_item_code_with_one_wrong_line() -> None:
    # Pairing by order would give two wrong lines (0 TP, 2 FP, 2 FN). Value-based assignment
    # pairs gold 0 with predicted 1 (3 equal values) and gold 1 with predicted 0 (qty only).
    wrong_large = line("A", "Bolt", 20, "7.50", "150.00")

    score = score_document("d", inv([A_SMALL, A_LARGE]), inv([wrong_large, A_SMALL]))

    assert score.lines == Counts(tp=1, fp=1, fn=1)
    assert [(p.gold, p.predicted) for p in score.alignment] == [(0, 1), (1, 0)]


def test_repeated_item_code_identical_lines_tie_break_by_order() -> None:
    pairs = align_lines(inv([A_SMALL, A_SMALL]).lines, inv([A_SMALL, A_SMALL]).lines)

    assert [(p.gold, p.predicted) for p in pairs] == [(0, 0), (1, 1)]


def test_wrong_item_code_falls_back_to_description() -> None:
    misread = line("AI", "Hex bolt M8", 10, "50.00", "500.00", line_tax="90.00")

    score = score_document("d", GOLD, inv([misread, WASHER]))

    assert [(p.gold, p.predicted, p.method) for p in score.alignment] == [
        (0, 0, "description"),
        (1, 1, "item_code"),
    ]
    assert score.lines == Counts(tp=1, fp=1, fn=1)  # item_code is strict
    assert score.line_fields["item_code"].correct == 1
    assert score.line_fields["item_code"].total == 2
    assert score.line_fields["description"].accuracy == 1.0


@pytest.mark.parametrize(
    ("gold_desc", "predicted_desc", "aligned"),
    [
        ("abcde", "abcdz", True),  # similarity 2*4/10 = 0.80: exactly the threshold
        ("abcd", "abcz", False),  # 2*3/8 = 0.75
        ("Hex bolt M8", "HEX  BOLT M9", True),  # normalised: 2*10/22 = 0.91
    ],
)
def test_description_threshold(gold_desc: str, predicted_desc: str, aligned: bool) -> None:
    gold = inv([line("X1", gold_desc, 1, "1.00", "1.00")], subtotal="1.00")
    predicted = inv([line("Y2", predicted_desc, 1, "1.00", "1.00")], subtotal="1.00")

    score = score_document("d", gold, predicted)

    assert len(score.alignment) == int(aligned)
    # Either way the line is not strictly correct: 1 FP + 1 FN.
    assert score.lines == Counts(fp=1, fn=1)


def test_unaligned_lines_are_excluded_from_per_field_accuracy() -> None:
    unrelated = line("Z9", "Thermal paste", 10, "50.00", "500.00")

    score = score_document("d", GOLD, inv([unrelated, WASHER]))

    assert score.lines == Counts(tp=1, fp=1, fn=1)
    assert score.line_fields["qty"].total == 1  # only the aligned WASHER pair


def test_line_tax_strict_only_when_gold_has_it() -> None:
    no_tax = {k: v for k, v in BOLT.items() if k != "line_tax"}

    # Gold lacks line_tax, prediction adds it: ignored for strict, counted in per-field accuracy.
    extra = score_document("d", inv([no_tax, WASHER]), inv([BOLT, WASHER]))
    assert extra.lines == Counts(tp=2)
    assert extra.line_fields["line_tax"].correct == 1
    assert extra.line_fields["line_tax"].total == 2

    # Gold has line_tax, prediction omits it: the line is wrong.
    missing = score_document("d", GOLD, inv([no_tax, WASHER]))
    assert missing.lines == Counts(tp=1, fp=1, fn=1)


# --- aggregation ----------------------------------------------------------------------------


def test_micro_aggregation_and_rates() -> None:
    perfect = score_document("d1", GOLD, inv())
    one_wrong = score_document("d2", GOLD, inv(total="1770.01"))
    failed = score_document("d3", GOLD, None)

    report = aggregate([perfect, one_wrong, failed])

    # Header: 8+7+0 TP, 0+1+0 FP, 0+1+8 FN.
    assert report.header == Counts(tp=15, fp=1, fn=9)
    assert report.header.precision == 15 / 16
    assert report.header.recall == 15 / 24
    assert report.header_by_field["total"] == Counts(tp=1, fp=1, fn=2)
    # Lines: 2+2+0 TP, 0 FP, 0+0+2 FN.
    assert report.lines == Counts(tp=4, fn=2)
    assert report.line_fields["qty"].total == 4
    assert report.total_exact_match_rate == 1 / 3
    assert report.document_exact_match_rate == 1 / 3
    assert report.schema_failure_rate == 1 / 3
    assert report.validation_outcomes == {"valid": 1, "rounding_warning": 0, "invalid": 2}


def test_aggregate_rejects_no_documents() -> None:
    with pytest.raises(ValueError, match="no documents"):
        aggregate([])


# --- the committed prototype dataset --------------------------------------------------------

PROTOTYPE = Path(__file__).parents[3] / "evaluations/datasets/synthetic-invoices/v0-prototype"


def test_prototype_ground_truth_scores_perfectly_against_itself() -> None:
    # Gold is read only from the printed "invoice" part, never from "expected".
    manifest = json.loads((PROTOTYPE / "manifest.json").read_text(encoding="utf-8"))
    scores = []
    for entry in manifest["documents"]:
        truth = json.loads((PROTOTYPE / entry["ground_truth"]).read_text(encoding="utf-8"))
        gold = Invoice.model_validate(truth["invoice"])
        scores.append(score_document(entry["id"], gold, gold))

    report = aggregate(scores)

    assert report.documents == 8
    assert report.header.f1 == report.lines.f1 == report.document_exact_match_rate == 1.0
    assert report.lines.tp == 26  # the line count the GPT review checked
    assert report.validation_outcomes == {"valid": 7, "rounding_warning": 1, "invalid": 0}


# --- regressions: repeated item codes (GPT review of M2 step 3) ------------------------------

RATE_5 = line("A", "Item", 1, "100.00", "100.00", rate="0.05", line_tax="5.00")
RATE_18 = line("A", "Item", 1, "100.00", "100.00", rate="0.18", line_tax="18.00")


@pytest.mark.parametrize("with_line_tax", [True, False])
def test_same_code_lines_differing_only_in_rate_align_correctly(with_line_tax: bool) -> None:
    # qty, price and net are equal across both lines, so the old objective tied and fell back
    # to position: TP 0, FP 2, FN 2 for a prediction that is exactly right, only reversed.
    lines = [RATE_5, RATE_18]
    if not with_line_tax:
        lines = [{k: v for k, v in x.items() if k != "line_tax"} for x in lines]
    gold = inv(lines, subtotal="200.00", tax_total="23.00", total="223.00")
    predicted = inv(lines[::-1], subtotal="200.00", tax_total="23.00", total="223.00")

    score = score_document("d", gold, predicted)

    assert score.lines == Counts(tp=2)
    assert [(p.gold, p.predicted) for p in score.alignment] == [(0, 1), (1, 0)]


def test_strict_matches_take_priority_over_total_equal_values() -> None:
    # Discriminating case found by the GPT review of 8e6eb93. Maximising equal field values
    # alone prefers the in-order pairing (3 + 3 = 6 equal values, zero fully correct pairs) over
    # the crossed pairing (4 + 1 = 5 equal values, one fully correct pair). Strict-first must
    # pick the crossed pairing. Gold line 0 has no line_tax, so its line_tax is not compared.
    g0 = line("A", "Item", 1, "100.00", "100.00", rate="0.05")
    g1 = line("A", "Item", 2, "50.00", "100.00", rate="0.05", line_tax="5.00")
    p0 = line("A", "Item", 1, "100.00", "100.00", rate="0.18", line_tax="18.00")
    p1 = line("A", "Item", 1, "100.00", "100.00", rate="0.05", line_tax="5.00")
    gold = inv([g0, g1], subtotal="200.00", tax_total="10.00", total="210.00")
    predicted = inv([p0, p1], subtotal="200.00", tax_total="23.00", total="223.00")

    score = score_document("d", gold, predicted)

    assert score.lines == Counts(tp=1, fp=1, fn=1)
    assert [(p.gold, p.predicted) for p in score.alignment] == [(0, 1), (1, 0)]


def test_gold_without_line_tax_ignores_predicted_line_tax_when_aligning() -> None:
    plain_5 = {k: v for k, v in RATE_5.items() if k != "line_tax"}
    plain_18 = {k: v for k, v in RATE_18.items() if k != "line_tax"}
    gold = inv([plain_5, plain_18], subtotal="200.00", tax_total="23.00", total="223.00")
    predicted = inv([RATE_18, RATE_5], subtotal="200.00", tax_total="23.00", total="223.00")

    assert score_document("d", gold, predicted).lines == Counts(tp=2)
