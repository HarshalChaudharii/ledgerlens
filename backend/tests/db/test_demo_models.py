"""M7 demo tables and workspace isolation in the database (`pnpm run check:db`).

Every CHECK and UNIQUE constraint of ``document``, ``job``, ``extraction`` and ``live_charge``
rejects a bad row; the composite foreign keys refuse a reference into another workspace, and an
extraction of another job, document or mode; at most one job per target is active; deleting a
workspace removes everything in it and nothing else, and never its live charges."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledgerlens.db.models import (
    Document,
    Extraction,
    Invoice,
    Job,
    LiveCharge,
    MatchOutcome,
    PurchaseOrder,
    Supplier,
    Workspace,
)

pytestmark = pytest.mark.postgres

SHA = "a" * 64


def _workspace(session: Session, title: str = "W") -> int:
    workspace = Workspace(title=title, as_of=date(2026, 4, 1), subject_ingest_seq=100)
    session.add(workspace)
    session.flush()
    return workspace.id


def _document(session: Session, ws: int, sha256: str = SHA) -> Document:
    document = Document(
        workspace_id=ws,
        sha256=sha256,
        filename="invoice.pdf",
        media_type="application/pdf",
        size_bytes=1000,
        pages=1,
        page_sizes=[{"width": 595.28, "height": 841.89}],
        origin="upload",
    )
    session.add(document)
    session.flush()
    return document


def _job(document: Document, **fields: Any) -> Job:
    values: dict[str, Any] = {
        "workspace_id": document.workspace_id,
        "kind": "extraction",
        "target_id": document.id,
        "mode": "rules",
        "status": "queued",
        "attempt": 1,
        "cost_usd": Decimal("0"),
        **fields,
    }
    return Job(**values)


def _extraction(job: Job, **fields: Any) -> Extraction:
    values: dict[str, Any] = {
        "workspace_id": job.workspace_id,
        "document_id": job.target_id,
        "job_id": job.id,
        "mode": "rules",
        "extractor": "rules-v2",
        "prompt_version": "rules-v2",
        "request_sha256": SHA,
        "raw_output": {},
        "normalisation": [],
        "invoice": None,
        "validation": {"status": "invalid", "issues": []},
        "locations": {},
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_usd": Decimal("0"),
        "edited_fields": [],
        **fields,
    }
    return Extraction(**values)


def _invoice(ws: int, *, seq: int = 1, supplier_id: int | None = None) -> Invoice:
    return Invoice(
        workspace_id=ws,
        invoice_number="INV-1",
        supplier_name="Acme",
        supplier_id=supplier_id,
        po_ref="PO-1",
        invoice_date=date(2026, 3, 1),
        subtotal=Decimal("1.00"),
        tax_total=Decimal("0.00"),
        total=Decimal("1.00"),
        source_document_id=f"doc-{seq}",
        disposition="pending",
        ingest_seq=seq,
    )


Graph = tuple[Document, Job, Extraction]


def _graph(session: Session) -> Graph:
    ws = _workspace(session)
    document = _document(session, ws)
    job = _job(document)
    session.add(job)
    session.flush()
    extraction = _extraction(job)
    session.add(extraction)
    session.flush()
    return document, job, extraction


def _set(target: int, field: str, value: object) -> Callable[[Graph], None]:
    def mutate(graph: Graph) -> None:
        setattr(graph[target], field, value)

    return mutate


def _add_job(**fields: Any) -> Callable[[Graph], None]:
    def mutate(graph: Graph) -> None:
        session = Session.object_session(graph[0])
        assert session is not None
        session.add(_job(graph[0], **fields))

    return mutate


def _add_document_like(graph: Graph) -> None:
    session = Session.object_session(graph[0])
    assert session is not None
    session.add(
        Document(
            workspace_id=graph[0].workspace_id,
            sha256=graph[0].sha256,
            filename="again.pdf",
            media_type="application/pdf",
            size_bytes=1,
            pages=1,
            page_sizes=[],
            origin="upload",
        )
    )


def _add_extraction(**fields: Any) -> Callable[[Graph], None]:
    def mutate(graph: Graph) -> None:
        session = Session.object_session(graph[0])
        assert session is not None
        job = _job(graph[0], status="failed", error_code="x")
        session.add(job)
        session.flush()
        values = {**fields, "job_id": job.id}
        if "invoice_id" in fields:  # an accepted invoice, claimed by two extractions
            invoice = _invoice(graph[0].workspace_id)
            session.add(invoice)
            session.flush()
            graph[2].invoice_id = invoice.id
            values["invoice_id"] = invoice.id
        elif "job_id" in fields:
            values["job_id"] = graph[1].id
        session.add(_extraction(job, **values))

    return mutate


DOCUMENT, JOB, EXTRACTION = 0, 1, 2
DEMO_BAD_ROWS: list[tuple[str, Callable[[Graph], None]]] = [
    ("ck_document_origin_known", _set(DOCUMENT, "origin", "email")),
    ("ck_document_sha256_hex", _set(DOCUMENT, "sha256", "A" * 64)),
    ("ck_document_sha256_hex", _set(DOCUMENT, "sha256", "a" * 63)),
    ("ck_document_size_positive", _set(DOCUMENT, "size_bytes", 0)),
    ("ck_document_pages_positive", _set(DOCUMENT, "pages", 0)),
    ("uq_document_workspace_id_sha256", _add_document_like),
    ("ck_job_kind_known", _set(JOB, "kind", "payment")),
    ("ck_job_mode_known", _set(JOB, "mode", "auto")),
    ("ck_job_status_known", _set(JOB, "status", "paused")),
    ("ck_job_attempt_positive", _set(JOB, "attempt", 0)),
    ("ck_job_cost_non_negative", _set(JOB, "cost_usd", Decimal("-0.0000000001"))),
    ("ck_job_reserved_non_negative", _set(JOB, "reserved_usd", Decimal("-0.0000000001"))),
    ("ck_job_result_iff_succeeded", _set(JOB, "status", "succeeded")),
    ("ck_job_result_iff_succeeded", _set(JOB, "result_id", 1)),
    ("ck_job_error_iff_unsuccessful", _set(JOB, "status", "failed")),
    ("ck_job_error_iff_unsuccessful", _set(JOB, "error_code", "provider_error")),
    ("uq_job_active_target", _add_job(status="running")),  # one active job per target
    ("ck_extraction_mode_known", _set(EXTRACTION, "mode", "auto")),
    ("ck_extraction_tokens_non_negative", _set(EXTRACTION, "input_tokens", -1)),
    ("ck_extraction_cost_non_negative", _set(EXTRACTION, "cost_usd", Decimal("-1"))),
    ("uq_extraction_job_id", _add_extraction(job_id=0)),  # the first extraction's job
    ("uq_extraction_invoice_id", _add_extraction(invoice_id=0)),
]


def _charge(**fields: Any) -> LiveCharge:
    values: dict[str, Any] = {
        "job_id": 1,
        "reserved_usd": Decimal("0.003"),
        "amount_usd": Decimal("0.003"),
        "basis": "reserved",
        **fields,
    }
    return LiveCharge(**values)


CHARGE_BAD_ROWS: list[tuple[str, LiveCharge]] = [
    ("ck_live_charge_basis_known", _charge(basis="refunded")),
    ("ck_live_charge_amounts_non_negative", _charge(amount_usd=Decimal("-0.0001"))),
    ("ck_live_charge_amounts_non_negative", _charge(reserved_usd=Decimal("-0.0001"))),
    ("ck_live_charge_settled_iff_final", _charge(basis="usage")),  # settled, but no time
    ("uq_live_charge_job_id", _charge(job_id=0)),  # the job of the row added first
]
DEMO_TESTED = {
    name
    for name, _ in DEMO_BAD_ROWS
    if name != "uq_job_active_target"  # an index
} | {name for name, _ in CHARGE_BAD_ROWS}


def test_every_demo_constraint_rejects_a_bad_row(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        graph = _graph(session)
        for constraint, mutate in DEMO_BAD_ROWS:
            savepoint = session.begin_nested()
            mutate(graph)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()
            graph = (
                session.scalars(select(Document)).one(),
                session.scalars(select(Job)).one(),
                session.scalars(select(Extraction)).one(),
            )


def test_every_live_charge_constraint_rejects_a_bad_row(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        session.add(_charge(job_id=0))
        session.flush()
        for constraint, row in CHARGE_BAD_ROWS:
            savepoint = session.begin_nested()
            session.add(row)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()


def test_finished_jobs_do_not_block_a_new_one(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        document, job, _ = _graph(session)
        job.status, job.error_code = "failed", "provider_error"
        session.flush()
        session.add(_job(document, status="interrupted", error_code="interrupted", attempt=2))
        session.add(_job(document, attempt=3))  # active again: allowed, it is the only one
        session.flush()


def test_a_reference_into_another_workspace_is_refused(migrated_engine: Engine) -> None:
    """The composite foreign keys: the referenced row must be in the same workspace."""
    with Session(migrated_engine) as session, session.begin():
        a, b = _workspace(session, "A"), _workspace(session, "B")
        supplier_a = Supplier(workspace_id=a, name="Acme", tax_id="T1")
        session.add(supplier_a)
        session.flush()
        order_a = PurchaseOrder(
            workspace_id=a,
            po_number="PO-1",
            revision=1,
            supplier_id=supplier_a.id,
            order_date=date(2026, 1, 1),
        )
        invoice_a = _invoice(a, supplier_id=supplier_a.id)
        invoice_a.disposition = "approved"
        session.add_all([order_a, invoice_a])
        session.flush()
        document_a = _document(session, a)

        def outcome(**fields: Any) -> MatchOutcome:
            values: dict[str, Any] = {
                "invoice_id": invoice_a.id,
                "workspace_id": a,
                "status": "matched",
                "route": "clear",
                "reasons": [],
                "unmatched_items": [],
                "purchase_order_id": order_a.id,
                **fields,
            }
            return MatchOutcome(**values)

        candidate_b = Supplier(workspace_id=b, name="Other", tax_id="T9")
        session.add(candidate_b)
        session.flush()
        cross: list[tuple[str, Callable[[], object]]] = [
            (
                "fk_purchase_order_supplier_id_supplier",
                lambda: PurchaseOrder(
                    workspace_id=b,
                    po_number="PO-1",
                    revision=1,
                    supplier_id=supplier_a.id,
                    order_date=date(2026, 1, 1),
                ),
            ),
            ("fk_invoice_supplier_id_supplier", lambda: _invoice(b, supplier_id=supplier_a.id)),
            ("fk_match_outcome_invoice_id_invoice", lambda: outcome(workspace_id=b)),
            (
                "fk_match_outcome_supplier_candidate_id_supplier",
                lambda: outcome(
                    status="supplier_conflict",
                    route="manual_review",
                    reasons=["supplier_conflict"],
                    purchase_order_id=None,
                    supplier_candidate_id=candidate_b.id,
                ),
            ),
            ("fk_job_target_id_document", lambda: _job(document_a, workspace_id=b)),
        ]
        for constraint, row in cross:
            savepoint = session.begin_nested()
            session.add(row())
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()

        job_a = _job(document_a, status="failed", error_code="x")
        session.add(job_a)
        session.flush()
        invoice_b = _invoice(b, seq=2)
        session.add(invoice_b)
        session.flush()
        bad: list[tuple[str, dict[str, Any]]] = [
            ("fk_extraction_document_id_document", {"workspace_id": b}),  # document_a, in B
            ("fk_extraction_job_id_job", {"mode": "recorded"}),  # job_a ran rules
            ("fk_extraction_invoice_id_invoice", {"invoice_id": invoice_b.id}),  # from A
        ]
        for constraint, fields in bad:
            savepoint = session.begin_nested()
            session.add(_extraction(job_a, **fields))
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()


def test_deleting_a_workspace_removes_its_rows_only(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        _graph(session)
        kept = _graph(session)[0].workspace_id
        removed = session.scalars(select(Workspace.id).where(Workspace.id != kept)).one()
        removed_job = session.scalars(select(Job.id).where(Job.workspace_id == removed)).one()
        session.add(_charge(job_id=removed_job))  # the ledger has no foreign keys
    with Session(migrated_engine) as session, session.begin():
        session.delete(session.get_one(Workspace, removed))
    with Session(migrated_engine) as session:
        for model in (Document, Job, Extraction):
            assert session.scalars(select(model.workspace_id)).all() == [kept]
        assert session.scalars(select(LiveCharge.job_id)).all() == [removed_job]


def test_deleting_an_invoice_only_clears_the_extraction_link(migrated_engine: Engine) -> None:
    """``ON DELETE SET NULL (invoice_id)``: the composite key's workspace_id is kept."""
    with Session(migrated_engine) as session, session.begin():
        _, _, extraction = _graph(session)
        invoice = _invoice(extraction.workspace_id)
        session.add(invoice)
        session.flush()
        extraction.invoice_id = invoice.id
        ws = extraction.workspace_id
    with Session(migrated_engine) as session, session.begin():
        session.delete(session.scalars(select(Invoice)).one())
    with Session(migrated_engine) as session:
        stored = session.scalars(select(Extraction)).one()
        assert (stored.invoice_id, stored.workspace_id) == (None, ws)
        assert session.scalar(select(func.count()).select_from(Invoice)) == 0
