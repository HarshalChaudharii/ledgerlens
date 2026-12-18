"""Repository round trip against a migrated throwaway database (`pnpm run check:db`).

Each case writes an in-memory ``World`` to the database, loads it back, and checks that the
loaded world equals the original (with database ids), and that persisted matching (outcome,
routing, exceptions and their exact evidence) equals in-memory ``detect`` and ``route``."""

from collections.abc import Callable
from dataclasses import fields, is_dataclass, replace
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.extraction.schema import Invoice
from ledgerlens.matching import repository
from ledgerlens.matching.match import detect, route
from ledgerlens.matching.records import World
from ledgerlens.matching.repository import ingest, ingest_and_match, load_world, match_and_save
from tests.matching.builders import invoice, item, prior, relined
from tests.matching.test_match import (
    GLV_INVOICE,
    REV1_AUTH,
    WARNED,
    _all_four_world,
    _auth_world,
    _dup_world,
)

pytestmark = pytest.mark.postgres


def persist(session: Session, world: World) -> dict[str, str]:
    """Write ``world``; return each record id mapped to its database id (as a string)."""
    ids: dict[str, str] = {}
    orders: dict[tuple[str, int], models.PurchaseOrder] = {}

    def add(record_id: str, row: Any) -> Any:
        session.add(row)
        session.flush()
        ids[record_id] = str(row.id)
        return row

    for s in world.suppliers:
        add(s.id, models.Supplier(name=s.name, tax_id=s.tax_id))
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
        lines_g = [
            models.GrnLine(
                item_code=ln.item_code, qty_received=ln.qty_received, qty_rejected=ln.qty_rejected
            )
            for ln in g.lines
        ]
        receipt = models.GoodsReceipt(
            grn_number=g.id,
            po_number=g.po_number,
            received_date=g.received_date,
            remarks=g.remarks,
            lines=lines_g,
        )
        add(g.id, receipt)
    for p in world.invoices:  # priors: resolved, with their disposition; no match outcome
        stored = ingest(session, p.invoice, source_document_id=p.id, ingest_seq=p.ingest_seq)
        stored.supplier_id = int(ids[p.supplier_id])
        stored.disposition = p.disposition
        session.flush()
        ids[p.id] = str(stored.id)
    return ids


def remap(value: Any, ids: dict[str, str]) -> Any:
    """Replace record ids by database ids throughout records and evidence."""
    if isinstance(value, str):
        return ids.get(value, value)
    if isinstance(value, tuple):
        return tuple(remap(v, ids) for v in value)
    if isinstance(value, list):
        return [remap(v, ids) for v in value]
    if isinstance(value, dict):
        return {k: remap(v, ids) for k, v in value.items()}
    if is_dataclass(value) and not isinstance(value, type):
        return replace(value, **{f.name: remap(getattr(value, f.name), ids) for f in fields(value)})
    return value  # dates, Decimals, extracted invoice content (which holds no record ids)


def _with(content: Invoice, **update: Any) -> Invoice:
    return content.model_copy(update=update)


def _case_all_four() -> tuple[Invoice, World]:
    return _all_four_world()


def _case_clear() -> tuple[Invoice, World]:
    return GLV_INVOICE, _auth_world(REV1_AUTH)


def _case_unknown_supplier() -> tuple[Invoice, World]:
    this, w = _all_four_world()
    return _with(this, supplier_name="Nobody", supplier_tax_id=None), w


def _case_supplier_conflict() -> tuple[Invoice, World]:
    this, w = _all_four_world()
    return _with(this, supplier_tax_id="99ZZZZZ0000Z9Z9"), w


def _case_unmatched_po() -> tuple[Invoice, World]:
    this, w = _all_four_world()
    return _with(this, po_ref="PO-404"), w


def _case_unmatched_item() -> tuple[Invoice, World]:
    this, w = _all_four_world()
    return relined(this, *this.lines, item("XYZ-99", 1, "1.00")), w  # totals stay §5-valid


def _case_unnormalised_price() -> tuple[Invoice, World]:
    """A price printed as "43.2": the database returns 43.20; the evidence must not change."""
    this, w = _all_four_world()
    return relined(this, item("GLV-01", 600, "43.2", "0.12")), w


def _case_unnormalised_po_price() -> tuple[Invoice, World]:
    """A PO price held as 42.5: the database returns 42.50; the 1% limit must stay "0.4250"."""
    this, w = _all_four_world()
    orders = tuple(
        replace(
            order,
            lines=tuple(
                replace(ln, unit_price=Decimal("42.5")) if ln.unit_price == Decimal("42.50") else ln
                for ln in order.lines
            ),
        )
        for order in w.purchase_orders
    )
    assert any(str(ln.unit_price) == "42.5" for o in orders for ln in o.lines)
    return this, replace(w, purchase_orders=orders)


def _case_invalid_arithmetic() -> tuple[Invoice, World]:
    this, w = _all_four_world()
    return _with(this, total=this.total + Decimal("0.01")), w  # printed total one paisa off


def _case_rounding_warning_duplicate() -> tuple[Invoice, World]:
    again = invoice(
        item("A1", 1, "10.25"),
        item("A2", 1, "10.25"),
        number="INV-C",
        day=date(2026, 1, 9),
        po="PO-404",
    )
    return again, _dup_world(prior("doc-a", WARNED, seq=1))


ALL_FOUR = {
    "price_discrepancy",
    "quantity_discrepancy",
    "potential_duplicate",
    "missing_authorization",
}

# Expected status, route and flags, written by hand.
CASES: dict[str, tuple[Callable[[], tuple[Invoice, World]], str, str, set[str]]] = {
    "all-four": (
        _case_all_four,
        "matched",
        "exceptions",
        ALL_FOUR,
    ),
    "clear": (_case_clear, "matched", "clear", set()),
    "unknown-supplier": (_case_unknown_supplier, "unknown_supplier", "manual_review", set()),
    "supplier-conflict": (_case_supplier_conflict, "supplier_conflict", "manual_review", set()),
    "unmatched-po": (_case_unmatched_po, "unmatched_po", "manual_review", {"potential_duplicate"}),
    "unmatched-item": (
        _case_unmatched_item,
        "matched",
        "manual_review",
        ALL_FOUR,
    ),
    "unnormalised-price": (_case_unnormalised_price, "matched", "exceptions", ALL_FOUR),
    "unnormalised-po-price": (_case_unnormalised_po_price, "matched", "exceptions", ALL_FOUR),
    "invalid-arithmetic": (_case_invalid_arithmetic, "invalid_arithmetic", "manual_review", set()),
    "rounding-warning-duplicate": (
        _case_rounding_warning_duplicate,
        "unmatched_po",
        "manual_review",
        {"potential_duplicate"},
    ),
}


@pytest.mark.parametrize("name", CASES)
def test_persisted_matching_equals_in_memory_matching(migrated_engine: Engine, name: str) -> None:
    build, status, expected_route, flags = CASES[name]
    this, world = build()
    with Session(migrated_engine) as session, session.begin():
        ids = persist(session, world)
    expected_world = remap(world, ids)
    with Session(migrated_engine) as session:
        assert load_world(session, as_of=world.as_of) == expected_world

    with Session(migrated_engine) as session:
        row, result, routing = ingest_and_match(
            session, this, source_document_id="doc-this", ingest_seq=100, as_of=world.as_of
        )
        invoice_id = row.id
    assert result == detect(this, document_id=str(invoice_id), ingest_seq=100, world=expected_world)
    assert routing == route(result)
    assert (result.status, routing.route, set(result.flags)) == (status, expected_route, flags)

    with Session(migrated_engine) as session:
        stored = session.get_one(models.Invoice, invoice_id)
        assert (stored.supplier_name, stored.supplier_tax_id) == (
            this.supplier_name,
            this.supplier_tax_id,
        )  # as printed, never overwritten
        assert stored.supplier_id == (int(result.supplier_id) if result.supplier_id else None)
        assert repository.invoice_content(stored) == this
        outcome = session.get_one(models.MatchOutcome, invoice_id)
        assert (
            outcome.status,
            outcome.route,
            outcome.reasons,
            outcome.unmatched_items,
            outcome.purchase_order_id,
            outcome.supplier_candidate_id,
        ) == (
            result.status,
            routing.route,
            list(routing.reasons),
            list(result.unmatched_items),
            int(result.purchase_order_id) if result.purchase_order_id else None,
            int(result.supplier_candidate_id) if result.supplier_candidate_id else None,
        )
        exceptions = session.scalars(
            select(models.ExceptionRecord)
            .where(models.ExceptionRecord.invoice_id == invoice_id)
            .order_by(models.ExceptionRecord.id)
        )
        assert [(e.scenario, e.evidence) for e in exceptions] == [
            (f.scenario, dict(f.evidence)) for f in result.findings
        ]  # exact evidence, kept whatever the route


def test_authoritative_and_printed_totals_survive_persistence(migrated_engine: Engine) -> None:
    this, world = _case_rounding_warning_duplicate()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)
    with Session(migrated_engine) as session:
        row, _, _ = ingest_and_match(
            session, this, source_document_id="doc-this", ingest_seq=100, as_of=world.as_of
        )
        invoice_id = row.id
    with Session(migrated_engine) as session:
        (evidence,) = session.scalars(
            select(models.ExceptionRecord.evidence).where(
                models.ExceptionRecord.invoice_id == invoice_id
            )
        )
    (candidate,) = evidence["candidates"]
    assert candidate["totals"] == ["24.20", "24.20"]  # §5 authoritative
    assert candidate["printed_totals"] == ["24.19", "24.20"]


def test_ingest_outcome_and_exceptions_are_atomic(
    migrated_engine: Engine, monkeypatch: pytest.MonkeyPatch
) -> None:
    this, world = _all_four_world()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)

    def fail(*_: object) -> None:
        raise RuntimeError("routing failed")

    monkeypatch.setattr(repository, "route", fail)
    with Session(migrated_engine) as session, pytest.raises(RuntimeError, match="routing failed"):
        ingest_and_match(
            session, this, source_document_id="doc-this", ingest_seq=100, as_of=world.as_of
        )
    with Session(migrated_engine) as session:
        assert (
            session.scalars(
                select(models.Invoice).where(models.Invoice.source_document_id == "doc-this")
            ).all()
            == []
        )
        assert session.scalar(select(func.count()).select_from(models.MatchOutcome)) == 0
        assert session.scalar(select(func.count()).select_from(models.ExceptionRecord)) == 0


def test_an_invoice_is_matched_only_once(migrated_engine: Engine) -> None:
    this, world = _all_four_world()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)
    with Session(migrated_engine) as session:
        row, _, _ = ingest_and_match(
            session, this, source_document_id="doc-this", ingest_seq=100, as_of=world.as_of
        )
        with session.begin(), pytest.raises(ValueError, match="already has a match outcome"):
            match_and_save(session, row.id, as_of=world.as_of)


def _ingest_committed(engine: Engine, content: Invoice, doc: str, seq: int) -> int:
    with Session(engine) as session, session.begin():
        return ingest(session, content, source_document_id=doc, ingest_seq=seq).id


def _duplicate_candidates(result: Any) -> list[str]:
    (finding,) = [f for f in result.findings if f.scenario == "potential_duplicate"]
    return [c["invoice_id"] for c in finding.evidence["candidates"]]


def test_ingest_and_match_in_separate_sessions_then_detect_the_duplicate(
    migrated_engine: Engine,
) -> None:
    """Regression: the supplier resolved in the matching session must be stored, so the first
    invoice becomes history and an identical second one is flagged."""
    this, world = _case_clear()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)
    first = _ingest_committed(migrated_engine, this, "doc-first", 100)  # session A, closed
    with Session(migrated_engine) as session, session.begin():  # session B
        result, routing = match_and_save(session, first, as_of=world.as_of)
    assert (result.status, routing.route) == ("matched", "clear")
    with Session(migrated_engine) as session:
        stored = session.get_one(models.Invoice, first)
        assert stored.supplier_id is not None and str(stored.supplier_id) == result.supplier_id
        # Mark it approved, as a reviewer would, so it is billed history too.
        stored.disposition = "approved"
        session.commit()
    with Session(migrated_engine) as session:  # session C
        _, second, second_routing = ingest_and_match(
            session, this, source_document_id="doc-second", ingest_seq=101, as_of=world.as_of
        )
    assert second.flags == {"potential_duplicate"}
    assert _duplicate_candidates(second) == [str(first)]
    assert second_routing.route == "exceptions"


@pytest.mark.parametrize("disposition", ["approved", "rejected_duplicate"])
def test_only_pending_invoices_are_matched(migrated_engine: Engine, disposition: str) -> None:
    this, world = _case_clear()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)
    invoice_id = _ingest_committed(migrated_engine, this, "doc-old", 100)
    with Session(migrated_engine) as session, session.begin():
        stored = session.get_one(models.Invoice, invoice_id)
        stored.supplier_id = int(next(iter(session.scalars(select(models.Supplier.id)))))
        stored.disposition = disposition
    with Session(migrated_engine) as session:
        with session.begin(), pytest.raises(ValueError, match="not pending"):
            match_and_save(session, invoice_id, as_of=world.as_of)
        assert session.scalar(select(func.count()).select_from(models.MatchOutcome)) == 0


def test_an_unresolved_outcome_keeps_no_stale_supplier(migrated_engine: Engine) -> None:
    this, world = _case_supplier_conflict()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)
    invoice_id = _ingest_committed(migrated_engine, this, "doc-this", 100)
    with Session(migrated_engine) as session, session.begin():  # a stale association
        acme = session.scalars(select(models.Supplier.id).order_by(models.Supplier.id)).first()
        session.get_one(models.Invoice, invoice_id).supplier_id = acme
    with Session(migrated_engine) as session, session.begin():
        result, routing = match_and_save(session, invoice_id, as_of=world.as_of)
    assert (result.status, routing.route) == ("supplier_conflict", "manual_review")
    with Session(migrated_engine) as session:
        assert session.get_one(models.Invoice, invoice_id).supplier_id is None


def test_an_invalid_invoice_stays_out_of_matching_history(migrated_engine: Engine) -> None:
    this, world = _case_clear()
    with Session(migrated_engine) as session, session.begin():
        persist(session, world)
    broken = _with(this, total=this.total + Decimal("0.01"))
    with Session(migrated_engine) as session:
        row, result, routing = ingest_and_match(
            session, broken, source_document_id="doc-bad", ingest_seq=100, as_of=world.as_of
        )
        bad_id = row.id
    assert (result.status, routing.reasons) == ("invalid_arithmetic", ("invalid_arithmetic",))
    with Session(migrated_engine) as session:
        assert session.get_one(models.Invoice, bad_id).supplier_id is None
        assert bad_id not in {int(p.id) for p in load_world(session, as_of=world.as_of).invoices}
    with Session(migrated_engine) as session:
        _, valid, valid_routing = ingest_and_match(
            session, this, source_document_id="doc-good", ingest_seq=101, as_of=world.as_of
        )
    assert (valid.flags, valid_routing.route) == (frozenset(), "clear")  # not its duplicate
