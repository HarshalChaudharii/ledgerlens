"""Rule-based PDF baseline: parsing helpers, rules on hand-written text, and end to end."""

import pytest

from ledgerlens.evaluation.extraction_metrics import Counts, aggregate, score_document
from ledgerlens.extraction.rules_baseline import (
    extract_fields,
    extract_invoice,
    parse_amount,
    parse_date,
    parse_rate,
    pdf_text,
)
from ledgerlens.extraction.validation import validate_raw
from ledgerlens.synthetic.generator import generate
from ledgerlens.synthetic.render import render_pdf


@pytest.mark.parametrize(
    ("text", "expected"),
    [("3,07,814.64", "307814.64"), ("Rs. 1,985,440.37", "1985440.37"), ("0.00", "0.00")],
)
def test_parse_amount(text: str, expected: str) -> None:
    assert parse_amount(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"), [("18%", "0.18"), ("0%", "0.00"), ("5%", "0.05"), ("18.25%", "0.1825")]
)
def test_parse_rate(text: str, expected: str) -> None:
    assert parse_rate(text) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("21-11-2026", "2026-11-21"),
        ("29 Jun 2026", "2026-06-29"),
        ("31-02-2026", None),  # no such day
        ("June the 29th", None),
    ],
)
def test_parse_date(text: str, expected: str | None) -> None:
    assert parse_date(text) == expected


T1_TEXT = """TAX INVOICE
Konkan Safety Equipment Co
Tax ID: SYN-TX-51983
Invoice No: KSE/2026/7437
Invoice Date: 21-11-2026
PO Ref: PO-1374
# Item Code Description Qty Rate Tax % Net Tax
1 MCB-10 Miniature circuit breaker, 16 A 31 349.25 18% 10,826.75 1,948.82
2 WIRE-11 Copper wire, 1.5 sq mm (90 m coil) 172 1,789.62 18% 3,07,814.64 55,406.64
Subtotal 3,18,641.39
Tax 57,355.46
Total (INR) 3,75,996.85
"""

T2_TEXT = """Deccan Office Solutions Invoice
Bill No. DOS/2026/1493
Dated 29 Jun 2026
Purchase Order PO-1053
Service period January 2026
Code Item Quantity Unit Price Tax Amount
GLV-01 Safety gloves, nitrile (pair) 81 36.13 12% 2,926.53
Taxable value Rs. 2,926.53
Tax amount Rs. 351.18
Amount payable Rs. 3,277.71
Goods delivered to the Pune warehouse.
"""


def test_rules_on_t1_text() -> None:
    assert extract_fields(T1_TEXT) == {
        "supplier_name": "Konkan Safety Equipment Co",
        "supplier_tax_id": "SYN-TX-51983",
        "invoice_number": "KSE/2026/7437",
        "invoice_date": "2026-11-21",
        "po_ref": "PO-1374",
        "lines": [
            {
                "item_code": "MCB-10",
                "description": "Miniature circuit breaker, 16 A",
                "qty": 31,
                "unit_price": "349.25",
                "tax_rate": "0.18",
                "line_net": "10826.75",
                "line_tax": "1948.82",
            },
            {
                "item_code": "WIRE-11",
                "description": "Copper wire, 1.5 sq mm (90 m coil)",
                "qty": 172,
                "unit_price": "1789.62",
                "tax_rate": "0.18",
                "line_net": "307814.64",
                "line_tax": "55406.64",
            },
        ],
        "subtotal": "318641.39",
        "tax_total": "57355.46",
        "total": "375996.85",
    }


def test_rules_on_t2_text_strip_title_and_ignore_free_text() -> None:
    fields = extract_fields(T2_TEXT)

    assert fields["supplier_name"] == "Deccan Office Solutions"
    assert "supplier_tax_id" not in fields  # not printed, so not invented
    assert fields["invoice_date"] == "2026-06-29"
    assert fields["service_period"] == "January 2026"
    assert fields["tax_total"] == "351.18"
    assert fields["total"] == "3277.71"
    assert "notes" not in fields
    assert [line.get("line_tax") for line in fields["lines"]] == [None]


def test_unknown_layout_fails_the_schema_rather_than_guessing() -> None:
    text = "Acme Ltd\nDocument ref: X-1\nWhen: 2026-03-12\nGrand sum 10.00\n"

    parsed, result = validate_raw(extract_fields(text))

    assert parsed is None
    assert result.outcome == "invalid"


def test_image_only_pdf_has_no_text_layer() -> None:
    from fpdf import FPDF

    pdf = FPDF()
    pdf.add_page()
    pdf.rect(10, 10, 50, 20)  # drawing only, no text

    assert pdf_text(bytes(pdf.output())).strip() == ""


def test_end_to_end_on_fresh_generated_documents() -> None:
    # Not the committed prototype: a separate seed, both templates. Digital PDFs of the two
    # development templates are the easy case; this is a regression check, not a benchmark.
    scores = []
    for item in generate(seed=4242, count=40):
        parsed, _ = validate_raw(extract_invoice(render_pdf(item.invoice, item.template)))
        scores.append(score_document(item.doc_id, item.invoice, parsed))

    report = aggregate(scores)

    assert report.schema_failure_rate == 0.0
    assert report.header == Counts(tp=report.header.tp)  # no FP, no FN
    assert report.lines == Counts(tp=report.lines.tp)
    assert report.document_exact_match_rate == 1.0


def test_two_column_line_is_split_at_a_punctuated_label() -> None:
    # Found on generated data: with no tax id line, the supplier name and "Invoice No:" share a
    # baseline and the text layer merges them.
    text = T1_TEXT.replace(
        "Konkan Safety Equipment Co\nTax ID: SYN-TX-51983\nInvoice No: KSE/2026/7437",
        "Konkan Safety Equipment Co Invoice No: KSE/2026/7437",
    )

    fields = extract_fields(text)

    assert fields["supplier_name"] == "Konkan Safety Equipment Co"
    assert fields["invoice_number"] == "KSE/2026/7437"


def test_parse_rate_ignores_the_callers_decimal_context() -> None:
    # Regression (GPT review of M2 step 4): under precision 3, "18.25%" became "0.182".
    from decimal import localcontext

    with localcontext() as ctx:
        ctx.prec = 3
        assert parse_rate("18.25%") == "0.1825"


@pytest.mark.parametrize("text", ["18.255%", "1000%", "-5%"])
def test_parse_rate_passes_out_of_bound_values_to_the_schema(text: str) -> None:
    assert parse_rate(text) == text.removesuffix("%")  # the schema then rejects it


def test_known_limitation_numeric_item_code_reads_as_row_number() -> None:
    # Documented baseline ambiguity, kept on purpose: an optional leading row number cannot be
    # told apart from a numeric item code. This test pins the behaviour so a change is visible.
    fields = extract_fields("1234 Steel bolt 1 100.00 18% 100.00\n")

    assert fields["lines"][0]["item_code"] == "Steel"
    assert fields["lines"][0]["description"] == "bolt"
