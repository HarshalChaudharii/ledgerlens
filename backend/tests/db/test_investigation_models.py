"""M7.3 investigation tables in the database (`pnpm run check:db`).

Every CHECK and UNIQUE constraint of ``investigation_run``, ``recommendation`` and the new
``contract_version`` and ``live_charge`` columns rejects a bad row; at most one run per invoice
and configuration is active; a workspace's contracts belong to one of its own suppliers; deleting
a workspace removes its runs, recommendations and contracts, and never the evaluation corpus."""

from collections.abc import Callable
from datetime import date
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import Engine, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledgerlens.db.models import (
    ContractVersion,
    ExceptionRecord,
    InvestigationRun,
    Invoice,
    LiveCharge,
    Recommendation,
    Supplier,
    Workspace,
)

pytestmark = pytest.mark.postgres


def _workspace(session: Session) -> int:
    workspace = Workspace(title="W", demo_case_id="d/c", as_of=date(2026, 4, 1))
    session.add(workspace)
    session.flush()
    return workspace.id


def _invoice(session: Session, ws: int) -> Invoice:
    invoice = Invoice(
        workspace_id=ws,
        invoice_number="INV-1",
        supplier_name="Acme",
        po_ref="PO-1",
        invoice_date=date(2026, 3, 1),
        subtotal=Decimal("1.00"),
        tax_total=Decimal("0.00"),
        total=Decimal("1.00"),
        source_document_id="doc-1",
        disposition="pending",
        ingest_seq=1,
    )
    session.add(invoice)
    session.flush()
    return invoice


def _run(invoice: Invoice, **fields: Any) -> InvestigationRun:
    values: dict[str, Any] = {
        "workspace_id": invoice.workspace_id,
        "invoice_id": invoice.id,
        "config": "A",
        "mode": "rules",
        "status": "queued",
        "attempt": 1,
        "protocol": "m5-v4",
        "embedder": "hash-v1",
        "reserved_usd": Decimal("0"),
        "cost_usd": Decimal("0"),
        **fields,
    }
    return InvestigationRun(**values)


def _recommendation(run: InvestigationRun, exception: ExceptionRecord, **fields: Any) -> Any:
    values: dict[str, Any] = {
        "run_id": run.id,
        "exception_id": exception.id,
        "position": 1,
        "exception_key": "EX-doc-1-price",
        "final_label": "approve",
        "superseded": False,
        "record": {},
        "evidence": [],
        **fields,
    }
    return Recommendation(**values)


Graph = tuple[InvestigationRun, Recommendation, ExceptionRecord]


def _graph(session: Session) -> Graph:
    invoice = _invoice(session, _workspace(session))
    exception = ExceptionRecord(invoice_id=invoice.id, scenario="price_discrepancy", evidence={})
    run = _run(invoice, status="succeeded")
    session.add_all([exception, run])
    session.flush()
    recommendation = _recommendation(run, exception)
    session.add(recommendation)
    session.flush()
    return run, recommendation, exception


def _set(target: int, field: str, value: object) -> Callable[[Graph], None]:
    def mutate(graph: Graph) -> None:
        setattr(graph[target], field, value)

    return mutate


def _set_many(target: int, **values: object) -> Callable[[Graph], None]:
    def mutate(graph: Graph) -> None:
        for field, value in values.items():
            setattr(graph[target], field, value)

    return mutate


def _second_recommendation(*, same_exception: bool) -> Callable[[Graph], None]:
    """A second recommendation in the run: for the same exception (at another position), or
    for another exception at the same position."""

    def mutate(graph: Graph) -> None:
        run, _, exception = graph
        session = Session.object_session(run)
        assert session is not None
        if same_exception:
            session.add(_recommendation(run, exception, position=2))
            return
        other = ExceptionRecord(
            invoice_id=run.invoice_id, scenario="quantity_discrepancy", evidence={}
        )
        session.add(other)
        session.flush()
        session.add(_recommendation(run, other, position=1))

    return mutate


def _bad_recommendation(**fields: object) -> Callable[[Graph], None]:
    """A new recommendation, for another exception of the run, with a bad field. Existing
    recommendations cannot be updated at all (migration 0009: test_review_models)."""

    def mutate(graph: Graph) -> None:
        run = graph[0]
        session = Session.object_session(run)
        assert session is not None
        other = ExceptionRecord(
            invoice_id=run.invoice_id, scenario="quantity_discrepancy", evidence={}
        )
        session.add(other)
        session.flush()
        session.add(_recommendation(run, other, **{"position": 2, **fields}))

    return mutate


RUN = 0
BAD_ROWS: list[tuple[str, Callable[[Graph], None]]] = [
    ("ck_investigation_run_config_known", _set_many(RUN, config="D", mode="live")),
    ("ck_investigation_run_mode_known", _set_many(RUN, config="B", mode="auto")),
    ("ck_investigation_run_status_known", _set(RUN, "status", "done")),
    ("ck_investigation_run_rules_iff_a", _set(RUN, "mode", "recorded")),  # A is rules only
    ("ck_investigation_run_rules_iff_a", _set(RUN, "config", "B")),  # B and C use a model
    ("ck_investigation_run_attempt_positive", _set(RUN, "attempt", 0)),
    ("ck_investigation_run_usd_non_negative", _set(RUN, "cost_usd", Decimal("-1"))),
    ("ck_investigation_run_usd_non_negative", _set(RUN, "reserved_usd", Decimal("-1"))),
    ("ck_investigation_run_error_iff_unsuccessful", _set(RUN, "status", "failed")),
    ("ck_investigation_run_error_iff_unsuccessful", _set(RUN, "error_code", "x")),
    ("ck_recommendation_final_label_known", _bad_recommendation(final_label="pay")),
    ("ck_recommendation_label_unless_superseded", _bad_recommendation(superseded=True)),
    ("ck_recommendation_label_unless_superseded", _bad_recommendation(final_label=None)),
    ("ck_recommendation_position_positive", _bad_recommendation(position=0)),
    ("uq_recommendation_run_id_exception_id", _second_recommendation(same_exception=True)),
    ("uq_recommendation_run_id_position", _second_recommendation(same_exception=False)),
]


def _charge(**fields: Any) -> LiveCharge:
    values: dict[str, Any] = {
        "job_id": None,
        "run_id": 1,
        "reserved_usd": Decimal("0.01"),
        "amount_usd": Decimal("0.01"),
        "basis": "reserved",
        **fields,
    }
    return LiveCharge(**values)


CHARGE_BAD_ROWS: list[tuple[str, LiveCharge]] = [
    ("ck_live_charge_one_owner", _charge(job_id=5)),  # both an extraction and a run
    ("ck_live_charge_one_owner", _charge(run_id=None)),  # neither
    ("uq_live_charge_run_id", _charge(run_id=0)),  # the run of the row added first
]

INVESTIGATION_TESTED = (
    {name for name, _ in BAD_ROWS}
    | {name for name, _ in CHARGE_BAD_ROWS}
    | {
        "ck_contract_version_supplier_iff_workspace",
        "uq_contract_version_workspace_id_contract_id_version",
    }  # test_workspace_contracts_belong_to_their_workspace
)


def test_every_investigation_constraint_rejects_a_bad_row(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        graph = _graph(session)
        for constraint, mutate in BAD_ROWS:
            savepoint = session.begin_nested()
            mutate(graph)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()
            graph = (
                session.scalars(select(InvestigationRun)).one(),
                session.scalars(select(Recommendation)).one(),
                session.scalars(
                    select(ExceptionRecord).where(ExceptionRecord.id == graph[2].id)
                ).one(),
            )


def test_every_run_charge_constraint_rejects_a_bad_row(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        session.add(_charge(run_id=0))
        session.flush()
        for constraint, row in CHARGE_BAD_ROWS:
            savepoint = session.begin_nested()
            session.add(row)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()


def test_one_active_run_per_invoice_and_configuration(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        invoice = _invoice(session, _workspace(session))
        session.add(_run(invoice))
        session.flush()
        session.add(_run(invoice, config="B", mode="recorded"))  # another configuration
        session.add(_run(invoice, status="succeeded", attempt=2))  # a finished one
        session.flush()
        savepoint = session.begin_nested()
        session.add(_run(invoice, status="running", attempt=3))
        with pytest.raises(IntegrityError, match="uq_investigation_run_active"):
            session.flush()
        savepoint.rollback()


def _contract(
    workspace_id: int | None, supplier_id: int | None, version: str = "base"
) -> ContractVersion:
    return ContractVersion(
        workspace_id=workspace_id,
        supplier_id=supplier_id,
        contract_id="C-77",
        supplier_name="Acme",
        version=version,
        effective_from=date(2026, 2, 1),
        signed_date=date(2026, 1, 20),
        text="2. Price schedule",
    )


def test_workspace_contracts_belong_to_their_workspace(migrated_engine: Engine) -> None:
    with Session(migrated_engine) as session, session.begin():
        ws, other = _workspace(session), _workspace(session)
        supplier = Supplier(workspace_id=ws, name="Acme")
        foreign = Supplier(workspace_id=other, name="Acme")
        session.add_all([supplier, foreign])
        session.flush()
        session.add_all([_contract(ws, supplier.id), _contract(None, None)])  # the same key
        session.add(_contract(other, foreign.id))  # in another workspace
        session.flush()
        for constraint, row in [
            ("ck_contract_version_supplier_iff_workspace", _contract(ws, None)),
            ("ck_contract_version_supplier_iff_workspace", _contract(None, supplier.id)),
            ("fk_contract_version_supplier_id_supplier", _contract(ws, foreign.id, "A1")),
            ("uq_contract_version_workspace_id_contract_id_version", _contract(ws, supplier.id)),
            ("uq_contract_version_workspace_id_contract_id_version", _contract(None, None)),
        ]:
            savepoint = session.begin_nested()
            session.add(row)
            with pytest.raises(IntegrityError, match=constraint):
                session.flush()
            savepoint.rollback()


def test_deleting_a_workspace_removes_its_investigations_and_contracts(
    migrated_engine: Engine,
) -> None:
    with Session(migrated_engine) as session, session.begin():
        run, _, _ = _graph(session)
        supplier = Supplier(workspace_id=run.workspace_id, name="Acme")
        session.add(supplier)
        session.flush()
        session.add_all([_contract(run.workspace_id, supplier.id), _contract(None, None)])
        session.add(_charge(run_id=run.id))
        session.flush()
        session.delete(session.get_one(Workspace, run.workspace_id))
    with Session(migrated_engine) as session:
        for model in (InvestigationRun, Recommendation):
            assert session.scalar(select(func.count()).select_from(model)) == 0
        corpus = session.scalars(select(ContractVersion)).all()
        assert [c.workspace_id for c in corpus] == [None]  # the evaluation corpus stays
        assert session.scalar(select(func.count()).select_from(LiveCharge)) == 1  # never refunded
