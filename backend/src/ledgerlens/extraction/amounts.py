"""Deterministic normalisation of amounts transcribed as printed (M2 step 7, Pipeline B).

A model asked to copy an amount *as printed* returns strings such as ``"Rs. 1,15,967.18"``. This
module turns them into the schema's plain form (``"115967.18"``) with exact string operations,
or rejects them with a reason. It never guesses:

- Grouping is validated *before* any comma is removed: Western (``115,967.18``), Indian
  (``1,15,967.18``) or none (``115967.18``). Anything else (``1,2345.00``, ``12,34,56.78``) is
  rejected, never "repaired".
- 0 to 2 decimal places; ``"1,000"`` -> ``"1000.00"``, ``"950.5"`` -> ``"950.50"``. A decimal
  point always means a decimal point: ``"1.15"`` stays 1.15.
- An optional INR prefix (``₹``, ``Rs.``, ``Rs``, ``INR``) and surrounding spaces, tabs or
  no-break spaces are accepted. Any other currency, sign, exponent, letter or symbol is rejected.
- Only ASCII digits: other Unicode digits are rejected.
- The schema's bounds hold: non-negative, at most 13 integer digits.

The result is a string built from the input's own digits, so it is independent of the caller's
Decimal context. Model output is untrusted: a rejected value is reported, never used.
"""

import re
from dataclasses import dataclass
from typing import Any, Literal

MAX_INTEGER_DIGITS = 13  # as MONEY_PATTERN in schema.py

Reason = Literal[
    "not_a_string",
    "empty",
    "unsupported_prefix",
    "invalid_characters",
    "malformed_number",
    "invalid_grouping",
    "too_many_decimals",
    "out_of_bounds",
]

_SURROUNDING = " \t\u00a0"  # space, tab, no-break space
_PREFIX = re.compile(r"(?:₹|Rs\.?|INR) ?")
_NUMBER_CHARS = re.compile(r"[0-9.,]+")
# Another currency before a figure: letters (optionally with a dot) or one symbol, e.g. "USD 5"
# or "$5". A sign is not a currency: "-5" is rejected as invalid characters.
_OTHER_PREFIX = re.compile(r"(?:[^\W\d_]+\.?|[^\w\s.,+-]) ?[0-9][0-9.,]*")
_NUMBER = re.compile(r"(?P<whole>[0-9][0-9,]*)(?:\.(?P<fraction>[0-9]+))?")
_UNGROUPED = re.compile(r"[0-9]+")
_WESTERN = re.compile(r"[1-9][0-9]{0,2}(?:,[0-9]{3})+")
_INDIAN = re.compile(r"[1-9][0-9]?(?:,[0-9]{2})*,[0-9]{3}")


class AmountRejected(ValueError):
    def __init__(self, reason: Reason, value: object) -> None:
        super().__init__(f"{reason}: {value!r}")
        self.reason: Reason = reason


def normalise_amount(value: object) -> str:
    """The plain amount (``"115967.18"``) for a printed one, or ``AmountRejected``."""
    if not isinstance(value, str):
        raise AmountRejected("not_a_string", value)
    text = value.strip(_SURROUNDING)
    if not text:
        raise AmountRejected("empty", value)
    prefix = _PREFIX.match(text)
    if prefix:
        text = text[prefix.end() :]
    if not _NUMBER_CHARS.fullmatch(text):
        # A letter or symbol where a figure should be: another currency, a sign, an exponent,
        # NaN/Infinity, a non-ASCII digit, or text.
        foreign = not prefix and _OTHER_PREFIX.fullmatch(text)
        raise AmountRejected("unsupported_prefix" if foreign else "invalid_characters", value)
    number = _NUMBER.fullmatch(text)
    if not number:  # e.g. "1.2.3", ".50", "1."
        raise AmountRejected("malformed_number", value)
    whole, fraction = number["whole"], number["fraction"] or ""
    if "," in whole:
        if not (_WESTERN.fullmatch(whole) or _INDIAN.fullmatch(whole)):
            raise AmountRejected("invalid_grouping", value)
        whole = whole.replace(",", "")
    elif not _UNGROUPED.fullmatch(whole):  # pragma: no cover - guaranteed by _NUMBER
        raise AmountRejected("malformed_number", value)
    if len(fraction) > 2:
        raise AmountRejected("too_many_decimals", value)
    whole = whole.lstrip("0") or "0"
    if len(whole) > MAX_INTEGER_DIGITS:
        raise AmountRejected("out_of_bounds", value)
    return f"{whole}.{fraction.ljust(2, '0')}"


# --- applied to a whole raw prediction ------------------------------------------------------

HEADER_MONEY_FIELDS = ("subtotal", "tax_total", "total")
LINE_MONEY_FIELDS = ("unit_price", "line_net", "line_tax")


@dataclass(frozen=True)
class NormalisationRecord:
    field: str  # path in the raw output, e.g. "subtotal" or "lines[2].unit_price"
    original: Any
    normalised: str | None
    status: Literal["normalised", "rejected"]
    reason: Reason | None


def _apply(
    container: dict[str, Any], key: str, path: str, records: list[NormalisationRecord]
) -> None:
    if container.get(key) is None:  # absent: nothing was transcribed (the schema decides)
        return
    original = container[key]
    try:
        container[key] = normalise_amount(original)
    except AmountRejected as exc:
        records.append(NormalisationRecord(path, original, None, "rejected", exc.reason))
    else:
        records.append(NormalisationRecord(path, original, container[key], "normalised", None))


def normalise_raw_invoice(raw: Any) -> tuple[Any, tuple[NormalisationRecord, ...]]:
    """Normalise every money field of a raw prediction; the input is never modified.

    A rejected field keeps its original value (which the strict schema then also rejects). The
    caller must treat any rejection as a schema failure: the records say which field and why.
    A structurally wrong prediction is returned unchanged, for the schema to reject.
    """
    if not isinstance(raw, dict):
        return raw, ()
    result = dict(raw)
    records: list[NormalisationRecord] = []
    for key in HEADER_MONEY_FIELDS:
        _apply(result, key, key, records)
    if isinstance(raw.get("lines"), list):
        result["lines"] = []
        for index, line in enumerate(raw["lines"]):
            if isinstance(line, dict):
                line = dict(line)
                for key in LINE_MONEY_FIELDS:
                    _apply(line, key, f"lines[{index}].{key}", records)
            result["lines"].append(line)
    return result, tuple(records)
