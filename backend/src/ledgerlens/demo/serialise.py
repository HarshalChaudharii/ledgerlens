"""JSON forms of extraction results, as stored (JSONB) and as served: money, rates and
quantities of money are decimal strings, never floats."""

from decimal import Decimal
from typing import Any

from ledgerlens.extraction.amounts import NormalisationRecord
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import ValidationResult


def decimal_text(value: Decimal) -> str:
    return format(value, "f")


def invoice_json(invoice: Invoice) -> dict[str, Any]:
    data: dict[str, Any] = invoice.model_dump(mode="json")
    return data


def validation_json(result: ValidationResult) -> dict[str, Any]:
    recomputed = result.recomputed
    return {
        "status": result.outcome,
        "issues": [
            {"code": i.code, "message": i.message, "line_index": i.line_index}
            for i in result.issues
        ],
        "recomputed": None
        if recomputed is None
        else {
            "lines": [
                {"line_net": decimal_text(r.line_net), "line_tax": decimal_text(r.line_tax)}
                for r in recomputed.lines
            ],
            "subtotal": decimal_text(recomputed.subtotal),
            "tax_total": decimal_text(recomputed.tax_total),
            "total": decimal_text(recomputed.total),
        },
    }


def normalisation_json(records: tuple[NormalisationRecord, ...]) -> list[dict[str, Any]]:
    return [
        {
            "field": r.field,
            "original": r.original if isinstance(r.original, str) else repr(r.original),
            "normalised": r.normalised,
            "status": r.status,
            "reason": r.reason,
        }
        for r in records
    ]
