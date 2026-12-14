"""Schema for an extracted invoice (PRODUCT-SPEC section 4).

Extractor output (from an LLM or the rule-based baseline) is untrusted. It is parsed into these
models before any further processing, and the formats are deliberately strict:

- Money is a plain decimal string such as ``"1234.50"`` (or a ``Decimal`` when built in code).
  Floats, ints, exponents, signs, NaN and Infinity are rejected, and amounts are bounded so
  that Decimal arithmetic on them is always exact.
- Quantities are JSON integers and dates are ``YYYY-MM-DD`` strings; nothing is coerced.

``source_document_id`` is not part of this schema: ingestion assigns it, never the extractor.
"""

import re
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

MAX_QTY = 1_000_000

# Public so that output schemas given to LLM providers use exactly these formats.
# Up to 13 integer digits (below Rs 10 lakh crore) and at most 2 decimal places.
MONEY_PATTERN = r"\d{1,13}(\.\d{1,2})?"
# A fraction from 0 to 1 with at most 4 decimal places (e.g. "0.18", "0.1825").
RATE_PATTERN = r"0(\.\d{1,4})?|1(\.0{1,4})?"
DATE_PATTERN = r"\d{4}-\d{2}-\d{2}"
TEXT_MAX_LENGTH = 500
NOTES_MAX_LENGTH = 2000
MAX_LINES = 200

# re.ASCII: in Python, \d also matches non-ASCII digits (e.g. "\u0661"), which Decimal would
# then accept. JSON Schema (ECMA-262) \d is ASCII-only, so the pattern text, and with it the
# provider schemas and their pinned hashes, stays the same on both sides.
_MONEY_RE = re.compile(MONEY_PATTERN, re.ASCII)
_RATE_RE = re.compile(RATE_PATTERN, re.ASCII)
_DATE_RE = re.compile(DATE_PATTERN, re.ASCII)


def _decimal_text(value: Any) -> str:
    if isinstance(value, Decimal):
        return format(value, "f")  # plain notation; NaN/Infinity stay non-numeric text
    if isinstance(value, str):
        return value
    raise ValueError("must be a decimal string, not a number")


def _parse_money(value: Any) -> Decimal:
    text = _decimal_text(value)
    if not _MONEY_RE.fullmatch(text):
        raise ValueError(
            "must be a plain non-negative amount with at most 2 decimal places and 13 digits"
        )
    return Decimal(text)


def _parse_rate(value: Any) -> Decimal:
    text = _decimal_text(value)
    if not _RATE_RE.fullmatch(text):
        raise ValueError("must be a fraction from 0 to 1 with at most 4 decimal places")
    return Decimal(text)


def _parse_date(value: Any) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if isinstance(value, str) and _DATE_RE.fullmatch(value):
        return date.fromisoformat(value)
    raise ValueError("must be an ISO 8601 date string (YYYY-MM-DD)")


Money = Annotated[Decimal, BeforeValidator(_parse_money)]
"""A non-negative INR amount with at most 2 decimal places (paise)."""

TaxRate = Annotated[Decimal, BeforeValidator(_parse_rate)]
"""A tax rate as a fraction, e.g. Decimal("0.18") for 18%."""

IsoDate = Annotated[date, BeforeValidator(_parse_date)]

Quantity = Annotated[int, Field(strict=True, gt=0, le=MAX_QTY)]

Text = Annotated[str, Field(min_length=1, max_length=TEXT_MAX_LENGTH)]


class _Strict(BaseModel):
    # Unknown keys are rejected so a malformed extractor output cannot slip extra data through.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class InvoiceLine(_Strict):
    item_code: Text
    description: Text
    qty: Quantity
    unit_price: Money
    tax_rate: TaxRate
    line_net: Money
    line_tax: Money | None = None  # optional: not every invoice prints per-line tax


class Invoice(_Strict):
    invoice_number: Text
    invoice_date: IsoDate
    supplier_name: Text
    supplier_tax_id: Text | None = None
    po_ref: Text
    service_period: Text | None = None
    notes: Annotated[str, Field(max_length=NOTES_MAX_LENGTH)] | None = None  # untrusted text
    lines: Annotated[tuple[InvoiceLine, ...], Field(min_length=1, max_length=MAX_LINES)]
    subtotal: Money
    tax_total: Money
    total: Money
