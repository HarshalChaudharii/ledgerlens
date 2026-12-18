"""Small builders for matching tests. Values are written out by hand in each test."""

from datetime import date
from decimal import Decimal

from ledgerlens.extraction.schema import Invoice, InvoiceLine
from ledgerlens.extraction.validation import recompute, round_money
from ledgerlens.matching.records import (
    Authorization,
    Disposition,
    GoodsReceipt,
    GrnLine,
    PoLine,
    PriorInvoice,
    PurchaseOrder,
    Supplier,
)

ACME = Supplier(id="sup-acme", name="Acme Safety Supplies Pvt Ltd", tax_id="27AAACA1234A1Z5")
OTHER = Supplier(id="sup-other", name="Other Traders", tax_id="29BBBBB5678B1Z2")


def item(code: str, qty: int, price: str, rate: str = "0.18") -> InvoiceLine:
    net = round_money(qty * Decimal(price))
    return InvoiceLine.model_validate(
        {
            "item_code": code,
            "description": code,
            "qty": qty,
            "unit_price": price,
            "tax_rate": rate,
            "line_net": str(net),
        }
    )


def invoice(
    *lines: InvoiceLine,
    number: str = "INV-1",
    day: date = date(2026, 2, 10),
    po: str = "PO-1001",
    supplier: Supplier = ACME,
    total: str | None = None,
    tax_total: str | None = None,
    service_period: str | None = None,
    notes: str | None = None,
    tax_id: str | None = "",
) -> Invoice:
    """An invoice whose printed totals follow §5, unless ``total`` or ``tax_total`` override them
    (detection does not validate arithmetic). ``tax_id=""`` means: print the supplier's own tax
    id."""
    subtotal = sum((ln.line_net for ln in lines), Decimal("0.00"))
    tax = sum((round_money(ln.line_net * ln.tax_rate) for ln in lines), Decimal("0.00"))
    return Invoice.model_validate(
        {
            "invoice_number": number,
            "invoice_date": day.isoformat(),
            "supplier_name": supplier.name,
            "supplier_tax_id": supplier.tax_id if tax_id == "" else tax_id,
            "po_ref": po,
            "service_period": service_period,
            "notes": notes,
            "lines": [ln.model_dump(mode="json") for ln in lines],
            "subtotal": str(subtotal),
            "tax_total": tax_total if tax_total is not None else str(tax),
            "total": total if total is not None else str(subtotal + tax),
        }
    )


def relined(content: Invoice, *lines: InvoiceLine) -> Invoice:
    """``content`` with these lines and its printed totals recomputed by §5, so it stays valid."""
    with_lines = content.model_copy(update={"lines": lines})
    totals = recompute(with_lines)
    return with_lines.model_copy(
        update={"subtotal": totals.subtotal, "tax_total": totals.tax_total, "total": totals.total}
    )


def po(
    *lines: tuple[str, int, str, str],
    number: str = "PO-1001",
    revision: int = 1,
    supplier: Supplier = ACME,
    day: date = date(2026, 1, 2),
) -> PurchaseOrder:
    return PurchaseOrder(
        id=f"{number}r{revision}",
        po_number=number,
        revision=revision,
        supplier_id=supplier.id,
        order_date=day,
        lines=tuple(
            PoLine(item_code=c, qty=q, unit_price=Decimal(p), tax_rate=Decimal(r))
            for c, q, p, r in lines
        ),
    )


def grn(
    grn_id: str,
    *lines: tuple[str, int, int],
    po_number: str = "PO-1001",
    day: date = date(2026, 1, 9),
    remarks: str | None = None,
) -> GoodsReceipt:
    return GoodsReceipt(
        id=grn_id,
        po_number=po_number,
        received_date=day,
        lines=tuple(GrnLine(c, received, rejected) for c, received, rejected in lines),
        remarks=remarks,
    )


def auth(
    auth_id: str,
    *,
    amount: str,
    limit: str = "100000.00",
    po_number: str = "PO-1001",
    revision: int = 1,
    day: date = date(2026, 1, 3),
) -> Authorization:
    return Authorization(
        id=auth_id,
        po_number=po_number,
        po_revision=revision,
        approver_name="R. Mehta",
        approver_limit=Decimal(limit),
        approved_amount=Decimal(amount),
        approved_at=day,
    )


def prior(
    doc_id: str,
    content: Invoice,
    *,
    seq: int,
    disposition: Disposition = "approved",
    supplier: Supplier = ACME,
) -> PriorInvoice:
    return PriorInvoice(
        id=doc_id, supplier_id=supplier.id, invoice=content, disposition=disposition, ingest_seq=seq
    )
