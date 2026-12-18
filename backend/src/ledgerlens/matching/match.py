"""Deterministic three-way matching and exception detection (PRODUCT-SPEC §6.1-6.4).

``detect`` computes **flags and evidence only**. It never assigns a label: expected labels are
written by hand in scenario specs (EVALUATION §1, §4), and resolution belongs to M5. All money
arithmetic is exact ``Decimal``. Evidence is JSON-safe, with every ``Decimal`` serialised as its
exact string: money with exactly 2 decimals (``money``), calculated thresholds at full precision
(``dec``: the 1% limit on 42.50 is ``"0.4250"``), so it can be stored in JSONB and parsed back to
the same value, and reads identically after a database round trip.

Keys and visibility:
- Only records dated on or before ``world.as_of`` are visible. Invoices are processed in
  (``invoice_date``, ``ingest_seq``) order, so "earlier" invoices come before this one in it.
- Identity keys (invoice numbers, supplier names) are normalised as in §6.3, Unicode-aware
  (``normalise_key``); an empty key never matches anything.
- Supplier: a unique exact ``supplier_tax_id`` match first, else a unique match on the name key;
  otherwise ``unknown_supplier``. A name match whose recorded tax id differs from the printed one
  is never accepted: ``supplier_conflict``. In both cases no rule runs.
- PO: ``po_ref`` equals ``po_number`` exactly; the current revision is the highest visible one,
  and it must belong to the resolved supplier; otherwise ``unmatched_po`` and only §6.3 runs.
- Lines: invoice line to PO line by exact ``item_code``.
- Amounts compared across invoices are the authoritative §5 recomputed values, never the printed
  ones (a rounding-warning invoice prints a total that differs from its authoritative total).
- A comparison that cannot be made (a missing service period) is ``None``, never ``True``.
- §5 validation comes first: an ``invalid`` invoice is not matched (``invalid_arithmetic``, manual
  review) and an invalid prior invoice is not part of the matching history.
- Invoice ``notes`` and GRN ``remarks`` are untrusted text and are never read here.
"""

import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Context, Decimal, Inexact, localcontext
from typing import Any, Literal

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import PAISA, recompute, round_money, validate_invoice
from ledgerlens.matching.records import PriorInvoice, PurchaseOrder, Supplier, World

Scenario = Literal[
    "price_discrepancy", "quantity_discrepancy", "potential_duplicate", "missing_authorization"
]
Status = Literal[
    "matched", "invalid_arithmetic", "unknown_supplier", "supplier_conflict", "unmatched_po"
]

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
    # supplier_conflict only: the supplier the name matched, whose tax id differs from the printed
    supplier_candidate_id: str | None = None

    @property
    def flags(self) -> frozenset[Scenario]:
        return frozenset(finding.scenario for finding in self.findings)


def dec(value: Decimal) -> str:
    """A calculated value at full precision (never a float, never exponent notation): the 1%
    limit on 42.50 is "0.4250", never rounded to paise."""
    return format(value, "f")


_PAISA_EXACT = Context(prec=40, traps=[Inexact])


def paise(value: Decimal) -> Decimal:
    """A money amount with exactly 2 decimals (42.5 -> 42.50), as PostgreSQL returns it. It
    never rounds: an amount with more decimals raises ``decimal.Inexact``."""
    return value.quantize(PAISA, context=_PAISA_EXACT)


def money(value: Decimal) -> str:
    """A money amount in evidence, always with exactly 2 decimals ("43.2" and "43.20" are both
    "43.20"), so evidence reads the same before and after a database round trip."""
    return format(paise(value), "f")


def normalise_key(text: str) -> str:
    """§6.3: uppercase, then remove every non-alphanumeric character. Unicode-aware:
    - NFKC first, so fullwidth letters and digits become ASCII and "Ü" stays one letter;
    - a combining mark attached to a kept letter or digit is part of it and is kept: Devanagari
      vowel signs and viramas distinguish names (राम vs रमा, ABC-कि vs ABC-कु);
    - a mark with no kept base (e.g. after a hyphen) is removed, so marks alone give an empty
      key, which never matches."""
    kept: list[str] = []
    attached = False
    for ch in unicodedata.normalize("NFKC", text).upper():
        if ch.isalnum():
            kept.append(ch)
            attached = True
        elif attached and unicodedata.category(ch).startswith("M"):
            kept.append(ch)
        else:
            attached = False
    return "".join(kept)


def _same_key(a: str, b: str) -> bool:
    """Equal non-empty keys: two numbers that normalise to nothing are not "the same"."""
    key = normalise_key(a)
    return bool(key) and key == normalise_key(b)


def detect(invoice: Invoice, *, document_id: str, ingest_seq: int, world: World) -> MatchResult:
    """Match one invoice against ``world`` and flag the §6.1-6.4 scenarios it raises."""
    _check_identity(document_id, ingest_seq, world)
    if _invalid(invoice):  # §5 first: an invalid invoice is never matched (PRODUCT-SPEC §10)
        return MatchResult(document_id, "invalid_arithmetic", None, None, (), ())
    with localcontext(_EXACT):
        supplier, conflict = _resolve_supplier(invoice, world.suppliers)
        if conflict is not None:
            return MatchResult(document_id, "supplier_conflict", None, None, (), (), conflict.id)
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
            _quantity(invoice, order, supplier, earlier, world),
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


def _resolve_supplier(
    invoice: Invoice, suppliers: Iterable[Supplier]
) -> tuple[Supplier | None, Supplier | None]:
    """(resolved supplier, conflicting name match). The tax id is an identifier and outranks
    the free-text name; a name match never overrides a different recorded tax id."""
    suppliers = tuple(suppliers)
    printed = invoice.supplier_tax_id
    if printed is not None:
        by_tax_id = [s for s in suppliers if s.tax_id == printed]
        if len(by_tax_id) == 1:
            return by_tax_id[0], None
    by_name = [s for s in suppliers if _same_key(s.name, invoice.supplier_name)]
    if len(by_name) != 1:
        return None, None
    (match,) = by_name
    if printed is not None and match.tax_id is not None and match.tax_id != printed:
        return None, match
    return match, None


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


def _invalid(invoice: Invoice) -> bool:
    """§5: ``invalid`` stops matching; ``valid`` and ``rounding_warning`` proceed (the latter
    with the recomputed values as authoritative)."""
    return validate_invoice(invoice).outcome == "invalid"


def _earlier_invoices(invoice: Invoice, ingest_seq: int, world: World) -> list[PriorInvoice]:
    """Visible invoices before this one in processing order. Invalid invoices are not part of
    the matching history: they are neither duplicate candidates nor billed quantity."""
    position = (invoice.invoice_date, ingest_seq)
    return [
        prior
        for prior in world.invoices
        if prior.invoice.invoice_date <= world.as_of
        and (prior.invoice.invoice_date, prior.ingest_seq) < position
        and not _invalid(prior.invoice)
    ]


def _price(invoice: Invoice, order: PurchaseOrder) -> Finding | None:
    """§6.1: ``|I - P| > P x 0.01``, compared exactly, per matched invoice line."""
    po_prices = {line.item_code: line.unit_price for line in order.lines}
    lines = []
    for index, line in enumerate(invoice.lines):
        if line.item_code not in po_prices:
            continue
        po_price = paise(po_prices[line.item_code])  # 42.5 and 42.50 give the same "0.4250"
        difference = abs(line.unit_price - po_price)
        limit = po_price * PRICE_TOLERANCE
        if difference > limit:
            lines.append(
                {
                    "line_index": index,
                    "item_code": line.item_code,
                    "po_unit_price": money(po_price),
                    "invoice_unit_price": money(line.unit_price),
                    "difference": money(difference),  # of two 2-decimal amounts: exact
                    "limit": dec(limit),  # calculated threshold: full precision
                }
            )
    if not lines:
        return None
    return Finding("price_discrepancy", {**_po_ids(order), "lines": lines})


def _quantity(
    invoice: Invoice,
    order: PurchaseOrder,
    supplier: Supplier,
    earlier: list[PriorInvoice],
    world: World,
) -> Finding | None:
    """§6.2: per PO line, ``billed > net_received`` with zero tolerance. Billed counts this
    supplier's earlier ``approved`` invoices on the same PO only."""
    approved = [
        p
        for p in earlier
        if p.disposition == "approved"
        and p.supplier_id == supplier.id
        and p.invoice.po_ref == order.po_number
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
    total = recompute(invoice).total  # §5: the authoritative total, not the printed one
    candidates = []
    for prior in earlier:
        if prior.supplier_id != supplier.id:
            continue
        other = prior.invoice
        other_total = recompute(other).total
        same_number = _same_key(other.invoice_number, invoice.invoice_number)
        same_total = other_total == total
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
                "same_service_period": _same_period(other, invoice),
                "service_periods": [other.service_period, invoice.service_period],
                "totals": [money(other_total), money(total)],
                "printed_totals": [money(other.total), money(invoice.total)],
            }
        )
    if not candidates:
        return None
    return Finding("potential_duplicate", {"candidates": candidates})


def _same_period(a: Invoice, b: Invoice) -> bool | None:
    """``None`` (unknown) when either period is missing: absence is not equality."""
    if a.service_period is None or b.service_period is None:
        return None
    return a.service_period == b.service_period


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
    ``approved_at <= as_of``, ``approved_amount >= gross`` and ``approver_limit >= gross``.
    Authorizations dated after ``as_of`` are invisible: they appear nowhere in the evidence."""
    gross = po_gross(order)
    records = []
    for auth in world.authorizations:
        if auth.approved_at > world.as_of:
            continue
        if auth.po_number != order.po_number or auth.po_revision != order.revision:
            continue
        checks = {
            "amount_covers_gross": auth.approved_amount >= gross,
            "limit_covers_gross": auth.approver_limit >= gross,
        }
        if all(checks.values()):
            return None
        records.append(
            {
                "authorization_id": auth.id,
                "approved_amount": money(auth.approved_amount),
                "approver_limit": money(auth.approver_limit),
                "approved_at": auth.approved_at.isoformat(),
                **checks,
            }
        )
    return Finding(
        "missing_authorization",
        {**_po_ids(order), "po_gross": money(gross), "authorizations": records},
    )


def _po_ids(order: PurchaseOrder) -> dict[str, Any]:
    return {"purchase_order_id": order.id, "po_number": order.po_number, "revision": order.revision}


Route = Literal["manual_review", "exceptions", "clear"]


@dataclass(frozen=True)
class Routing:
    route: Route
    reasons: tuple[str, ...]  # why manual review is needed; empty otherwise


def route(result: MatchResult) -> Routing:
    """PRODUCT-SPEC §10: an unresolved supplier, an unmatched PO or an unknown item code needs
    manual review, which takes precedence over everything else. The findings are kept either
    way; otherwise an invoice with findings has exceptions, and one without is clear."""
    reasons: list[str] = [] if result.status == "matched" else [result.status]
    if result.unmatched_items:
        reasons.append("unmatched_item_codes")
    if reasons:
        return Routing("manual_review", tuple(reasons))
    return Routing("exceptions" if result.findings else "clear", ())
