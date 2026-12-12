"""Deterministic arithmetic validation of an extracted invoice (PRODUCT-SPEC section 5).

The outcomes are exhaustive and mutually exclusive: ``invalid``, ``valid`` or ``rounding_warning``.
Recomputed values are always authoritative. An LLM never decides any of these amounts.
"""

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Any, Literal

from pydantic import ValidationError

from ledgerlens.extraction.schema import Invoice

_CONTEXT = Context(prec=40, rounding=ROUND_HALF_UP)
PAISA = Decimal("0.01")
LINE_TAX_TOLERANCE = Decimal("0.01")
TAX_TOTAL_TOLERANCE = Decimal("1.00")

Outcome = Literal["valid", "rounding_warning", "invalid"]


def round_money(value: Decimal) -> Decimal:
    """Round to 2 decimal places, half up (e.g. 1.845 -> 1.85)."""
    return value.quantize(PAISA, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class RecomputedLine:
    line_net: Decimal
    line_tax: Decimal


@dataclass(frozen=True)
class Recomputed:
    lines: tuple[RecomputedLine, ...]
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal


@dataclass(frozen=True)
class Issue:
    code: str
    message: str
    line_index: int | None = None


@dataclass(frozen=True)
class ValidationResult:
    outcome: Outcome
    issues: tuple[Issue, ...] = field(default_factory=tuple)
    recomputed: Recomputed | None = None  # None only when the schema itself failed


def recompute(invoice: Invoice) -> Recomputed:
    lines = []
    for line in invoice.lines:
        net = round_money(line.qty * line.unit_price)
        lines.append(RecomputedLine(line_net=net, line_tax=round_money(net * line.tax_rate)))
    subtotal = sum((line.line_net for line in lines), Decimal("0.00"))
    tax_total = sum((line.line_tax for line in lines), Decimal("0.00"))
    return Recomputed(
        lines=tuple(lines), subtotal=subtotal, tax_total=tax_total, total=subtotal + tax_total
    )


def validate_invoice(invoice: Invoice) -> ValidationResult:
    # A fixed, generous precision so the result never depends on the caller's Decimal context.
    # With the schema's bounds, every sum and product here is exact at 40 digits.
    with localcontext(_CONTEXT):
        return _validate(invoice)


def _validate(invoice: Invoice) -> ValidationResult:
    expected = recompute(invoice)
    invalid: list[Issue] = []
    differences: list[Issue] = []

    for index, (printed, computed) in enumerate(zip(invoice.lines, expected.lines, strict=True)):
        if printed.line_net != computed.line_net:
            invalid.append(
                Issue(
                    "line_net_mismatch",
                    f"printed {printed.line_net}, recomputed {computed.line_net}",
                    index,
                )
            )
        if printed.line_tax is not None and printed.line_tax != computed.line_tax:
            issue = Issue(
                "line_tax_mismatch",
                f"printed {printed.line_tax}, recomputed {computed.line_tax}",
                index,
            )
            if abs(printed.line_tax - computed.line_tax) > LINE_TAX_TOLERANCE:
                invalid.append(issue)
            else:
                differences.append(issue)

    if invoice.subtotal != expected.subtotal:
        invalid.append(
            Issue(
                "subtotal_mismatch",
                f"printed {invoice.subtotal}, recomputed {expected.subtotal}",
            )
        )
    if invoice.total != invoice.subtotal + invoice.tax_total:
        invalid.append(
            Issue(
                "total_inconsistent",
                f"printed total {invoice.total} != printed subtotal {invoice.subtotal}"
                f" + printed tax total {invoice.tax_total}",
            )
        )
    if invoice.tax_total != expected.tax_total:
        issue = Issue(
            "tax_total_mismatch",
            f"printed {invoice.tax_total}, recomputed {expected.tax_total}",
        )
        if abs(invoice.tax_total - expected.tax_total) > TAX_TOTAL_TOLERANCE:
            invalid.append(issue)
        else:
            differences.append(issue)
    if invoice.total != expected.total:
        differences.append(
            Issue("total_mismatch", f"printed {invoice.total}, recomputed {expected.total}")
        )

    if invalid:
        return ValidationResult("invalid", tuple(invalid + differences), expected)
    if not differences:
        return ValidationResult("valid", (), expected)
    return ValidationResult("rounding_warning", tuple(differences), expected)


def validate_raw(data: Any) -> tuple[Invoice | None, ValidationResult]:
    """Parse untrusted extractor output, then validate it. A schema failure is ``invalid``."""
    try:
        invoice = Invoice.model_validate(data)
    except ValidationError as exc:
        issues = tuple(
            Issue("schema", f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}")
            for err in exc.errors()
        )
        return None, ValidationResult("invalid", issues, None)
    return invoice, validate_invoice(invoice)
