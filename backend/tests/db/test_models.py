"""Domain tables against a migrated throwaway database (`pnpm run check:db`)."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import CheckConstraint, Engine, UniqueConstraint, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledgerlens.db.base import Base
from ledgerlens.db.models import (
    ContractChunk,
    ContractVersion,
    ExceptionRecord,
    GoodsReceipt,
    GrnLine,
    Invoice,
    InvoiceLine,
    MatchOutcome,
    PoAuthorization,
    PoLine,
    PurchaseOrder,
    Supplier,
    Workspace,
)
from tests.db.test_demo_models import DEMO_TESTED
from tests.db.test_investigation_models import INVESTIGATION_TESTED
from tests.db.test_review_models import REVIEW_TESTED

pytestmark = pytest.mark.postgres


def _workspace(session: Session, title: str = "Test") -> int:
    workspace = Workspace(title=title)
    session.add(workspace)
    session.flush()
    return workspace.id


def _records(session: Session) -> Invoice:
    """One valid row in every M3 table, in one workspace; returns the invoice."""
    ws = _workspace(session)
    supplier = Supplier(workspace_id=ws, name="Acme Safety Supplies", tax_id="27AAACA1234A1Z5")
    order = PurchaseOrder(
        workspace_id=ws,
        po_number="PO-1001",
        revision=1,
        supplier=supplier,
        order_date=date(2026, 1, 2),
        lines=[
            PoLine(
                item_code="GLV-01",
                description="Safety gloves (pair)",
                qty=500,
                unit_price=Decimal("42.50"),
                tax_rate=Decimal("0.12"),
            )
        ],
        authorizations=[
            PoAuthorization(
                approver_name="R. Mehta",
                approver_limit=Decimal("100000.00"),
                approved_amount=Decimal("23800.00"),
                approved_at=date(2026, 1, 2),
            )
        ],
    )
    receipt = GoodsReceipt(
        workspace_id=ws,
        grn_number="GRN-771",
        po_number="PO-1001",
        received_date=date(2026, 1, 9),
        remarks="20 torn",
        lines=[GrnLine(item_code="GLV-01", qty_received=500, qty_rejected=20)],
    )
    invoice = Invoice(
        workspace_id=ws,
        invoice_number="INV-2026/0457",
        supplier_name="Acme Safety Supplies",
        supplier_tax_id="27AAACA1234A1Z5",
        supplier=supplier,
        po_ref="PO-1001",
        invoice_date=date(2026, 1, 12),
        subtotal=Decimal("12750.00"),
        tax_total=Decimal("1530.00"),
        total=Decimal("14280.00"),
        source_document_id="doc-0001",
        disposition="pending",
        ingest_seq=1,
        lines=[
            InvoiceLine(
                item_code="GLV-01",
                description="Safety gloves (pair)",
                qty=300,
                unit_price=Decimal("42.50"),
                tax_rate=Decimal("0.12"),
                line_net=Decimal("12750.00"),
            )
        ],
    )
    session.add_all([order, receipt, invoice])
    session.flush()
    return invoice


def test_the_migrated_schema_matches_the_models(migrated_engine: Engine) -> None:
    with migrated_engine.connect() as connection:
        context = MigrationContext.configure(connection, opts={"compare_type": True})
        assert compare_metadata(context, Base.metadata) == []


def test_money_and_rates_round_trip_exactly(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        invoice = _records(session)
        invoice.subtotal = Decimal("9999999999999.99")  # the schema's 13-digit maximum
        invoice.tax_total = Decimal("0.01")  # one paisa
        invoice.lines[0].tax_rate = Decimal("0.1825")
        session.add(ExceptionRecord(invoice=invoice, scenario="price_discrepancy", evidence={}))
    with Session(migrated_engine) as session:
        stored = session.scalars(select(Invoice)).one()
        assert (stored.subtotal, stored.tax_total, stored.total) == (
            Decimal("9999999999999.99"),
            Decimal("0.01"),
            Decimal("14280.00"),
        )
        assert str(stored.tax_total) == "0.01" and str(stored.lines[0].unit_price) == "42.50"
        assert str(stored.lines[0].tax_rate) == "0.1825"
        assert stored.lines[0].line_tax is None
        assert all(isinstance(v, Decimal) for v in (stored.subtotal, stored.lines[0].unit_price))


def _session(invoice: Invoice) -> Session:
    session = Session.object_session(invoice)
    assert session is not None
    return session


def _order(invoice: Invoice) -> PurchaseOrder:
    return _session(invoice).scalars(select(PurchaseOrder)).one()


def _set(table: str, field: str, value: object) -> Callable[[Invoice], None]:
    """Set one field on the single row of ``table`` in the ``_records`` graph."""

    def mutate(invoice: Invoice) -> None:
        targets: dict[str, Callable[[], object]] = {
            "invoice": lambda: invoice,
            "invoice_line": lambda: invoice.lines[0],
            "purchase_order": lambda: _order(invoice),
            "po_line": lambda: _order(invoice).lines[0],
            "grn_line": lambda: _session(invoice).scalars(select(GrnLine)).one(),
            "po_authorization": lambda: _order(invoice).authorizations[0],
        }
        setattr(targets[table](), field, value)

    return mutate


def _add_duplicate_po_revision(invoice: Invoice) -> None:
    order = _order(invoice)
    _session(invoice).add(
        PurchaseOrder(
            workspace_id=order.workspace_id,
            po_number=order.po_number,
            revision=order.revision,
            supplier_id=order.supplier_id,
            order_date=order.order_date,
        )
    )


def _add_duplicate_po_item(invoice: Invoice) -> None:
    order = _order(invoice)
    order.lines.append(
        PoLine(
            item_code=order.lines[0].item_code,
            description="again",
            qty=1,
            unit_price=Decimal("1.00"),
            tax_rate=Decimal("0"),
        )
    )


def _add_duplicate_grn_item(invoice: Invoice) -> None:
    receipt = _session(invoice).scalars(select(GoodsReceipt)).one()
    receipt.lines.append(
        GrnLine(item_code=receipt.lines[0].item_code, qty_received=1, qty_rejected=0)
    )


def _add_invoice_like(invoice: Invoice, **same: object) -> None:
    """A second valid invoice that shares only the given field values with the first."""
    fields: dict[str, object] = {"source_document_id": "doc-0002", "ingest_seq": 2, **same}
    _session(invoice).add(
        Invoice(
            workspace_id=invoice.workspace_id,
            invoice_number="INV-2",
            supplier_name="Acme Safety Supplies",
            supplier_id=invoice.supplier_id,
            po_ref=invoice.po_ref,
            invoice_date=invoice.invoice_date,
            subtotal=Decimal("0.00"),
            tax_total=Decimal("0.00"),
            total=Decimal("0.00"),
            disposition="pending",
            **fields,
        )
    )


def _unresolved_approved(invoice: Invoice) -> None:
    invoice.supplier = None
    invoice.disposition = "approved"


def _add_outcome(**fields: object) -> Callable[[Invoice], None]:
    """A match outcome for the invoice: a valid ``clear`` one, unless ``fields`` change it."""

    def mutate(invoice: Invoice) -> None:
        values: dict[str, object] = {
            "status": "matched",
            "route": "clear",
            "reasons": [],
            "unmatched_items": [],
            "purchase_order_id": _order(invoice).id,
            **fields,
        }
        _session(invoice).add(
            MatchOutcome(invoice_id=invoice.id, workspace_id=invoice.workspace_id, **values)
        )

    return mutate


def _add_two_outcomes(invoice: Invoice) -> None:
    _add_outcome()(invoice)
    _session(invoice).flush()
    _add_outcome()(invoice)


def _add_exception(scenario: str) -> Callable[[Invoice], None]:
    def mutate(invoice: Invoice) -> None:
        _session(invoice).add(ExceptionRecord(invoice=invoice, scenario=scenario, evidence={}))

    return mutate


BAD_ROWS: list[tuple[str, Callable[[Invoice], None]]] = [
    ("ck_po_line_qty_positive", _set("po_line", "qty", 0)),
    ("ck_po_line_unit_price_non_negative", _set("po_line", "unit_price", Decimal("-0.01"))),
    ("ck_po_line_tax_rate_fraction", _set("po_line", "tax_rate", Decimal("1.0001"))),
    ("ck_purchase_order_revision_positive", _set("purchase_order", "revision", 0)),
    ("uq_purchase_order_workspace_id_po_number_revision", _add_duplicate_po_revision),
    ("uq_po_line_purchase_order_id_item_code", _add_duplicate_po_item),
    ("ck_grn_line_qty_rejected_in_range", _set("grn_line", "qty_rejected", 501)),
    ("ck_grn_line_qty_rejected_in_range", _set("grn_line", "qty_rejected", -1)),
    ("ck_grn_line_qty_received_non_negative", _set("grn_line", "qty_received", -1)),
    ("ck_invoice_disposition_known", _set("invoice", "disposition", "paid")),
    ("ck_invoice_ingest_seq_positive", _set("invoice", "ingest_seq", 0)),
    ("ck_invoice_total_non_negative", _set("invoice", "total", Decimal("-1.00"))),
    ("ck_invoice_line_qty_positive", _set("invoice_line", "qty", 0)),
    ("ck_invoice_line_line_tax_non_negative", _set("invoice_line", "line_tax", Decimal("-0.01"))),
    ("ck_exception_scenario_known", _add_exception("contract_amendment")),
    (
        "ck_po_authorization_approver_limit_non_negative",
        _set("po_authorization", "approver_limit", Decimal("-0.01")),
    ),
    (
        "ck_po_authorization_approved_amount_non_negative",
        _set("po_authorization", "approved_amount", Decimal("-0.01")),
    ),
    ("ck_invoice_subtotal_non_negative", _set("invoice", "subtotal", Decimal("-0.01"))),
    ("ck_invoice_tax_total_non_negative", _set("invoice", "tax_total", Decimal("-0.01"))),
    (
        "ck_invoice_line_unit_price_non_negative",
        _set("invoice_line", "unit_price", Decimal("-0.01")),
    ),
    ("ck_invoice_line_tax_rate_fraction", _set("invoice_line", "tax_rate", Decimal("1.0001"))),
    ("ck_invoice_line_tax_rate_fraction", _set("invoice_line", "tax_rate", Decimal("-0.0001"))),
    ("ck_invoice_line_line_net_non_negative", _set("invoice_line", "line_net", Decimal("-0.01"))),
    ("uq_grn_line_goods_receipt_id_item_code", _add_duplicate_grn_item),
    ("uq_invoice_workspace_id_ingest_seq", lambda inv: _add_invoice_like(inv, ingest_seq=1)),
    (
        "uq_invoice_workspace_id_source_document_id",
        lambda invoice: _add_invoice_like(invoice, source_document_id="doc-0001"),
    ),
    ("ck_invoice_resolved_unless_pending", _unresolved_approved),
    ("ck_match_outcome_status_known", _add_outcome(status="cleared", purchase_order_id=None)),
    ("ck_match_outcome_route_known", _add_outcome(route="pay")),
    (
        "ck_match_outcome_reasons_iff_manual_review",
        _add_outcome(route="manual_review", reasons=[]),
    ),
    ("ck_match_outcome_reasons_iff_manual_review", _add_outcome(reasons=["unmatched_po"])),
    ("ck_match_outcome_po_iff_matched", _add_outcome(purchase_order_id=None)),
    (
        "ck_match_outcome_po_iff_matched",
        _add_outcome(status="unknown_supplier", route="manual_review", reasons=["x"]),
    ),
    (
        "ck_match_outcome_candidate_iff_conflict",
        _add_outcome(
            status="supplier_conflict",
            route="manual_review",
            reasons=["supplier_conflict"],
            purchase_order_id=None,
        ),
    ),
    ("pk_match_outcome", _add_two_outcomes),  # one outcome per invoice
]

CHECKS_AND_UNIQUES = {
    constraint.name
    for table in Base.metadata.tables.values()
    for constraint in table.constraints
    if isinstance(constraint, CheckConstraint | UniqueConstraint)
}


# (id, workspace_id) uniques: implied by the primary key, they exist only as the targets of the
# composite foreign keys (tested in test_demo_models: a cross-workspace reference is refused).
FK_TARGETS = {
    "uq_supplier_id_workspace_id",
    "uq_purchase_order_id_workspace_id",
    "uq_invoice_id_workspace_id",
    "uq_document_id_workspace_id",
    # supersets of a primary key, so no row can violate them: targets of the M7.1-review
    # composite foreign keys binding an extraction and its job to each other
    "uq_job_id_workspace_id_target_id_mode",
    "uq_extraction_id_job_id",
    "uq_recommendation_id_final_label",  # target of the review snapshot FK (0010)
}


def test_the_bad_rows_cover_every_check_and_unique_constraint() -> None:
    tested = (
        {c for c, _ in BAD_ROWS if not c.startswith("pk_")}
        | {
            "uq_supplier_workspace_id_tax_id",
            "uq_goods_receipt_workspace_id_grn_number",
            "uq_contract_version_workspace_id_contract_id_version",
            "uq_contract_chunk_contract_version_id_clause",
        }  # these four: test_unique_business_keys
        | DEMO_TESTED
        | INVESTIGATION_TESTED
        | REVIEW_TESTED
        | FK_TARGETS
    )
    assert len(CHECKS_AND_UNIQUES) == 85  # 62 CHECK (25 M3-M4, 37 M7) + 23 UNIQUE
    assert tested == CHECKS_AND_UNIQUES


def test_every_constraint_rejects_a_bad_row(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        invoice = _records(session)
        for constraint, mutate in BAD_ROWS:
            savepoint = session.begin_nested()
            mutate(invoice)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()
            invoice = session.scalars(select(Invoice)).one()


def _contract(version: str) -> ContractVersion:
    return ContractVersion(
        contract_id="C-77",
        supplier_name="Acme",
        version=version,
        effective_from=date(2026, 2, 1),
        signed_date=date(2026, 1, 20),
        text="2. Price schedule\nHard hat: INR 298.00 per piece.",
    )


def _chunk(clause: int, contract_version_id: int | None = None) -> ContractChunk:
    return ContractChunk(
        contract_version_id=contract_version_id,
        clause=clause,
        text="Price schedule",
        embedding=[0.0] * 384,
        embedding_model="test",
    )


def test_unique_business_keys(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        invoice = _records(session)
        existing = _contract("base")
        existing.chunks.append(_chunk(clause=2))
        session.add(existing)
        session.flush()
        for constraint, row in [
            (
                "uq_supplier_workspace_id_tax_id",
                Supplier(workspace_id=invoice.workspace_id, name="Other", tax_id="27AAACA1234A1Z5"),
            ),
            (
                "uq_goods_receipt_workspace_id_grn_number",
                GoodsReceipt(
                    workspace_id=invoice.workspace_id,
                    grn_number="GRN-771",
                    po_number="PO-1",
                    received_date=date(2026, 1, 10),
                ),
            ),
            ("uq_contract_version_workspace_id_contract_id_version", _contract("base")),
            ("uq_contract_chunk_contract_version_id_clause", _chunk(2, existing.id)),
        ]:
            savepoint = session.begin_nested()
            session.add(row)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()
        assert invoice.id is not None


def test_business_keys_are_unique_per_workspace_only(migrated_engine: Engine) -> None:
    """A second workspace may hold the same tax id, PO number, GRN number and invoice ids."""
    with Session(migrated_engine) as session, session.begin():
        _records(session)
        _records(session)
    with Session(migrated_engine) as session:
        assert session.scalar(select(func.count()).select_from(Invoice)) == 2
        assert len(set(session.scalars(select(Supplier.workspace_id)))) == 2
