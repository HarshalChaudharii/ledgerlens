"""Deterministic amount normalisation (Pipeline B): accepted forms, rejections, no repairs."""

import copy
from decimal import Decimal, localcontext
from typing import Any

import pytest

from ledgerlens.extraction.amounts import (
    AmountRejected,
    normalise_amount,
    normalise_raw_invoice,
)
from ledgerlens.extraction.schema import MONEY_PATTERN


@pytest.mark.parametrize(
    ("printed", "plain"),
    [
        ("115967.18", "115967.18"),
        ("115,967.18", "115967.18"),
        ("1,15,967.18", "115967.18"),
        ("1,000", "1000.00"),
        ("950.5", "950.50"),
        ("₹1,15,967.18", "115967.18"),  # the rupee sign
        ("₹ 1,15,967.18", "115967.18"),
        ("Rs. 1,15,967.18", "115967.18"),
        ("Rs.1,15,967.18", "115967.18"),
        ("Rs 950.50", "950.50"),
        ("INR 115,967.18", "115967.18"),
        ("0.00", "0.00"),
        ("0", "0.00"),
        ("1.15", "1.15"),  # a decimal point is a decimal point: never 115
        ("1,00,00,000.00", "10000000.00"),  # crore
        ("10,000,000.00", "10000000.00"),
        ("  1,000.00\t", "1000.00"),
        ("\u00a0Rs. 5.00\u00a0", "5.00"),
        ("1234567890123.99", "1234567890123.99"),  # 13 integer digits: the schema's limit
        ("007.50", "7.50"),  # ungrouped leading zeros carry no grouping to validate
    ],
)
def test_accepted_forms(printed: str, plain: str) -> None:
    assert normalise_amount(printed) == plain


@pytest.mark.parametrize(
    ("printed", "reason"),
    [
        ("1,2345.00", "invalid_grouping"),
        ("123,45", "invalid_grouping"),
        ("12,34,56.78", "invalid_grouping"),
        ("1,,000.00", "invalid_grouping"),
        ("0,100.00", "invalid_grouping"),
        ("1,000,00.00", "invalid_grouping"),  # Western then Indian groups
        ("1.2.3", "malformed_number"),
        (".50", "malformed_number"),
        ("1.", "malformed_number"),
        ("12O0.00", "invalid_characters"),  # letter O
        ("1,000.123", "too_many_decimals"),
        ("1e5", "invalid_characters"),
        ("1E+05", "invalid_characters"),
        ("NaN", "invalid_characters"),
        ("Infinity", "invalid_characters"),
        ("-100.00", "invalid_characters"),
        ("+100.00", "invalid_characters"),
        ("$100.00", "unsupported_prefix"),
        ("USD 100.00", "unsupported_prefix"),
        ("€100.00", "unsupported_prefix"),  # euro
        ("rs. 100.00", "unsupported_prefix"),  # only the documented spellings
        ("", "empty"),
        ("   ", "empty"),
        ("abc", "invalid_characters"),
        ("1 000.00", "invalid_characters"),
        ("Rs.  100.00", "invalid_characters"),  # at most one space after the prefix
        ("Rs. -5", "invalid_characters"),
        ("\u0967\u0968\u0969.\u0966\u0966", "invalid_characters"),  # Devanagari digits
        ("12345678901234.00", "out_of_bounds"),
    ],
)
def test_rejected_forms(printed: str, reason: str) -> None:
    with pytest.raises(AmountRejected) as caught:
        normalise_amount(printed)
    assert caught.value.reason == reason


@pytest.mark.parametrize("value", [None, 5, 5.0, Decimal("5.00"), ["5.00"]])
def test_only_strings_are_normalised(value: object) -> None:
    with pytest.raises(AmountRejected) as caught:
        normalise_amount(value)
    assert caught.value.reason == "not_a_string"


def test_every_accepted_result_satisfies_the_schema_pattern() -> None:
    import re

    for printed in ("1,15,967.18", "950.5", "0", "Rs. 1,000", "1234567890123.99"):
        assert re.fullmatch(MONEY_PATTERN, normalise_amount(printed))


def test_independent_of_the_callers_decimal_context() -> None:
    expected = [normalise_amount(v) for v in ("1,23,45,67,890.12", "1234567890123.99", "950.5")]
    with localcontext(prec=3, Emax=5):
        again = [normalise_amount(v) for v in ("1,23,45,67,890.12", "1234567890123.99", "950.5")]
    assert again == expected == ["1234567890.12", "1234567890123.99", "950.50"]


def _raw(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "invoice_number": "INV-1",
        "lines": [
            {"item_code": "A", "unit_price": "1,15,967.18", "line_net": "Rs. 950.5"},
            {"item_code": "B", "unit_price": "1,2345.00", "line_net": "10.00", "line_tax": None},
        ],
        "subtotal": "INR 1,000",
        "tax_total": "0.00",
        "total": "12O0.00",
    }
    return {**data, **overrides}


def test_a_whole_prediction_is_normalised_with_a_traceable_record() -> None:
    raw = _raw()
    before = copy.deepcopy(raw)
    result, records = normalise_raw_invoice(raw)
    assert raw == before  # the raw output is preserved untouched
    assert result["lines"][0] == {"item_code": "A", "unit_price": "115967.18", "line_net": "950.50"}
    assert result["subtotal"] == "1000.00"
    # A rejected value keeps its original (so the strict schema cannot accept it either).
    assert result["lines"][1]["unit_price"] == "1,2345.00"
    assert result["total"] == "12O0.00"
    table = {(r.field, r.status, r.reason) for r in records}
    assert table == {
        ("subtotal", "normalised", None),
        ("tax_total", "normalised", None),
        ("total", "rejected", "invalid_characters"),
        ("lines[0].unit_price", "normalised", None),
        ("lines[0].line_net", "normalised", None),
        ("lines[1].unit_price", "rejected", "invalid_grouping"),
        ("lines[1].line_net", "normalised", None),
    }  # a null line_tax is absent, not a value: no record
    rejected = next(r for r in records if r.field == "total")
    assert (rejected.original, rejected.normalised) == ("12O0.00", None)


@pytest.mark.parametrize("raw", [None, "text", [1, 2], {"lines": "not a list"}])
def test_structurally_wrong_output_is_left_for_the_schema(raw: Any) -> None:
    result, records = normalise_raw_invoice(raw)
    assert result == raw
    assert records == ()
