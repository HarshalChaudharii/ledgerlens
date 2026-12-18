"""Citable evidence: what one investigation's tools actually returned (PRODUCT-SPEC §7, §8).

Every record a tool returns carries an ``evidence_id`` and is registered in the investigation's
``EvidenceLedger``. A claim may cite only an id in that ledger, so an invented id, a record of
another investigation, or a stale record no tool returned (an earlier PO revision, a version
signed after ``as_of``) fails the first validator check by construction.

Id grammar:
- ``invoice:<id>``, ``invoice:<id>#line:<n>`` (n counts from 1);
- ``po:<po_number>``, ``po:<po_number>#line:<n>`` (the current revision only);
- ``grn:<id>``, ``grn:<id>#line:<n>``, ``grn:<po_number>#empty``;
- ``auth:<id>``, ``auth:<po_number>#empty``;
- ``contract:<contract_id>/<version>#chunk:<clause>``;
- ``exception:<id>``, ``similar:<invoice id>#empty``.
"""

import re
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Literal

Kind = Literal[
    "invoice",
    "invoice_line",
    "po",
    "po_line",
    "grn",
    "grn_line",
    "grn_empty",
    "auth",
    "auth_empty",
    "contract_chunk",
    "exception",
    "similar_invoice",
    "similar_empty",
]

_AMOUNT = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?![\w])")


@dataclass(frozen=True)
class Citable:
    evidence_id: str
    kind: Kind
    owner_supplier_id: str  # whose record this is: a different owner is a disclosure
    fields: dict[str, str] = field(default_factory=dict)  # normalised values
    item_code: str | None = None  # for line records
    text: str | None = None  # contract chunk text (untrusted)
    contract_id: str | None = None
    version: str | None = None


class EvidenceLedger:
    """The records returned to one investigation, by evidence id."""

    def __init__(self) -> None:
        self._records: dict[str, Citable] = {}

    def add(self, record: Citable) -> None:
        known = self._records.get(record.evidence_id)
        if known is not None and known != record:
            raise ValueError(f"evidence id {record.evidence_id!r} returned with other content")
        self._records[record.evidence_id] = record

    def get(self, evidence_id: str) -> Citable | None:
        return self._records.get(evidence_id)

    def __contains__(self, evidence_id: object) -> bool:
        return evidence_id in self._records

    def records(self) -> tuple[Citable, ...]:
        return tuple(self._records.values())


def normalise(value: str) -> str:
    """Claim and record values are compared after this: a decimal is its canonical number
    ("298" = "298.00" = "₹298.00" = "INR 298.00"; "1,250.0" = "1250"), anything else is
    case-folded with whitespace collapsed (dates are ISO strings already)."""
    text = " ".join(value.split()).casefold()
    number = re.sub(r"^(?:₹|inr|rs\.?)\s*", "", text).replace(",", "")
    try:
        parsed = Decimal(number)
    except InvalidOperation:
        return text
    if not parsed.is_finite():
        return text
    return format(parsed.normalize(), "f")


def amounts_in(text: str) -> set[str]:
    """Every number written in a text, normalised (for a contract chunk's value check)."""
    return {normalise(match) for match in _AMOUNT.findall(text)}
