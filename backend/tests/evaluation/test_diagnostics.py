"""Secondary diagnostics: unsupported optional fields and full transcription exact match."""

from typing import Any

from ledgerlens.evaluation.diagnostics import aggregate_diagnostics, diagnose
from ledgerlens.evaluation.extraction_metrics import score_document
from ledgerlens.extraction.schema import Invoice

HEADER: dict[str, Any] = {
    "invoice_number": "INV-1",
    "invoice_date": "2026-03-12",
    "supplier_name": "Acme Tools",
    "po_ref": "PO-1",
    "subtotal": "300.00",
    "tax_total": "54.00",
    "total": "354.00",
}


def line(code: str, net: str, **extra: str) -> dict[str, Any]:
    return {
        "item_code": code,
        "description": f"item {code}",
        "qty": 1,
        "unit_price": net,
        "tax_rate": "0.18",
        "line_net": net,
        **extra,
    }


def inv(lines: list[dict[str, Any]], **changes: Any) -> Invoice:
    return Invoice.model_validate({**HEADER, "lines": lines, **changes})


GOLD = inv([line("A", "100.00"), line("B", "200.00")])


def test_perfect_prediction_is_a_full_transcription_match() -> None:
    diagnostics = diagnose("d", GOLD, GOLD)

    assert diagnostics.full_transcription_match
    assert diagnostics.unsupported_optional == 0
    # Opportunities: 3 optional header fields gold lacks + 2 aligned lines without line_tax.
    assert diagnostics.unsupported_opportunities == 5


def test_unsupported_line_tax_is_invisible_to_strict_metrics_but_diagnosed() -> None:
    # The doc-0006 pattern: a line_tax the document does not print.
    predicted = inv([line("A", "100.00", line_tax="18.00"), line("B", "200.00")])

    score = score_document("d", GOLD, predicted)
    diagnostics = diagnose("d", GOLD, predicted)

    assert score.exact_match  # primary definition unchanged: strict lines ignore it
    assert not diagnostics.full_transcription_match
    assert diagnostics.unsupported_optional == 1
    (difference,) = diagnostics.differences
    assert (difference.field, difference.kind, difference.gold, difference.predicted) == (
        "lines[0].line_tax",
        "unsupported",
        None,
        "18.00",
    )


def test_unsupported_header_field_and_text_fields_are_compared_normalised() -> None:
    gold = inv([line("A", "100.00")], notes="Thank you", subtotal="100.00", total="118.00")
    predicted = inv(
        [line("A", "100.00")],
        notes="  THANK   you ",  # same after normalisation
        service_period="Q1 2026",  # not printed
        subtotal="100.00",
        total="118.00",
    )

    diagnostics = diagnose("d", gold, predicted)

    assert [(d.field, d.kind) for d in diagnostics.differences] == [
        ("service_period", "unsupported")
    ]


def test_substitutions_omissions_and_unaligned_lines_are_listed() -> None:
    predicted = inv(
        [
            line("A", "1.00"),
            line("Z", "5.00", description="Zebra crossing paint"),
        ],  # A's amounts wrong; B missing; Z extra
        supplier_tax_id=None,
    )
    gold = inv([line("A", "100.00"), line("B", "200.00")], supplier_tax_id="SYN-1")

    kinds = {(d.field, d.kind) for d in diagnose("d", gold, predicted).differences}

    assert ("supplier_tax_id", "omission") in kinds
    assert ("lines[0].unit_price", "substitution") in kinds
    assert ("lines[0].line_net", "substitution") in kinds
    assert ("lines[1]", "missing_line") in kinds
    assert ("predicted_lines[1]", "extra_line") in kinds


def test_schema_failure_contributes_no_opportunities() -> None:
    report = aggregate_diagnostics([diagnose("a", GOLD, None), diagnose("b", GOLD, GOLD)])

    assert report.documents == 2 and report.scored_documents == 1
    assert report.unsupported_optional_opportunities == 5
    assert report.full_transcription_matches == 1
    assert report.full_transcription_match_rate == 0.5
    assert report.unsupported_optional_rate == 0.0


def test_reordered_duplicate_code_lines_are_not_reported_as_substitutions() -> None:
    # GPT review: two lines with the same code and identical financial fields, differing only in
    # description, predicted in reverse order. The primary alignment ties on every financial
    # criterion and falls back to position; diagnostics must prefer the fully transcribed pairing.
    east = line("A", "150.00", description="East")
    west = line("A", "150.00", description="West")
    gold = inv([east, west], subtotal="300.00", tax_total="54.00", total="354.00")
    predicted = inv([west, east], subtotal="300.00", tax_total="54.00", total="354.00")

    diagnostics = diagnose("d", gold, predicted)

    assert diagnostics.differences == ()
    assert score_document("d", gold, predicted).exact_match  # primary result unchanged


def test_description_never_overrides_a_better_financial_pairing() -> None:
    # Gold A/East 100.00 and A/West 200.00. The prediction swaps the descriptions but keeps the
    # amounts in place: financial equivalence must win, so the descriptions are the errors.
    gold = inv([line("A", "100.00", description="East"), line("A", "200.00", description="West")])
    predicted = inv(
        [line("A", "100.00", description="West"), line("A", "200.00", description="East")]
    )

    kinds = [(d.field, d.kind) for d in diagnose("d", gold, predicted).differences]

    assert kinds == [
        ("lines[0].description", "substitution"),
        ("lines[1].description", "substitution"),
    ]
