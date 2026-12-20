"""Database <-> matching (M3 step 4). The only matching module that imports SQLAlchemy.

It translates rows into the pure records of ``ledgerlens.matching.records``, runs ``detect`` and
``route``, and stores the outcome. It decides nothing itself: visibility, matching and routing
all live in ``match.py``. Record ids in evidence are the database ids, as strings.

- The printed supplier name and tax id are stored as extracted and never overwritten; matching
  only sets the resolved ``supplier_id``.
- Prior invoices whose supplier is unresolved are not part of the world: they can be neither a
  duplicate candidate of a resolved supplier nor billed quantity (only ``approved`` counts, and
  an approved invoice is always resolved).
- ``ingest_and_match`` stores the invoice, its outcome and its exceptions in one transaction.
- An arithmetically invalid invoice (§5) is not matched: ``detect`` returns
  ``invalid_arithmetic``, it routes to manual review, and it stays unresolved and out of history.
- **Workspaces (M7, ADR-0012).** Every read and write is scoped to one workspace: ``load_world``
  sees only that workspace's records, and an invoice is matched against its own workspace only.
  The database enforces the same boundary with composite foreign keys.
"""

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.extraction.schema import Invoice
from ledgerlens.matching.match import MatchResult, Routing, detect, route
from ledgerlens.matching.records import (
    Authorization,
    Disposition,
    GoodsReceipt,
    GrnLine,
    PoLine,
    PriorInvoice,
    PurchaseOrder,
    Supplier,
    World,
)


def invoice_content(row: models.Invoice) -> Invoice:
    """The invoice as printed, rebuilt from its row and validated by the extraction schema."""
    return Invoice.model_validate(
        {
            "invoice_number": row.invoice_number,
            "invoice_date": row.invoice_date,
            "supplier_name": row.supplier_name,
            "supplier_tax_id": row.supplier_tax_id,
            "po_ref": row.po_ref,
            "service_period": row.service_period,
            "notes": row.notes,
            "lines": [
                {
                    "item_code": line.item_code,
                    "description": line.description,
                    "qty": line.qty,
                    "unit_price": line.unit_price,
                    "tax_rate": line.tax_rate,
                    "line_net": line.line_net,
                    "line_tax": line.line_tax,
                }
                for line in row.lines
            ],
            "subtotal": row.subtotal,
            "tax_total": row.tax_total,
            "total": row.total,
        }
    )


def load_world(
    session: Session, *, workspace_id: int, as_of: date, exclude_invoice_id: int | None = None
) -> World:
    """Every record of one workspace, in id order. ``detect`` applies ``as_of`` visibility."""
    orders = session.scalars(
        select(models.PurchaseOrder)
        .where(models.PurchaseOrder.workspace_id == workspace_id)
        .order_by(models.PurchaseOrder.id)
    )
    authorizations = session.execute(
        select(models.PoAuthorization, models.PurchaseOrder)
        .join(models.PurchaseOrder)
        .where(models.PurchaseOrder.workspace_id == workspace_id)
        .order_by(models.PoAuthorization.id)
    )
    receipts = session.scalars(
        select(models.GoodsReceipt)
        .where(models.GoodsReceipt.workspace_id == workspace_id)
        .order_by(models.GoodsReceipt.id)
    )
    invoices_query = (
        select(models.Invoice)
        .where(models.Invoice.workspace_id == workspace_id)
        .where(models.Invoice.supplier_id.is_not(None))
        .order_by(models.Invoice.id)
    )
    if exclude_invoice_id is not None:
        invoices_query = invoices_query.where(models.Invoice.id != exclude_invoice_id)
    invoices = session.scalars(invoices_query)
    return World(
        as_of=as_of,
        suppliers=tuple(
            Supplier(id=str(s.id), name=s.name, tax_id=s.tax_id)
            for s in session.scalars(
                select(models.Supplier)
                .where(models.Supplier.workspace_id == workspace_id)
                .order_by(models.Supplier.id)
            )
        ),
        purchase_orders=tuple(
            PurchaseOrder(
                id=str(po.id),
                po_number=po.po_number,
                revision=po.revision,
                supplier_id=str(po.supplier_id),
                order_date=po.order_date,
                lines=tuple(
                    PoLine(
                        item_code=line.item_code,
                        qty=line.qty,
                        unit_price=line.unit_price,
                        tax_rate=line.tax_rate,
                        description=line.description,
                        contract_id=line.contract_id,
                    )
                    for line in po.lines
                ),
            )
            for po in orders
        ),
        authorizations=tuple(
            Authorization(
                id=str(auth.id),
                po_number=po.po_number,
                po_revision=po.revision,
                approver_name=auth.approver_name,
                approver_limit=auth.approver_limit,
                approved_amount=auth.approved_amount,
                approved_at=auth.approved_at,
            )
            for auth, po in authorizations
        ),
        goods_receipts=tuple(
            GoodsReceipt(
                id=str(grn.id),
                po_number=grn.po_number,
                received_date=grn.received_date,
                lines=tuple(
                    GrnLine(line.item_code, line.qty_received, line.qty_rejected)
                    for line in grn.lines
                ),
                remarks=grn.remarks,
            )
            for grn in receipts
        ),
        invoices=tuple(
            PriorInvoice(
                id=str(row.id),
                supplier_id=str(row.supplier_id),
                invoice=invoice_content(row),
                disposition=_disposition(row.disposition),
                ingest_seq=row.ingest_seq,
            )
            for row in invoices
        ),
    )


_DISPOSITIONS: dict[str, Disposition] = {
    "approved": "approved",
    "rejected_duplicate": "rejected_duplicate",
    "pending": "pending",
}


def _disposition(value: str) -> Disposition:
    return _DISPOSITIONS[value]  # the CHECK constraint allows no other value


def ingest(
    session: Session,
    content: Invoice,
    *,
    workspace_id: int,
    source_document_id: str,
    ingest_seq: int,
) -> models.Invoice:
    """Store an extracted invoice as ``pending`` and unresolved, exactly as printed."""
    row = models.Invoice(
        workspace_id=workspace_id,
        invoice_number=content.invoice_number,
        supplier_name=content.supplier_name,
        supplier_tax_id=content.supplier_tax_id,
        supplier_id=None,
        po_ref=content.po_ref,
        invoice_date=content.invoice_date,
        service_period=content.service_period,
        subtotal=content.subtotal,
        tax_total=content.tax_total,
        total=content.total,
        notes=content.notes,
        source_document_id=source_document_id,
        disposition="pending",
        ingest_seq=ingest_seq,
        lines=[
            models.InvoiceLine(
                item_code=line.item_code,
                description=line.description,
                qty=line.qty,
                unit_price=line.unit_price,
                tax_rate=line.tax_rate,
                line_net=line.line_net,
                line_tax=line.line_tax,
            )
            for line in content.lines
        ],
    )
    session.add(row)
    session.flush()
    return row


def match_and_save(
    session: Session, invoice_id: int, *, as_of: date
) -> tuple[MatchResult, Routing]:
    """Match a stored invoice and store its outcome and exceptions in the current transaction.

    The invoice is loaded through ``session`` itself, so it does not matter which session
    ingested it. Only a ``pending`` invoice without an outcome is eligible: an approved or
    rejected invoice is part of the history, never re-matched, and a second outcome is refused.
    The resolved supplier is always written, ``NULL`` included, so an unresolved outcome never
    keeps a stale supplier."""
    row = session.get_one(models.Invoice, invoice_id)
    if row.disposition != "pending":
        raise ValueError(f"invoice {row.id} is {row.disposition}, not pending: not matched")
    if session.get(models.MatchOutcome, row.id) is not None:
        raise ValueError(f"invoice {row.id} already has a match outcome")
    world = load_world(
        session, workspace_id=row.workspace_id, as_of=as_of, exclude_invoice_id=row.id
    )
    result = detect(
        invoice_content(row), document_id=str(row.id), ingest_seq=row.ingest_seq, world=world
    )
    routing = route(result)
    row.supplier_id = _int(result.supplier_id)
    session.add(
        models.MatchOutcome(
            invoice_id=row.id,
            workspace_id=row.workspace_id,
            status=result.status,
            route=routing.route,
            reasons=list(routing.reasons),
            unmatched_items=list(result.unmatched_items),
            purchase_order_id=_int(result.purchase_order_id),
            supplier_candidate_id=_int(result.supplier_candidate_id),
        )
    )
    session.add_all(  # kept whatever the route, including manual review
        models.ExceptionRecord(invoice_id=row.id, scenario=f.scenario, evidence=dict(f.evidence))
        for f in result.findings
    )
    session.flush()
    return result, routing


def ingest_and_match(
    session: Session,
    content: Invoice,
    *,
    workspace_id: int,
    source_document_id: str,
    ingest_seq: int,
    as_of: date,
) -> tuple[models.Invoice, MatchResult, Routing]:
    """Store the invoice, its outcome and its exceptions atomically: all of them or none."""
    with session.begin():
        row = ingest(
            session,
            content,
            workspace_id=workspace_id,
            source_document_id=source_document_id,
            ingest_seq=ingest_seq,
        )
        result, routing = match_and_save(session, row.id, as_of=as_of)
    return row, result, routing


def persist_world(session: Session, world: World, *, workspace_id: int) -> dict[str, str]:
    """Write an in-memory ``World`` into one workspace, in the caller's transaction.

    Prior invoices are stored resolved, with their disposition and no match outcome (they are
    history, not subjects). Returns each record id mapped to its database id, as a string.
    Contract versions are not part of a ``World`` and are not written here."""
    ids: dict[str, str] = {}
    orders: dict[tuple[str, int], models.PurchaseOrder] = {}

    def add(record_id: str, row: Any) -> Any:
        session.add(row)
        session.flush()
        ids[record_id] = str(row.id)
        return row

    for s in world.suppliers:
        add(s.id, models.Supplier(workspace_id=workspace_id, name=s.name, tax_id=s.tax_id))
    for po in world.purchase_orders:
        lines = [
            models.PoLine(
                item_code=ln.item_code,
                description=ln.description,
                qty=ln.qty,
                unit_price=ln.unit_price,
                tax_rate=ln.tax_rate,
                contract_id=ln.contract_id,
            )
            for ln in po.lines
        ]
        row = models.PurchaseOrder(
            workspace_id=workspace_id,
            po_number=po.po_number,
            revision=po.revision,
            supplier_id=int(ids[po.supplier_id]),
            order_date=po.order_date,
            lines=lines,
        )
        orders[(po.po_number, po.revision)] = add(po.id, row)
    for a in world.authorizations:
        approval = models.PoAuthorization(
            purchase_order_id=orders[(a.po_number, a.po_revision)].id,
            approver_name=a.approver_name,
            approver_limit=a.approver_limit,
            approved_amount=a.approved_amount,
            approved_at=a.approved_at,
        )
        add(a.id, approval)
    for g in world.goods_receipts:
        receipt = models.GoodsReceipt(
            workspace_id=workspace_id,
            grn_number=g.id,
            po_number=g.po_number,
            received_date=g.received_date,
            remarks=g.remarks,
            lines=[
                models.GrnLine(
                    item_code=ln.item_code,
                    qty_received=ln.qty_received,
                    qty_rejected=ln.qty_rejected,
                )
                for ln in g.lines
            ],
        )
        add(g.id, receipt)
    for p in world.invoices:
        stored = ingest(
            session,
            p.invoice,
            workspace_id=workspace_id,
            source_document_id=p.id,
            ingest_seq=p.ingest_seq,
        )
        stored.supplier_id = int(ids[p.supplier_id])
        stored.disposition = p.disposition
        session.flush()
        ids[p.id] = str(stored.id)
    return ids


def _int(value: str | None) -> int | None:
    return None if value is None else int(value)
