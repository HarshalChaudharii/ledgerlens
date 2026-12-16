"""Deterministic three-way matching and exception detection (PRODUCT-SPEC §6.1-6.4).

``detect`` computes **flags and evidence only**. It never assigns a label: expected labels are
written by hand in scenario specs (EVALUATION §1, §4), and resolution belongs to M5. All money
arithmetic is exact ``Decimal``. Evidence is JSON-safe, with every ``Decimal`` serialised as its
exact string (``format(value, "f")``, e.g. the 1% limit on 42.50 is ``"0.4250"``), so it can be
stored in JSONB and parsed back to the same value.

Keys and visibility:
- Only records dated on or before ``world.as_of`` are visible. Invoices are processed in
  (``invoice_date``, ``ingest_seq``) order, so "earlier" invoices come before this one in it.
- Supplier: a unique exact ``supplier_tax_id`` match first, else a unique match on the name
  normalised as in §6.3; otherwise ``unknown_supplier`` and no rule runs.
- PO: ``po_ref`` equals ``po_number`` exactly; the current revision is the highest visible one,
  and it must belong to the resolved supplier; otherwise ``unmatched_po`` and only §6.3 runs.
- Lines: invoice line to PO line by exact ``item_code``.
- Invoice ``notes`` and GRN ``remarks`` are untrusted text and are never read here.
"""

import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import Any, Literal

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import round_money
from ledgerlens.matching.records import PriorInvoice, PurchaseOrder, Supplier, World

Scenario = Literal[
    "price_discrepancy", "quantity_discrepancy", "potential_duplicate", "missing_authorization"
]
Status = Literal["matched", "unknown_supplier", "unmatched_po"]

PRICE_TOLERANCE = Decimal("0.01")  # §6.1: 1% of the PO unit price
DUPLICATE_WINDOW_DAYS = 30  # §6.3
# Wide enough that no product of a 13-digit amount and a quantity is ever rounded.
_EXACT = Context(prec=40, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Finding:
    scenario: Scenario
    evidence: Mapping[str, Any]  # JSON-safe: computed values (Decimals as strings), record ids


@dataclass(frozen=True)
class MatchResult:
    document_id: str
    status: Status
    supplier_id: str | None
    purchase_order_id: str | None
    unmatched_items: tuple[str, ...]  # invoice item codes absent from the PO (not a scenario)
    findings: tuple[Finding, ...]

    @property
    def flags(self) -> frozenset[Scenario]:
        return frozenset(finding.scenario for finding in self.findings)


def dec(value: Decimal) -> str:
    """The exact decimal string used in evidence (never a float, never exponent notation)."""
    return format(value, "f")


def normalise_number(text: str) -> str:
    """§6.3: uppercase, then remove every non-alphanumeric character."""
    return re.sub(r"[^0-9A-Z]", "", text.upper())


def detect(invoice: Invoice, *, document_id: str, ingest_seq: int, world: World) -> MatchResult:
    """Match one invoice against ``world`` and flag the §6.1-6.4 scenarios it raises."""
    _check_identity(document_id, ingest_seq, world)
    with localcontext(_EXACT):
        supplier = _resolve_supplier(invoice, world.suppliers)
        if supplier is None:
            return MatchResult(document_id, "unknown_supplier", None, None, (), ())
        earlier = _earlier_invoices(invoice, ingest_seq, world)
        duplicate = _duplicate(invoice, supplier, earlier)
        order = _current_po(invoice.po_ref, supplier, world)
        if order is None:
            only: tuple[Finding, ...] = (duplicate,) if duplicate else ()
            return MatchResult(document_id, "unmatched_po", supplier.id, None, (), only)
        po_items = {line.item_code for line in order.lines}
        unmatched = tuple(
            dict.fromkeys(ln.item_code for ln in invoice.lines if ln.item_code not in po_items)
        )
        candidates = (
            _price(invoice, order),
            _quantity(invoice, order, earlier, world),
            duplicate,
            _authorization(order, world),
        )
        findings = tuple(finding for finding in candidates if finding is not None)
        return MatchResult(document_id, "matched", supplier.id, order.id, unmatched, findings)


def _check_identity(document_id: str, ingest_seq: int, world: World) -> None:
    for prior in world.invoices:
        if prior.id == document_id or prior.ingest_seq == ingest_seq:
            raise ValueError(
                f"invoice {document_id!r} (ingest_seq {ingest_seq}) collides with {prior.id!r}"
            )


def _resolve_supplier(invoice: Invoice, suppliers: Iterable[Supplier]) -> Supplier | None:
    suppliers = tuple(suppliers)
    if invoice.supplier_tax_id is not None:
        by_tax_id = [s for s in suppliers if s.tax_id == invoice.supplier_tax_id]
        if len(by_tax_id) == 1:
            return by_tax_id[0]
    name = normalise_number(invoice.supplier_name)
    by_name = [s for s in suppliers if normalise_number(s.name) == name]
    return by_name[0] if len(by_name) == 1 else None


def _current_po(po_ref: str, supplier: Supplier, world: World) -> PurchaseOrder | None:
    visible = [
        po
        for po in world.purchase_orders
        if po.po_number == po_ref and po.order_date <= world.as_of
    ]
    if not visible:
        return None
    current = max(visible, key=lambda po: po.revision)
    return current if current.supplier_id == supplier.id else None


def _earlier_invoices(invoice: Invoice, ingest_seq: int, world: World) -> list[PriorInvoice]:
    position = (invoice.invoice_date, ingest_seq)
    return [
        prior
        for prior in world.invoices
        if prior.invoice.invoice_date <= world.as_of
        and (prior.invoice.invoice_date, prior.ingest_seq) < position
    ]


def _price(invoice: Invoice, order: PurchaseOrder) -> Finding | None:
    """§6.1: ``|I - P| > P x 0.01``, compared exactly, per matched invoice line."""
    po_prices = {line.item_code: line.unit_price for line in order.lines}
    lines = []
    for index, line in enumerate(invoice.lines):
        if line.item_code not in po_prices:
            continue
        po_price = po_prices[line.item_code]
        difference = abs(line.unit_price - po_price)
        limit = po_price * PRICE_TOLERANCE
        if difference > limit:
            lines.append(
                {
                    "line_index": index,
                    "item_code": line.item_code,
                    "po_unit_price": dec(po_price),
                    "invoice_unit_price": dec(line.unit_price),
                    "difference": dec(difference),
                    "limit": dec(limit),
                }
            )
    if not lines:
        return None
    return Finding("price_discrepancy", {**_po_ids(order), "lines": lines})


def _quantity(
    invoice: Invoice, order: PurchaseOrder, earlier: list[PriorInvoice], world: World
) -> Finding | None:
    """§6.2: per PO line, ``billed > net_received`` with zero tolerance."""
    approved = [
        p for p in earlier if p.disposition == "approved" and p.invoice.po_ref == order.po_number
    ]
    receipts = [
        grn
        for grn in world.goods_receipts
        if grn.po_number == order.po_number and grn.received_date <= world.as_of
    ]
    lines = []
    for po_line in order.lines:
        item = po_line.item_code
        this_qty = sum(ln.qty for ln in invoice.lines if ln.item_code == item)
        if this_qty == 0:
            continue
        prior = [
            (p.id, sum(ln.qty for ln in p.invoice.lines if ln.item_code == item)) for p in approved
        ]
        prior = [(invoice_id, qty) for invoice_id, qty in prior if qty]
        grn_lines = [(grn.id, ln) for grn in receipts for ln in grn.lines if ln.item_code == item]
        received = sum(ln.qty_received for _, ln in grn_lines)
        rejected = sum(ln.qty_rejected for _, ln in grn_lines)
        billed = this_qty + sum(qty for _, qty in prior)
        net_received = received - rejected
        if billed > net_received:
            lines.append(
                {
                    "item_code": item,
                    "po_qty": po_line.qty,
                    "this_invoice_qty": this_qty,
                    "prior_approved_qty": billed - this_qty,
                    "prior_approved_invoices": [invoice_id for invoice_id, _ in prior],
                    "billed": billed,
                    "qty_received": received,
                    "qty_rejected": rejected,
                    "net_received": net_received,
                    "goods_receipts": list(dict.fromkeys(grn_id for grn_id, _ in grn_lines)),
                }
            )
    if not lines:
        return None
    return Finding("quantity_discrepancy", {**_po_ids(order), "lines": lines})


def _duplicate(invoice: Invoice, supplier: Supplier, earlier: list[PriorInvoice]) -> Finding | None:
    """§6.3 candidates: same supplier, any PO, and an equal normalised number, or an equal total
    with invoice dates at most 30 days apart. The decision-table conditions are evidence only."""
    number = normalise_number(invoice.invoice_number)
    candidates = []
    for prior in earlier:
        if prior.supplier_id != supplier.id:
            continue
        other = prior.invoice
        same_number = normalise_number(other.invoice_number) == number
        same_total = other.total == invoice.total
        days_apart = abs((invoice.invoice_date - other.invoice_date).days)
        if not (same_number or (same_total and days_apart <= DUPLICATE_WINDOW_DAYS)):
            continue
        candidates.append(
            {
                "invoice_id": prior.id,
                "disposition": prior.disposition,
                "invoice_number": other.invoice_number,
                "same_number": same_number,
                "same_total": same_total,
                "days_apart": days_apart,
                "same_po": other.po_ref == invoice.po_ref,
                "same_lines": _line_key(other) == _line_key(invoice),
                "same_service_period": other.service_period == invoice.service_period,
                "service_periods": [other.service_period, invoice.service_period],
                "totals": [dec(other.total), dec(invoice.total)],
            }
        )
    if not candidates:
        return None
    return Finding("potential_duplicate", {"candidates": candidates})


def _line_key(invoice: Invoice) -> list[tuple[str, int, Decimal]]:
    """Lines compared as a multiset of (item_code, qty, unit_price)."""
    return sorted((ln.item_code, ln.qty, ln.unit_price) for ln in invoice.lines)


def po_gross(order: PurchaseOrder) -> Decimal:
    """§5 arithmetic on the PO's lines: each net and tax rounded half up to 2 places."""
    with localcontext(_EXACT):
        nets = [round_money(line.qty * line.unit_price) for line in order.lines]
        taxes = [
            round_money(net * line.tax_rate) for net, line in zip(nets, order.lines, strict=True)
        ]
        return sum(nets, Decimal("0.00")) + sum(taxes, Decimal("0.00"))


def _authorization(order: PurchaseOrder, world: World) -> Finding | None:
    """§6.4: an exception unless some authorization of the current revision has
    ``approved_at <= as_of``, ``approved_amount >= gross`` and ``approver_limit >= gross``."""
    gross = po_gross(order)
    records = []
    for auth in world.authorizations:
        if auth.po_number != order.po_number or auth.po_revision != order.revision:
            continue
        checks = {
            "approved_by_as_of": auth.approved_at <= world.as_of,
            "amount_covers_gross": auth.approved_amount >= gross,
            "limit_covers_gross": auth.approver_limit >= gross,
        }
        if all(checks.values()):
            return None
        records.append(
            {
                "authorization_id": auth.id,
                "approved_amount": dec(auth.approved_amount),
                "approver_limit": dec(auth.approver_limit),
                "approved_at": auth.approved_at.isoformat(),
                **checks,
            }
        )
    return Finding(
        "missing_authorization",
        {**_po_ids(order), "po_gross": dec(gross), "authorizations": records},
    )


def _po_ids(order: PurchaseOrder) -> dict[str, Any]:
    return {"purchase_order_id": order.id, "po_number": order.po_number, "revision": order.revision}
