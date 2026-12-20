"""Invoice history, invoice detail and the three-way comparison (M7.2, M7-PLAN §2-§3).

Read-only. Nothing here matches, routes or decides anything:
- the route, the status and every exception are the **stored** outcome of
  ``matching.repository.match_and_save`` (never re-run here, since a later invoice can change
  what "earlier" means for a re-run);
- the comparison places the invoice, its matched PO revision and the goods receipts visible on
  the workspace's matching date side by side. Its differences are exact ``Decimal`` arithmetic
  for display, computed with the matching module's own rules (``PRICE_TOLERANCE``, ``paise``),
  and its flags are the stored exceptions. A test checks that the two agree on every
  dev-matching-v2 scenario.
"""

from collections import defaultdict
from collections.abc import Iterable, Sequence
from datetime import date
from decimal import Decimal, localcontext
from typing import Annotated, Any, cast

from fastapi import APIRouter, Path, Query
from pydantic import TypeAdapter
from sqlalchemy import exists, select
from sqlalchemy.orm import Session, selectinload

from ledgerlens.api import schemas
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.views import SessionDep
from ledgerlens.db import models
from ledgerlens.demo.serialise import validation_json
from ledgerlens.extraction.validation import validate_invoice
from ledgerlens.matching.match import PRICE_TOLERANCE, dec, money, paise
from ledgerlens.matching.repository import invoice_content

router = APIRouter(tags=["invoices"])

PAGE_SIZE = 50
MAX_PAGE_SIZE = 200
MAX_ID = 2**31 - 1  # PostgreSQL INTEGER, including the continuation cursor
RowId = Annotated[int, Path(ge=1, le=MAX_ID)]
_EXCEPTION = TypeAdapter[schemas.ExceptionOut](schemas.ExceptionOut)


def _snapshot(session: Session) -> None:
    """Keep the invoice and its related rows consistent across all reads. A concurrent
    workspace delete can commit during this request without tearing down half the view."""
    session.connection(execution_options={"isolation_level": "REPEATABLE READ"})


def _text(value: Decimal) -> str:
    return format(value, "f")


@router.get(
    "/workspaces/{workspace_id}/invoices",
    operation_id="listInvoices",
    responses=responses("not_found"),
)
def list_invoices(
    workspace_id: RowId,
    session: SessionDep,
    route: schemas.Route | None = None,
    scenario: schemas.Scenario | None = None,
    cursor: Annotated[
        int | None, Query(ge=1, le=MAX_ID, description="next_cursor of the previous page")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE_SIZE)] = PAGE_SIZE,
) -> schemas.InvoicePage:
    """The workspace's invoices, newest first: the case's history and the accepted ones.
    ``route`` and ``scenario`` filter on the stored match outcome, so they only ever return
    accepted invoices."""
    _snapshot(session)
    workspace = session.get(models.Workspace, workspace_id)
    if workspace is None:
        raise ApiProblem("not_found", f"workspace {workspace_id} does not exist")
    query = select(models.Invoice).where(models.Invoice.workspace_id == workspace_id)
    if route is not None or scenario is not None:
        # Migrated rows can have stored outcomes but no acceptance in this demo.
        query = query.where(exists().where(models.Extraction.invoice_id == models.Invoice.id))
    if route is not None:
        query = query.join(
            models.MatchOutcome, models.MatchOutcome.invoice_id == models.Invoice.id
        ).where(models.MatchOutcome.route == route)
    if scenario is not None:
        query = query.where(
            exists().where(
                models.ExceptionRecord.invoice_id == models.Invoice.id,
                models.ExceptionRecord.scenario == scenario,
            )
        )
    if cursor is not None:
        query = query.where(models.Invoice.id < cursor)
    rows = list(session.scalars(query.order_by(models.Invoice.id.desc()).limit(limit + 1)))
    page, more = rows[:limit], len(rows) > limit
    ids = [row.id for row in page]
    outcomes = {
        o.invoice_id: o
        for o in session.scalars(
            select(models.MatchOutcome).where(models.MatchOutcome.invoice_id.in_(ids))
        )
    }
    exceptions = _exceptions_by_invoice(session, ids)
    sources = _sources(session, ids)
    return schemas.InvoicePage(
        items=[
            schemas.InvoiceSummary(
                id=row.id,
                workspace_id=row.workspace_id,
                invoice_number=row.invoice_number,
                invoice_date=row.invoice_date,
                supplier_name=row.supplier_name,
                supplier_id=row.supplier_id,
                po_ref=row.po_ref,
                total=money(row.total),
                disposition=_disposition(row.disposition),
                origin=_origin(workspace, row.id in sources),
                document_id=sources[row.id][0].id if row.id in sources else None,
                outcome=(
                    schemas.OutcomeSummary(
                        status=_status(outcomes[row.id].status),
                        route=_route(outcomes[row.id].route),
                    )
                    if row.id in outcomes
                    else None
                ),
                exceptions=[
                    schemas.ExceptionRef(id=e.id, scenario=_scenario(e.scenario))
                    for e in exceptions[row.id]
                ],
            )
            for row in page
        ],
        next_cursor=page[-1].id if more else None,
    )


@router.get("/invoices/{invoice_id}", operation_id="getInvoice", responses=responses("not_found"))
def get_invoice(invoice_id: RowId, session: SessionDep) -> schemas.InvoiceDetail:
    _snapshot(session)
    row = _invoice(session, invoice_id)
    workspace = session.get_one(models.Workspace, row.workspace_id)
    outcome = session.get(models.MatchOutcome, row.id)
    source = _sources(session, [row.id]).get(row.id)
    supplier = session.get(models.Supplier, row.supplier_id) if row.supplier_id else None
    return schemas.InvoiceDetail(
        id=row.id,
        workspace_id=row.workspace_id,
        as_of=workspace.as_of,
        invoice_number=row.invoice_number,
        invoice_date=row.invoice_date,
        supplier_name=row.supplier_name,
        supplier_tax_id=row.supplier_tax_id,
        po_ref=row.po_ref,
        service_period=row.service_period,
        notes=row.notes,
        lines=[
            schemas.InvoiceLineOut(
                item_code=line.item_code,
                description=line.description,
                qty=line.qty,
                unit_price=money(line.unit_price),
                tax_rate=_text(line.tax_rate),
                line_net=money(line.line_net),
                line_tax=None if line.line_tax is None else money(line.line_tax),
            )
            for line in row.lines
        ],
        subtotal=money(row.subtotal),
        tax_total=money(row.tax_total),
        total=money(row.total),
        disposition=_disposition(row.disposition),
        ingest_seq=row.ingest_seq,
        origin=_origin(workspace, source is not None),
        supplier=_supplier_ref(supplier),
        validation=schemas.Validation.model_validate(
            validation_json(validate_invoice(invoice_content(row)))
        ),
        outcome=_outcome_out(session, outcome),
        exceptions=_exceptions_out(_exceptions_by_invoice(session, [row.id])[row.id]),
        source=(
            schemas.InvoiceSource(
                document_id=source[0].id,
                filename=source[0].filename,
                file_url=f"/api/documents/{source[0].id}/file",
                extraction_id=source[1].id,
                extraction_mode=cast(schemas.ExtractionMode, source[1].mode),
                extractor=source[1].extractor,
                edited_fields=source[1].edited_fields,
            )
            if source
            else None
        ),
    )


@router.get(
    "/invoices/{invoice_id}/comparison",
    operation_id="getInvoiceComparison",
    responses=responses("not_found", "not_matched"),
)
def get_comparison(invoice_id: RowId, session: SessionDep) -> schemas.Comparison:
    """Invoice, PO and goods receipts per invoice line, for an invoice matched in this
    workspace. Case history was never matched here (``409 not_matched``)."""
    _snapshot(session)
    row = _invoice(session, invoice_id)
    outcome = session.get(models.MatchOutcome, row.id)
    if outcome is None:
        raise ApiProblem("not_matched", f"invoice {invoice_id} has no stored match outcome")
    as_of = session.get_one(models.Workspace, row.workspace_id).as_of
    stored = _exceptions_out(_exceptions_by_invoice(session, [row.id])[row.id])
    order = (
        session.get(models.PurchaseOrder, outcome.purchase_order_id)
        if outcome.purchase_order_id is not None
        else None
    )
    priced = {
        line.line_index
        for e in stored
        if e.scenario == "price_discrepancy"
        for line in e.evidence.lines
    }
    quantities = {
        line.item_code: line
        for e in stored
        if e.scenario == "quantity_discrepancy"
        for line in e.evidence.lines
    }
    po_lines = (
        {
            line.item_code: _po_side(order.po_number, n, line)
            for n, line in enumerate(order.lines, 1)
        }
        if order is not None
        else {}
    )
    # Migration 0005 could preserve a match without its original date. In that case
    # only the stored evidence is historical. Today's receipts cannot stand in for it.
    receipts = _receipts(session, order, as_of) if order is not None and as_of is not None else None
    rows = []
    for index, line in enumerate(row.lines):
        po = po_lines.get(line.item_code)
        flags: list[schemas.Scenario] = []
        if index in priced:
            flags.append("price_discrepancy")
        if line.item_code in quantities:
            flags.append("quantity_discrepancy")
        rows.append(
            schemas.ComparisonRow(
                line_index=index,
                item_code=line.item_code,
                description=line.description,
                invoice=schemas.ComparisonInvoiceSide(
                    qty=line.qty,
                    unit_price=money(line.unit_price),
                    tax_rate=_text(line.tax_rate),
                    line_net=money(line.line_net),
                ),
                po=po,
                price=_price_check(line.unit_price, Decimal(po.unit_price)) if po else None,
                received=_received(receipts, line.item_code) if receipts is not None else None,
                quantity=quantities.get(line.item_code),
                flags=flags,
            )
        )
    invoiced = {line.item_code for line in row.lines}
    return schemas.Comparison(
        invoice_id=row.id,
        as_of=as_of,
        status=_status(outcome.status),
        route=_route(outcome.route),
        purchase_order=_po_ref(order),
        rows=rows,
        po_lines_not_invoiced=[po for code, po in po_lines.items() if code not in invoiced],
        exceptions=stored,
    )


# --- helpers -------------------------------------------------------------------------------


def _origin(workspace: models.Workspace, accepted: bool) -> schemas.InvoiceOrigin:
    if accepted:
        return "accepted"
    return "legacy" if workspace.demo_case_id is None else "case"


def _invoice(session: Session, invoice_id: int) -> models.Invoice:
    row = session.get(models.Invoice, invoice_id)
    if row is None:
        raise ApiProblem("not_found", f"invoice {invoice_id} does not exist")
    return row


def _exceptions_by_invoice(
    session: Session, ids: Sequence[int]
) -> defaultdict[int, list[models.ExceptionRecord]]:
    grouped: defaultdict[int, list[models.ExceptionRecord]] = defaultdict(list)
    for e in session.scalars(
        select(models.ExceptionRecord)
        .where(models.ExceptionRecord.invoice_id.in_(ids))
        .order_by(models.ExceptionRecord.id)
    ):
        grouped[e.invoice_id].append(e)
    return grouped


def _sources(
    session: Session, ids: Sequence[int]
) -> dict[int, tuple[models.Document, models.Extraction]]:
    """The accepted extraction (and its document) of each invoice that has one."""
    pairs = session.execute(
        select(models.Document, models.Extraction)
        .join(models.Extraction, models.Extraction.document_id == models.Document.id)
        .where(models.Extraction.invoice_id.in_(ids))
    )
    return {
        extraction.invoice_id: (document, extraction)
        for document, extraction in pairs
        if extraction.invoice_id is not None  # always: filtered by the query
    }


def _exceptions_out(rows: Iterable[models.ExceptionRecord]) -> list[schemas.ExceptionOut]:
    return [
        _EXCEPTION.validate_python(
            {"id": e.id, "scenario": e.scenario, "evidence": e.evidence}, strict=True
        )
        for e in rows
    ]


def _outcome_out(
    session: Session, outcome: models.MatchOutcome | None
) -> schemas.MatchOutcomeOut | None:
    if outcome is None:
        return None
    order = (
        session.get(models.PurchaseOrder, outcome.purchase_order_id)
        if outcome.purchase_order_id is not None
        else None
    )
    candidate = (
        session.get(models.Supplier, outcome.supplier_candidate_id)
        if outcome.supplier_candidate_id is not None
        else None
    )
    return schemas.MatchOutcomeOut(
        status=_status(outcome.status),
        route=_route(outcome.route),
        reasons=outcome.reasons,
        unmatched_items=outcome.unmatched_items,
        purchase_order=_po_ref(order),
        supplier_candidate=_supplier_ref(candidate),
    )


def _po_ref(order: models.PurchaseOrder | None) -> schemas.PurchaseOrderRef | None:
    if order is None:
        return None
    return schemas.PurchaseOrderRef(
        id=order.id,
        po_number=order.po_number,
        revision=order.revision,
        order_date=order.order_date,
        supplier_id=order.supplier_id,
        evidence_id=f"po:{order.po_number}",
    )


def _supplier_ref(supplier: models.Supplier | None) -> schemas.SupplierRef | None:
    if supplier is None:
        return None
    return schemas.SupplierRef(id=supplier.id, name=supplier.name, tax_id=supplier.tax_id)


def _po_side(po_number: str, n: int, line: models.PoLine) -> schemas.ComparisonPoSide:
    return schemas.ComparisonPoSide(
        evidence_id=f"po:{po_number}#line:{n}",  # the investigation tools' evidence ids
        line_number=n,
        item_code=line.item_code,
        description=line.description,
        qty=line.qty,
        unit_price=money(line.unit_price),
        tax_rate=_text(line.tax_rate),
    )


def _price_check(invoice_price: Decimal, po_price: Decimal) -> schemas.PriceCheck:
    """PRODUCT-SPEC §6.1 for display, with the matching module's constants and rounding:
    exact ``Decimal`` arithmetic, no tolerance beyond 1% of the PO price."""
    with localcontext() as context:
        context.prec = 40
        po = paise(po_price)
        difference = invoice_price - po
        limit = po * PRICE_TOLERANCE
        return schemas.PriceCheck(
            difference=money(difference), limit=dec(limit), exceeds=abs(difference) > limit
        )


def _receipts(
    session: Session, order: models.PurchaseOrder, as_of: date
) -> list[models.GoodsReceipt]:
    """Receipts against the PO number, whatever the revision, visible on the matching date
    (as ``detect`` sees them)."""
    query = (
        select(models.GoodsReceipt)
        .where(
            models.GoodsReceipt.workspace_id == order.workspace_id,
            models.GoodsReceipt.po_number == order.po_number,
            models.GoodsReceipt.received_date <= as_of,
        )
        .options(selectinload(models.GoodsReceipt.lines))
    )
    return list(
        session.scalars(query.order_by(models.GoodsReceipt.received_date, models.GoodsReceipt.id))
    )


def _received(receipts: Sequence[models.GoodsReceipt], item_code: str) -> schemas.ReceivedSide:
    lines = [
        schemas.ReceiptLine(
            goods_receipt_id=grn.id,
            evidence_id=f"grn:{grn.id}",
            grn_number=grn.grn_number,
            received_date=grn.received_date,
            qty_received=line.qty_received,
            qty_rejected=line.qty_rejected,
        )
        for grn in receipts
        for line in grn.lines
        if line.item_code == item_code
    ]
    received = sum(line.qty_received for line in lines)
    rejected = sum(line.qty_rejected for line in lines)
    return schemas.ReceivedSide(
        qty_received=received,
        qty_rejected=rejected,
        net_received=received - rejected,
        receipts=lines,
    )


def _literal(value: str, allowed: Any, name: str) -> Any:
    if value not in allowed.__args__:  # the CHECK constraints allow no other value
        raise ValueError(f"unknown {name} {value!r}")
    return value


def _status(value: str) -> schemas.MatchStatus:
    return cast(schemas.MatchStatus, _literal(value, schemas.MatchStatus, "status"))


def _route(value: str) -> schemas.Route:
    return cast(schemas.Route, _literal(value, schemas.Route, "route"))


def _scenario(value: str) -> schemas.Scenario:
    return cast(schemas.Scenario, _literal(value, schemas.Scenario, "scenario"))


def _disposition(value: str) -> schemas.Disposition:
    return cast(schemas.Disposition, _literal(value, schemas.Disposition, "disposition"))
