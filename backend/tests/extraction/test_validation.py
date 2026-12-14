"""Arithmetic validation: the worked examples and edge cases of PRODUCT-SPEC section 5."""

from decimal import Decimal
from typing import Any

import pytest

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import round_money, validate_invoice, validate_raw


def line(
    code: str, qty: int, price: str, rate: str, net: str, tax: str | None = None
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "item_code": code,
        "description": f"item {code}",
        "qty": qty,
        "unit_price": price,
        "tax_rate": rate,
        "line_net": net,
    }
    if tax is not None:
        data["line_tax"] = tax
    return data


def invoice(
    lines: list[dict[str, Any]], subtotal: str, tax_total: str, total: str
) -> dict[str, Any]:
    return {
        "invoice_number": "INV-2026/0457",
        "invoice_date": "2026-03-12",
        "supplier_name": "Sharma Industrial Supplies",
        "po_ref": "PO-1001",
        "lines": lines,
        "subtotal": subtotal,
        "tax_total": tax_total,
        "total": total,
    }


# PRODUCT-SPEC section 5 worked example.
WORKED_LINES = [
    line("GLV-01", 500, "42.50", "0.12", "21250.00", "2550.00"),
    line("HAT-02", 120, "315.00", "0.18", "37800.00", "6804.00"),
    line("CTY-03", 37, "18.35", "0.18", "678.95", "122.21"),
]


def test_worked_example_is_valid_and_recomputes_spec_totals() -> None:
    parsed, result = validate_raw(invoice(WORKED_LINES, "59728.95", "9476.21", "69205.16"))

    assert parsed is not None
    assert result.outcome == "valid"
    assert result.issues == ()
    assert result.recomputed is not None
    assert result.recomputed.subtotal == Decimal("59728.95")
    assert result.recomputed.tax_total == Decimal("9476.21")
    assert result.recomputed.total == Decimal("69205.16")
    assert result.recomputed.lines[2].line_tax == Decimal("122.21")  # 122.2110 rounded


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1.845", "1.85"), ("1.844", "1.84"), ("122.2110", "122.21"), ("0.005", "0.01")],
)
def test_round_money_is_half_up(value: str, expected: str) -> None:
    assert round_money(Decimal(value)) == Decimal(expected)


def test_half_paisa_line_tax_rounds_up() -> None:
    _, result = validate_raw(
        invoice([line("X", 41, "0.25", "0.18", "10.25", "1.85")], "10.25", "1.85", "12.10")
    )

    assert result.outcome == "valid"


def test_supplier_invoice_level_tax_rounding_is_a_warning() -> None:
    # Per-line tax 1.85 + 1.85 = 3.70; supplier taxed the whole invoice: 20.50 x 18% = 3.69.
    lines = [line("A", 41, "0.25", "0.18", "10.25"), line("B", 41, "0.25", "0.18", "10.25")]
    _, result = validate_raw(invoice(lines, "20.50", "3.69", "24.19"))

    assert result.outcome == "rounding_warning"
    assert {i.code for i in result.issues} == {"tax_total_mismatch", "total_mismatch"}
    assert result.recomputed is not None
    assert result.recomputed.total == Decimal("24.20")  # recomputed value is authoritative


def test_tax_total_off_by_exactly_one_rupee_is_a_warning() -> None:
    _, result = validate_raw(invoice(WORKED_LINES[:2], "59050.00", "9353.00", "68403.00"))

    assert result.outcome == "rounding_warning"


def test_tax_total_off_by_more_than_one_rupee_is_invalid() -> None:
    _, result = validate_raw(invoice(WORKED_LINES[:2], "59050.00", "9352.99", "68402.99"))

    assert result.outcome == "invalid"
    assert "tax_total_mismatch" in {i.code for i in result.issues}


def test_offsetting_subtotal_and_tax_errors_are_invalid() -> None:
    # Subtotal +100 and tax -100: grand total still matches, but subtotal must be exact.
    _, result = validate_raw(invoice(WORKED_LINES[:2], "59150.00", "9254.00", "68404.00"))

    assert result.outcome == "invalid"
    assert "subtotal_mismatch" in {i.code for i in result.issues}


def test_offsetting_line_tax_errors_are_invalid() -> None:
    lines = [
        line("GLV-01", 500, "42.50", "0.12", "21250.00", "2555.00"),  # +5
        line("HAT-02", 120, "315.00", "0.18", "37800.00", "6799.00"),  # -5
    ]
    _, result = validate_raw(invoice(lines, "59050.00", "9354.00", "68404.00"))

    assert result.outcome == "invalid"
    assert [i.line_index for i in result.issues if i.code == "line_tax_mismatch"] == [0, 1]


def test_line_tax_off_by_one_paisa_is_a_warning() -> None:
    lines = [line("X", 41, "0.25", "0.18", "10.25", "1.84")]
    _, result = validate_raw(invoice(lines, "10.25", "1.85", "12.10"))

    assert result.outcome == "rounding_warning"
    assert [i.code for i in result.issues] == ["line_tax_mismatch"]


def test_line_tax_off_by_two_paise_is_invalid() -> None:
    # The first paisa beyond the Rs 0.01 tolerance; nothing else on the invoice is wrong.
    lines = [line("X", 41, "0.25", "0.18", "10.25", "1.87")]
    _, result = validate_raw(invoice(lines, "10.25", "1.85", "12.10"))

    assert result.outcome == "invalid"
    assert [i.code for i in result.issues] == ["line_tax_mismatch"]


def test_largest_in_bound_values_are_computed_exactly() -> None:
    # 1,000,000 x 9,999,999,999,999.99 has 21 significant digits; no paisa may be lost.
    big = line("BIG", 1_000_000, "9999999999999.99", "0.1825", "9999999999999.99")
    lines = [big, line("ONE", 1, "0.01", "0", "0.01")]
    _, result = validate_raw(invoice(lines, "0.01", "0.00", "0.01"))

    assert result.outcome == "invalid"  # the printed values are wrong, but no exception
    assert result.recomputed is not None
    assert result.recomputed.lines[0].line_net == Decimal("9999999999999990000.00")
    assert result.recomputed.lines[0].line_tax == Decimal("1824999999999998175.00")
    assert result.recomputed.subtotal == Decimal("9999999999999990000.01")


def test_parsed_lines_are_immutable() -> None:
    parsed, _ = validate_raw(invoice(WORKED_LINES, "59728.95", "9476.21", "69205.16"))

    assert parsed is not None
    assert isinstance(parsed.lines, tuple)


def test_line_net_mismatch_is_invalid() -> None:
    lines = [line("GLV-01", 500, "42.50", "0.12", "21250.01")]
    _, result = validate_raw(invoice(lines, "21250.01", "2550.00", "23800.01"))

    assert result.outcome == "invalid"
    assert result.issues[0].code == "line_net_mismatch"


def test_internally_inconsistent_total_is_invalid() -> None:
    _, result = validate_raw(invoice(WORKED_LINES[:2], "59050.00", "9354.00", "68405.00"))

    assert result.outcome == "invalid"
    assert "total_inconsistent" in {i.code for i in result.issues}


def test_validate_invoice_accepts_parsed_model() -> None:
    parsed = Invoice.model_validate(invoice(WORKED_LINES, "59728.95", "9476.21", "69205.16"))

    assert validate_invoice(parsed).outcome == "valid"


# --- schema guards (untrusted extractor output) -------------------------------------------


@pytest.mark.parametrize(
    ("mutate", "field_fragment"),
    [
        (lambda d: d.update(total=69205.16), "total"),  # float money
        (lambda d: d.update(total=69205), "total"),  # int money: the spec requires strings
        (lambda d: d.update(total=True), "total"),
        (lambda d: d.update(total="6.920516E+4"), "total"),  # exponent notation
        (lambda d: d.update(total=" 69205.16"), "total"),  # whitespace is not normalised
        (lambda d: d.update(total="NaN"), "total"),
        (lambda d: d.update(total="Infinity"), "total"),
        # Non-ASCII digits: Python's \d and Decimal accept them, the provider schema does not.
        (lambda d: d.update(total="\u0666\u0669205.16"), "total"),  # Arabic-Indic 6, 9
        (lambda d: d.update(subtotal="\u0665\u0669728.95"), "subtotal"),  # Devanagari 5, 9
        (lambda d: d["lines"][0].update(unit_price="\uff14\uff12.50"), "unit_price"),  # fullwidth
        (lambda d: d["lines"][0].update(tax_rate="0.\u0967\u096e"), "tax_rate"),  # Devanagari
        (lambda d: d.update(invoice_date="\u0968\u0966\u0968\u096c-03-12"), "invoice_date"),
        (lambda d: d.update(subtotal="-1.00"), "subtotal"),
        (lambda d: d.update(subtotal="-0.00"), "subtotal"),
        (lambda d: d.update(total="10000000000000.00"), "total"),  # above the 13-digit bound
        (lambda d: d["lines"][0].update(unit_price="42.505"), "unit_price"),  # 3 decimal places
        (lambda d: d["lines"][0].update(qty=0), "qty"),
        (lambda d: d["lines"][0].update(qty=2.0), "qty"),  # float quantity
        (lambda d: d["lines"][0].update(qty="500"), "qty"),  # string quantity
        (lambda d: d["lines"][0].update(qty="500.0"), "qty"),
        (lambda d: d["lines"][0].update(qty=True), "qty"),
        (lambda d: d["lines"][0].update(qty=1_000_001), "qty"),  # above MAX_QTY
        (lambda d: d["lines"][0].update(tax_rate="18"), "tax_rate"),  # percent, not fraction
        (lambda d: d["lines"][0].update(tax_rate="1.5"), "tax_rate"),
        (lambda d: d["lines"][0].update(tax_rate="0.12345"), "tax_rate"),  # 5 decimal places
        (lambda d: d["lines"][0].pop("item_code"), "item_code"),
        (lambda d: d.update(invoice_date=0), "invoice_date"),  # timestamp, not ISO 8601
        (lambda d: d.update(invoice_date="1773273600"), "invoice_date"),
        (lambda d: d.update(invoice_date="2026-3-12"), "invoice_date"),
        (lambda d: d.update(invoice_date="2026-02-30"), "invoice_date"),  # no such day
        (lambda d: d.pop("invoice_number"), "invoice_number"),
        (lambda d: d.pop("po_ref"), "po_ref"),
        (lambda d: d.update(lines=[]), "lines"),
        (lambda d: d.update(approved=True), "approved"),  # unknown key rejected
        (lambda d: d.update(source_document_id="scan-1"), "source_document_id"),  # ingestion's
    ],
)
def test_schema_failures_are_invalid(mutate: Any, field_fragment: str) -> None:
    data = invoice([dict(x) for x in WORKED_LINES], "59728.95", "9476.21", "69205.16")
    mutate(data)

    parsed, result = validate_raw(data)

    assert parsed is None
    assert result.outcome == "invalid"
    assert result.recomputed is None
    assert any(i.code == "schema" and field_fragment in i.message for i in result.issues)
