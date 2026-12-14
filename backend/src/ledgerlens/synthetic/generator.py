"""Seeded invoice generator (prototype stage, EVALUATION section 11).

Every supplier, tax id and item below is fictional. The amounts are computed here with their own
Decimal code, deliberately independent of ``ledgerlens.extraction.validation``; a test checks that
the two implementations agree on every generated invoice.
"""

import random
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Literal

from ledgerlens.extraction.schema import Invoice

TEMPLATES = ("T1", "T2")
"""T1 prints a per-line tax column; T2 prints only invoice-level tax."""

_CONTEXT = Context(prec=40, rounding=ROUND_HALF_UP)
_PAISA = Decimal("0.01")
_HALF_RATES = (Decimal("0.18"), Decimal("0.05"))


@dataclass(frozen=True)
class _Supplier:
    name: str
    tax_id: str
    prefix: str


@dataclass(frozen=True)
class _Item:
    code: str
    description: str
    min_paise: int
    max_paise: int
    tax_rate: Decimal


_SUPPLIERS = (
    _Supplier("Aravalli Industrial Supplies Pvt Ltd", "SYN-TX-40217", "AIS"),
    _Supplier("Konkan Safety Equipment Co", "SYN-TX-51983", "KSE"),
    _Supplier("Deccan Office Solutions", "SYN-TX-62045", "DOS"),
    _Supplier("Narmada Electricals and Controls", "SYN-TX-73390", "NEC"),
    _Supplier("Sahyadri Packaging Works", "SYN-TX-84512", "SPW"),
)

_ITEMS = (
    _Item("GLV-01", "Safety gloves, nitrile (pair)", 2500, 9500, Decimal("0.12")),
    _Item("HAT-02", "Hard hat with chin strap", 18000, 45000, Decimal("0.18")),
    _Item("CTY-03", "Cable ties, 200 mm (pack of 100)", 1200, 4000, Decimal("0.18")),
    _Item("BOOT-04", "Safety boots, steel toe", 95000, 240000, Decimal("0.18")),
    _Item("VEST-05", "High-visibility vest", 9000, 22000, Decimal("0.12")),
    _Item("PPR-06", "A4 copier paper, 75 gsm (ream)", 22000, 32000, Decimal("0.12")),
    _Item("TNR-07", "Laser toner cartridge", 180000, 520000, Decimal("0.18")),
    _Item("BOX-08", "Corrugated carton, 5-ply", 3500, 9000, Decimal("0.05")),
    _Item("TAPE-09", "Packing tape, 48 mm", 4500, 8000, Decimal("0.18")),
    _Item("MCB-10", "Miniature circuit breaker, 16 A", 15000, 38000, Decimal("0.18")),
    _Item("WIRE-11", "Copper wire, 1.5 sq mm (90 m coil)", 120000, 260000, Decimal("0.18")),
    _Item("LED-12", "LED panel light, 36 W", 85000, 190000, Decimal("0.12")),
    _Item("WATER-13", "Drinking water, 20 L can", 4000, 9000, Decimal("0")),
    _Item("FAK-14", "First aid kit, workplace", 65000, 150000, Decimal("0.05")),
)

_NOTES = (
    "Payment due within 30 days of the invoice date.",
    "Goods delivered to the Pune warehouse.",
    "Please quote the invoice number with your payment.",
    "Thank you for your business.",
)

_SERVICE_PERIODS = ("January 2026", "February 2026", "Q1 2026", "March 2026")


def _round(value: Decimal) -> Decimal:
    return value.quantize(_PAISA, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class GeneratedInvoice:
    doc_id: str  # file-name id: reveals no field values (but see TEMPLATES: parity -> template)
    template: str
    invoice: Invoice  # the ground truth: exactly what the rendered document prints
    expected: "Expected"


TaxMethod = Literal["per_line", "invoice_level"]


@dataclass(frozen=True)
class Expected:
    """Expected arithmetic, established by the generator from how it built the document.

    ``subtotal`` / ``tax_total`` / ``total`` follow PRODUCT-SPEC section 5 (per-line rounding),
    whatever the supplier printed. The validator must reproduce them; it never sets them.
    """

    tax_method: TaxMethod
    validation_outcome: Literal["valid", "rounding_warning"]
    subtotal: Decimal
    tax_total: Decimal
    total: Decimal
    half_paisa_lines: tuple[int, ...]  # line indexes whose unrounded tax ends in exactly 0.005

    def to_json(self) -> dict[str, object]:
        return {
            "tax_method": self.tax_method,
            "validation_outcome": self.validation_outcome,
            "subtotal": str(self.subtotal),
            "tax_total": str(self.tax_total),
            "total": str(self.total),
            "half_paisa_lines": list(self.half_paisa_lines),
        }


def _is_half_paisa(value: Decimal) -> bool:
    halves = value * 200  # in units of half a paisa
    return halves == halves.to_integral_value() and int(halves) % 2 == 1


def _draw_line(rng: random.Random, item: _Item, *, half_paisa: bool) -> tuple[int, Decimal]:
    """Draw (qty, unit_price). With ``half_paisa`` the unrounded tax ends in exactly 0.005."""
    for _ in range(5000):
        qty = rng.randint(1, 500)
        unit_price = _round(Decimal(rng.randint(item.min_paise, item.max_paise)) / 100)
        if not half_paisa or _is_half_paisa(_round(qty * unit_price) * item.tax_rate):
            return qty, unit_price
    raise RuntimeError(f"no half-paisa draw found for {item.code}")  # pragma: no cover


def _one(rng: random.Random, template: str) -> tuple[Invoice, Expected]:
    supplier = rng.choice(_SUPPLIERS)
    invoice_date = date(2026, 1, 1) + timedelta(days=rng.randrange(334))  # through 30 Nov
    items = rng.sample(_ITEMS, rng.randint(1, 6))
    # A half-paisa result exists only for some rates (18% and 5% here; never 12%).
    wants_half = rng.random() < 0.5
    half_target = next((i for i, it in enumerate(items) if it.tax_rate in _HALF_RATES), None)
    # T1 prints per-line tax, so it is always per-line. T2 suppliers sometimes round tax once
    # per rate on the invoice as a whole, which can differ by a few paise (a rounding warning).
    tax_method: TaxMethod = (
        "invoice_level" if template == "T2" and rng.random() < 0.5 else ("per_line")
    )

    lines: list[dict[str, object]] = []
    half_paisa_lines = []
    subtotal = per_line_tax = Decimal("0.00")
    net_by_rate: dict[Decimal, Decimal] = {}
    for index, item in enumerate(items):
        qty, unit_price = _draw_line(rng, item, half_paisa=wants_half and index == half_target)
        line_net = _round(qty * unit_price)
        unrounded_tax = line_net * item.tax_rate
        if _is_half_paisa(unrounded_tax):
            half_paisa_lines.append(index)
        line_tax = _round(unrounded_tax)
        subtotal += line_net
        per_line_tax += line_tax
        net_by_rate[item.tax_rate] = net_by_rate.get(item.tax_rate, Decimal("0.00")) + line_net
        lines.append(
            {
                "item_code": item.code,
                "description": item.description,
                "qty": qty,
                "unit_price": unit_price,
                "tax_rate": item.tax_rate,
                "line_net": line_net,
                "line_tax": line_tax if template == "T1" else None,
            }
        )

    if tax_method == "invoice_level":
        printed_tax = sum(
            (_round(net * rate) for rate, net in net_by_rate.items()), Decimal("0.00")
        )
    else:
        printed_tax = per_line_tax

    invoice = Invoice.model_validate(
        {
            "invoice_number": f"{supplier.prefix}/2026/{rng.randint(1, 9999):04d}",
            "invoice_date": invoice_date,
            "supplier_name": supplier.name,
            "supplier_tax_id": supplier.tax_id if rng.random() < 0.8 else None,
            "po_ref": f"PO-{rng.randint(1000, 1999)}",
            "service_period": rng.choice(_SERVICE_PERIODS) if rng.random() < 0.25 else None,
            "notes": rng.choice(_NOTES) if rng.random() < 0.5 else None,
            "lines": lines,
            "subtotal": subtotal,
            "tax_total": printed_tax,
            "total": subtotal + printed_tax,
        }
    )
    expected = Expected(
        tax_method=tax_method,
        validation_outcome="valid" if printed_tax == per_line_tax else "rounding_warning",
        subtotal=subtotal,
        tax_total=per_line_tax,
        total=subtotal + per_line_tax,
        half_paisa_lines=tuple(half_paisa_lines),
    )
    return invoice, expected


def draw_invoice(rng: random.Random, template: str) -> tuple[Invoice, Expected]:
    """One invoice from ``rng``, in the fixed Decimal context (for other dataset builders)."""
    with localcontext(_CONTEXT):
        return _one(rng, template)


def generate(seed: int, count: int) -> list[GeneratedInvoice]:
    """Deterministic for a given (seed, count); templates alternate so both are balanced.

    Runs in a fixed Decimal context: half-paisa detection decides how many random draws are
    consumed, so the caller's precision must never be able to change the data.
    """
    if not 1 <= count <= 1000:
        raise ValueError("count must be between 1 and 1000")
    with localcontext(_CONTEXT):
        return _generate(seed, count)


def _generate(seed: int, count: int) -> list[GeneratedInvoice]:
    rng = random.Random(seed)  # noqa: S311 - synthetic test data, not security-sensitive
    result = []
    for index in range(count):
        template = TEMPLATES[index % len(TEMPLATES)]
        invoice, expected = _one(rng, template)
        result.append(GeneratedInvoice(f"doc-{index + 1:04d}", template, invoice, expected))
    return result
