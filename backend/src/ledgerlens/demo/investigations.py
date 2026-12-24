"""Investigations in the demo (M7.3, ADR-0012): what may run, start a run, run it.

An investigation is the M5 investigation, unchanged: ``investigate_case`` over every exception
of one invoice routed to ``exceptions``, in the §6.2 order (a rejected duplicate supersedes the
quantity exception), with protocol ``m5-v4`` and the evaluation's limits. The demo only supplies
its inputs from the workspace and stores what it returns.

**The case, as matching saw it.** The invoice, the workspace's suppliers, PO revisions,
authorizations, goods receipts and the invoices before it (``ingest_seq``), and the workspace's
contracts, all read from the database. Records keep the case's own ids (``workspace.source_ids``),
so the evidence ids are the evaluation's; ``detect`` is re-run on them and must agree with the
stored outcome, or nothing runs. Retrieval searches the workspace's contracts only.

**Configurations and modes.** A: the rules, offline. B and C: a recording of the frozen dev-v4
run, replayed through today's code (``demo.recorded``), or the live model. Live mode needs an
armed server, the request's confirmation, and a reservation that fits the live budget, under the
same lock as live extraction; the reservation bounds every exception's token budget at the
higher of the two token prices, which the runner's own token budget enforces. A run is never
retried automatically, and a server restart marks an unfinished run ``interrupted``.
"""

import logging
from dataclasses import asdict, dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ledgerlens.db import models
from ledgerlens.demo.catalogue import INVESTIGATION
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.extraction import LIVE_MODEL
from ledgerlens.demo.jobs import LIVE_BUDGET_LOCK, live_budget
from ledgerlens.demo.recorded import (
    RECORDED_DATE,
    RECORDED_MODEL,
    RecordedProvider,
    RecordedRow,
    RecordingMismatch,
    check_replay,
)
from ledgerlens.demo.services import Services, exact_cost
from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.extraction.schema import Invoice
from ledgerlens.investigation.prompts import AgentRequest
from ledgerlens.investigation.protocol import CURRENT
from ledgerlens.investigation.providers import AgentProvider, ModelTurn
from ledgerlens.investigation.runner import Investigation, Limits, investigate_case
from ledgerlens.investigation.search import ChunkHit, ContractSearch, RetrieverSearch
from ledgerlens.investigation.tools import CaseContext
from ledgerlens.investigation.versions import ContractMeta
from ledgerlens.matching.match import detect, route
from ledgerlens.matching.repository import invoice_content, load_world
from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.retrieval.store import Config, Retriever

logger = logging.getLogger(__name__)

LIMITS = Limits()  # the evaluation's limits, unchanged (EVALUATION §7)
PROTOCOL = CURRENT  # m5-v4
ConfigName = Literal["A", "B", "C"]
ModeName = Literal["rules", "recorded", "live"]


def now() -> datetime:
    return datetime.now(UTC)


# --- the case, as matching saw it ----------------------------------------------------------


@dataclass(frozen=True)
class Subject:
    """An invoice that can be investigated, and its case."""

    workspace: models.Workspace
    invoice: models.Invoice
    case: CaseContext
    exceptions: dict[str, models.ExceptionRecord]  # by scenario
    dataset_case: str | None  # the recorded case it is, if it is one ("inv-001")


def _not_investigable(detail: str) -> DemoError:
    return DemoError("not_investigable", detail)


def _source(ids: dict[str, dict[str, str]], table: str, key: object, default: str) -> str:
    return ids.get(table, {}).get(str(key), default)


def _rates(invoice: Invoice) -> Invoice:
    """Tax rates as written (``0.18``), not at the column's scale (``0.1800``): equal values,
    but the text a model is shown must be the case's own (every dataset rate is normalised)."""
    return Invoice.model_validate(
        {
            **invoice.model_dump(),
            "lines": [
                {**line.model_dump(), "tax_rate": line.tax_rate.normalize()}
                for line in invoice.lines
            ],
        }
    )


def load_subject(session: Session, invoice_id: int) -> Subject:
    """The invoice and its case, or ``not_investigable`` with the reason."""
    row = session.get(models.Invoice, invoice_id)
    if row is None:
        raise DemoError("not_found", f"invoice {invoice_id} does not exist")
    workspace = session.get_one(models.Workspace, row.workspace_id)
    outcome = session.get(models.MatchOutcome, row.id)
    if workspace.as_of is None or workspace.demo_case_id is None:
        raise _not_investigable("this invoice is from before workspaces; load a demo case")
    if outcome is None:
        raise _not_investigable("this invoice is case history: it was never matched here")
    if outcome.route != "exceptions":
        raise _not_investigable(
            "only invoices routed to exceptions are investigated"
            if outcome.route == "clear"
            else "an invoice that needs manual review is never investigated (PRODUCT-SPEC §10)"
        )
    ids = workspace.source_ids or {}
    investigation_case = workspace.demo_case_id.startswith(f"{INVESTIGATION.name}/")
    if investigation_case and not ids:
        raise _not_investigable("this workspace predates contract loading. Load the case again")
    subject_case = workspace.demo_case_id.rsplit("/", 1)[-1]
    is_case_subject = bool(ids) and row.ingest_seq == workspace.subject_ingest_seq
    document_id = subject_case if is_case_subject else row.source_document_id
    sources: dict[int, str] = {
        invoice_id: source
        for invoice_id, source in session.execute(
            select(models.Invoice.id, models.Invoice.source_document_id).where(
                models.Invoice.workspace_id == workspace.id
            )
        )
    }
    stored = load_world(
        session, workspace_id=workspace.id, as_of=workspace.as_of, exclude_invoice_id=row.id
    )
    # Keep exactly the history available at acceptance, before remapping database ids.
    stored = replace(
        stored, invoices=tuple(p for p in stored.invoices if p.ingest_seq < row.ingest_seq)
    )
    world = replace(
        stored,
        suppliers=tuple(
            replace(s, id=_source(ids, "supplier", s.id, s.id)) for s in stored.suppliers
        ),
        purchase_orders=tuple(
            replace(
                po,
                id=_source(ids, "purchase_order", po.id, po.id),
                supplier_id=_source(ids, "supplier", po.supplier_id, po.supplier_id),
                lines=tuple(replace(ln, tax_rate=ln.tax_rate.normalize()) for ln in po.lines),
            )
            for po in stored.purchase_orders
        ),
        authorizations=tuple(
            replace(a, id=_source(ids, "authorization", a.id, a.id)) for a in stored.authorizations
        ),
        goods_receipts=tuple(
            replace(g, id=_source(ids, "goods_receipt", g.id, g.id)) for g in stored.goods_receipts
        ),
        invoices=tuple(  # the history matching saw: the invoices stored before this one
            replace(
                p,
                id=_source(ids, "invoice", p.id, sources[int(p.id)]),
                supplier_id=_source(ids, "supplier", p.supplier_id, p.supplier_id),
                invoice=_rates(p.invoice),
            )
            for p in stored.invoices
        ),
    )
    contracts = tuple(
        ContractMeta(
            c.contract_id,
            _source(ids, "supplier", c.supplier_id, str(c.supplier_id)),
            c.version,
            c.effective_from,
            c.signed_date,
        )
        for c in session.scalars(
            select(models.ContractVersion)
            .where(models.ContractVersion.workspace_id == workspace.id)
            .order_by(models.ContractVersion.id)
        )
    )
    if investigation_case and not contracts:
        raise _not_investigable(
            "this workspace has no investigation contracts. Load the case again"
        )
    accepted = invoice_content(row)
    content = _rates(accepted)
    match = detect(content, document_id=document_id, ingest_seq=row.ingest_seq, world=world)
    found = session.scalars(
        select(models.ExceptionRecord)
        .where(models.ExceptionRecord.invoice_id == row.id)
        .order_by(models.ExceptionRecord.id)
    ).all()
    by_scenario = {e.scenario: e for e in found}
    # The exception type alone cannot detect a changed amount or quantity. Compare
    # with the persisted match in its own id space, then expose the case ids to tools.
    check = detect(accepted, document_id=str(row.id), ingest_seq=row.ingest_seq, world=stored)
    routing = route(check)
    if (
        routing.route != outcome.route
        or list(routing.reasons) != outcome.reasons
        or check.status != outcome.status
        or list(check.unmatched_items) != outcome.unmatched_items
        or check.supplier_id != str(row.supplier_id)
        or check.purchase_order_id != str(outcome.purchase_order_id)
        or [(f.scenario, dict(f.evidence)) for f in check.findings]
        != [(e.scenario, e.evidence) for e in found]
        or route(match).route != outcome.route
        or [f.scenario for f in match.findings] != [e.scenario for e in found]
    ):
        raise _not_investigable("the workspace no longer reproduces this invoice's matching")
    case = CaseContext(document_id, row.ingest_seq, content, world, contracts, match)
    recorded_case = subject_case if is_case_subject and investigation_case else None
    return Subject(workspace, row, case, by_scenario, recorded_case)


# --- what may run ----------------------------------------------------------------------------


@dataclass(frozen=True)
class ModeOption:
    mode: ModeName
    available: bool
    reason: str | None = None


def options(services: Services, subject: Subject) -> dict[ConfigName, list[ModeOption]]:
    recordings = services.investigations
    out: dict[ConfigName, list[ModeOption]] = {"A": [ModeOption("rules", True)]}
    for config in ("B", "C"):
        recorded: ModeOption
        if subject.dataset_case is None or not recordings.available(subject.dataset_case, config):
            recorded = ModeOption(
                "recorded", False, "a recording exists only for the investigation dev cases"
            )
        elif subject.case.invoice != services.catalogue.investigation_invoice(subject.dataset_case):
            recorded = ModeOption(
                "recorded",
                False,
                "this invoice differs from the recorded input. Load the original case to replay it",
            )
        elif services.embedder().name != recordings.embedder:
            recorded = ModeOption(
                "recorded",
                False,
                f"the recording retrieved with {recordings.embedder}, which this server lacks",
            )
        else:
            recorded = ModeOption("recorded", True)
        live = (
            ModeOption("live", True)
            if services.live_armed
            else ModeOption("live", False, "live AI is off on this server")
        )
        out[config] = [recorded, live]
    return out


def live_reservation(services: Services, subject: Subject) -> Decimal:
    """The most a live run can cost: every investigated exception's whole token budget at the
    higher token price. The runner never lets an exception exceed its token budget."""
    try:
        price = services.live_price()
    except Exception:
        raise DemoError("provider_unavailable", "the live provider is not configured") from None
    rate = max(price.input_usd_per_mtok, price.output_usd_per_mtok)
    worst = exact_cost(Usage(LIMITS.token_budget, 0), replace(price, input_usd_per_mtok=rate))
    return worst * len(subject.exceptions)


# --- starting --------------------------------------------------------------------------------


def _runs(session: Session, invoice_id: int, config: str) -> Any:
    return select(models.InvestigationRun).where(
        models.InvestigationRun.invoice_id == invoice_id, models.InvestigationRun.config == config
    )


def start_investigation(
    session: Session,
    services: Services,
    invoice_id: int,
    config: ConfigName,
    mode: ModeName,
    *,
    confirm_live: bool = False,
    repeat_live: bool = False,
) -> tuple[models.InvestigationRun, bool]:
    """(run, created), in the caller's transaction; the caller commits, then schedules
    ``run_investigation`` for a created run."""
    if (config == "A") != (mode == "rules"):
        raise DemoError(
            "mode_unavailable", "configuration A runs the rules; B and C are recorded or live"
        )
    workspace_id = session.scalar(  # the workspace first: the lock order of delete_workspace
        select(models.Workspace.id)
        .join(models.Invoice, models.Invoice.workspace_id == models.Workspace.id)
        .where(models.Invoice.id == invoice_id)
        .with_for_update(read=True, of=models.Workspace)
    )
    if workspace_id is None:
        raise DemoError("not_found", f"invoice {invoice_id} does not exist")
    session.get(models.Invoice, invoice_id, with_for_update=True)
    subject = load_subject(session, invoice_id)
    active = session.scalars(
        _runs(session, invoice_id, config).where(
            models.InvestigationRun.status.in_(models.ACTIVE_JOB_STATUSES)
        )
    ).first()
    if active is not None:
        raise DemoError(
            "job_in_progress", f"configuration {config} is already running", job_id=active.id
        )
    done = session.scalars(
        _runs(session, invoice_id, config)
        .where(models.InvestigationRun.mode == mode, models.InvestigationRun.status == "succeeded")
        .order_by(models.InvestigationRun.id.desc())
    ).first()
    option = next(o for o in options(services, subject)[config] if o.mode == mode)
    reservation = Decimal("0")
    if mode != "live":
        if done is not None:
            return done, False  # deterministic: the same inputs give the same run
        if not option.available:
            raise DemoError("recording_unavailable", option.reason or "no recording")
    else:
        if not services.live_armed:
            raise DemoError(
                "live_disabled",
                "live AI is off: start the server with LEDGERLENS_LIVE_AI=armed and a budget",
            )
        if not confirm_live:
            raise DemoError(
                "live_confirmation_required",
                "a live investigation is a paid request: confirm it with confirm_live",
            )
        if done is not None and not repeat_live:
            raise DemoError(
                "live_result_exists",
                f"a live run of configuration {config} already succeeded; set repeat_live to "
                "pay for another",
                job_id=done.id,
            )
        reservation = _reserve_live(session, services, subject)
    attempt = session.scalar(
        select(func.count()).select_from(_runs(session, invoice_id, config).subquery())
    )
    run = models.InvestigationRun(
        workspace_id=subject.workspace.id,
        invoice_id=invoice_id,
        config=config,
        mode=mode,
        status="queued",
        attempt=(attempt or 0) + 1,
        protocol=PROTOCOL.name,
        model={"rules": None, "recorded": RECORDED_MODEL, "live": LIVE_MODEL}[mode],
        embedder=services.embedder().name,
        recorded_from=services.investigations.source if mode == "recorded" else None,
        reserved_usd=reservation,
        cost_usd=reservation,
    )
    try:
        with session.begin_nested():
            session.add(run)
            session.flush()
    except IntegrityError:  # the partial unique index: a concurrent request won
        raise DemoError("job_in_progress", f"configuration {config} is already running") from None
    if mode == "live":
        session.add(
            models.LiveCharge(
                run_id=run.id, reserved_usd=reservation, amount_usd=reservation, basis="reserved"
            )
        )
    return run, True


def _reserve_live(session: Session, services: Services, subject: Subject) -> Decimal:
    reservation = live_reservation(services, subject)
    session.execute(select(func.pg_advisory_xact_lock(LIVE_BUDGET_LOCK)))
    budget = live_budget(session, services.settings.live_budget_usd)
    if budget.overrun:
        raise DemoError(
            "budget_exhausted",
            "a previous live call exceeded its reservation. Live requests are blocked.",
        )
    if not budget.fits(reservation):
        raise DemoError(
            "budget_exhausted",
            f"up to {reservation} USD for this run. {budget.remaining} USD of the live budget "
            "remains",
        )
    return reservation


# --- running ---------------------------------------------------------------------------------


class _NoContracts:
    """The search of a workspace without contracts (the matching cases): nothing to retrieve."""

    def search(
        self, config: Config, query: str, k: int, scope: frozenset[tuple[str, str]]
    ) -> list[ChunkHit]:
        return []


def _search(session: Session, services: Services, workspace_id: int) -> ContractSearch:
    embedder = services.embedder()
    chunks = session.scalar(
        select(func.count())
        .select_from(models.ContractChunk)
        .join(models.ContractVersion)
        .where(
            models.ContractVersion.workspace_id == workspace_id,
            models.ContractChunk.embedding_model == embedder.name,
        )
    )
    if not chunks:
        contracts = session.scalar(
            select(func.count())
            .select_from(models.ContractVersion)
            .where(models.ContractVersion.workspace_id == workspace_id)
        )
        if contracts:
            raise DemoError(
                "investigation_unavailable",
                f"this workspace's contracts were indexed with another embedder than "
                f"{embedder.name}: load the case again",
            )
        return _NoContracts()
    return RetrieverSearch(Retriever(session, embedder, workspace_id=workspace_id))


def _verify_replay_inputs(session: Session, services: Services, subject: Subject) -> None:
    """C's first request contains identifiers. Its later trace stores ids, not values.
    Verify the actual inputs before using any recorded turn, including after enqueueing.
    Only the verified development runtime files are consulted.
    """
    case = subject.case
    catalogue = services.catalogue
    demo = catalogue.get(subject.workspace.demo_case_id or "")
    if demo is None or demo.source != "investigation" or demo.case != case.document_id:
        raise RecordingMismatch("the investigation case differs")
    original = catalogue.load(demo)
    if (
        case.invoice != catalogue.investigation_invoice(demo.case)
        or case.ingest_seq != original.ingest_seq
        or case.world != original.world
    ):
        raise RecordingMismatch("the invoice or its matching records differ")
    contracts = catalogue.contracts(demo, original.world)
    expected_meta = tuple(
        ContractMeta(
            c.record.contract_id,
            c.supplier_id,
            c.record.version,
            c.record.effective_from,
            c.record.signed_date,
        )
        for c in contracts
    )
    expected = {
        (c.record.contract_id, c.record.version, chunk.clause): chunk.text
        for c in contracts
        for chunk in chunk_contract(c.record.text)
    }
    version, part = models.ContractVersion, models.ContractChunk
    actual = {
        (contract, revision, clause): text
        for contract, revision, clause, text in session.execute(
            select(version.contract_id, version.version, part.clause, part.text)
            .select_from(part)
            .join(version)
            .where(version.workspace_id == subject.workspace.id)
        )
    }
    if case.contracts != expected_meta or actual != expected:
        raise RecordingMismatch("the contract versions or clause text differ")


@dataclass
class _Metered:
    """A live provider that counts what it is charged as it goes, so a crash later in the run
    still charges what the provider reported (and an uncertain failure its reservation)."""

    inner: AgentProvider
    usage: Usage = field(default_factory=Usage)
    basis: str = "not_billed"

    @property
    def name(self) -> str:
        return self.inner.name

    @property
    def model(self) -> str:
        return self.inner.model

    @property
    def deterministic(self) -> bool:
        return self.inner.deterministic

    def reserve(self, request: AgentRequest) -> Usage:
        return self.inner.reserve(request)

    def respond(self, request: AgentRequest) -> ModelTurn:
        reserved = self.inner.reserve(request)
        try:
            turn = self.inner.respond(request)
        except ProviderError as error:
            if error.usage is not None:
                self._add(error.usage)
            elif error.billing == "unknown":
                self._add(reserved)
                self.basis = "unknown"
            raise
        except Exception:
            # E.g. decoding an invalid response after sending. Keep previous charges
            # and reserve this attempt, without treating it as reported usage.
            self._add(reserved)
            self.basis = "unknown"
            raise
        self._add(turn.usage)
        return turn

    def _add(self, usage: Usage) -> None:
        if self.basis != "unknown":
            self.basis = "usage"
        self.usage = Usage(
            self.usage.input_tokens + usage.input_tokens,
            self.usage.output_tokens + usage.output_tokens,
        )


def _trace(investigation: Investigation) -> list[dict[str, Any]]:
    """The trace, each successful step with what its tool returned (the toolbox keeps the
    results of successful calls, in order)."""
    results = iter(investigation.toolbox.results)
    out = []
    for entry in investigation.toolbox.trace:
        step = asdict(entry)
        step["result"] = next(results)[1] if entry.status == "ok" else None
        out.append(step)
    return out


def _recorded_summary(row: RecordedRow, services: Services) -> dict[str, Any]:
    data = row.data
    price = services.investigations.price
    cost = sum(
        (exact_cost(Usage(r["input_tokens"], r["output_tokens"]), price) for r in data["requests"]),
        Decimal("0"),
    )
    return {
        "date": RECORDED_DATE,
        "model": RECORDED_MODEL,
        "final_label": data["final_label"],
        "raw_label": data["raw_label"],
        "cause": data["cause"],
        "model_calls": data["model_calls"],
        "input_tokens": data["input_tokens"],
        "output_tokens": data["output_tokens"],
        "cost_usd": str(cost),
    }


def _finish(
    factory: sessionmaker[Session],
    run_id: int,
    *,
    error: DemoError | None = None,
    charge: tuple[Decimal, str] | None = None,
    results: list[dict[str, Any]] | None = None,
) -> None:
    with factory() as session, session.begin():
        run = session.get(models.InvestigationRun, run_id, with_for_update=True)
        if run is None or run.status != "running":
            return
        if run.mode == "live":
            amount, basis = charge if charge is not None else (run.reserved_usd, "unknown")
            ledger = session.scalars(
                select(models.LiveCharge)
                .where(models.LiveCharge.run_id == run.id)
                .with_for_update()
            ).one()
            ledger.amount_usd, ledger.basis, ledger.settled_at = amount, basis, now()
            run.cost_usd = amount
            if amount > run.reserved_usd:
                logger.warning(
                    "live cost exceeded its reservation",
                    extra={
                        "run_id": run.id,
                        "reserved": str(run.reserved_usd),
                        "cost": str(amount),
                    },
                )
        else:
            run.cost_usd = Decimal("0")
        run.finished_at = now()
        if results is not None:
            for position, values in enumerate(results, 1):
                session.add(models.Recommendation(run_id=run.id, position=position, **values))
            run.status = "succeeded"
        else:
            if error is None:
                raise ValueError("a run finishes with results or an error")
            run.status, run.error_code, run.error_detail = "failed", error.code, error.detail[:500]


def run_investigation(services: Services, run_id: int) -> None:
    """Run one queued investigation to a terminal state. Never raises."""
    factory = services.session_factory
    with factory() as session, session.begin():
        run = session.get(models.InvestigationRun, run_id, with_for_update=True)
        if run is None or run.status != "queued":
            return
        run.status, run.started_at = "running", now()
        config, mode, invoice_id = run.config, run.mode, run.invoice_id
    metered: _Metered | None = None

    def charge() -> tuple[Decimal, str]:
        if metered is None or metered.basis == "not_billed":
            return Decimal("0"), "not_billed"
        return exact_cost(metered.usage, price), metered.basis

    try:
        with factory() as session, session.begin():
            subject = load_subject(session, invoice_id)
            search = _search(session, services, subject.workspace.id)
            provider: AgentProvider | None = None
            recorded: dict[str, RecordedRow] = {}
            if mode == "recorded":
                if subject.dataset_case is None:
                    raise DemoError("recording_unavailable", "this invoice has no recording")
                _verify_replay_inputs(session, services, subject)
                rows = services.investigations.rows(subject.dataset_case, config)
                recorded = {r.exception_id: r for r in rows}
                provider = RecordedProvider(config, recorded)
            elif mode == "live":
                try:
                    price = services.live_price()
                    metered = _Metered(services.live_agent_provider())
                except Exception:  # a missing API key: never echo the cause
                    raise DemoError(
                        "provider_unavailable", "the live provider is not configured"
                    ) from None
                provider = metered
            seen: list[Investigation] = []
            recs = investigate_case(
                config,  # type: ignore[arg-type]
                subject.case,
                search=search,
                provider=provider,
                limits=LIMITS,
                protocol=PROTOCOL,
                observe=seen.append,
            )
            if mode == "recorded" and {rec.exception_id for rec in recs} != set(recorded):
                raise RecordingMismatch("the set of exceptions differs from the recording")
            done = {i.exception.exception_id: i for i in seen}
            results = []
            for rec in recs:
                investigation = done.get(rec.exception_id)
                trace = _trace(investigation) if investigation is not None else []
                row = recorded.get(rec.exception_id)
                if mode == "recorded":
                    if row is None:
                        raise RecordingMismatch(f"{rec.exception_id} was not recorded")
                    check_replay(rec, trace, row)
                record = asdict(rec)
                record["trace"] = trace
                results.append(
                    {
                        "exception_id": subject.exceptions[rec.scenario].id,
                        "exception_key": rec.exception_id,
                        "final_label": rec.final_label,
                        "superseded": rec.superseded,
                        "record": record,
                        "evidence": [asdict(c) for c in investigation.toolbox.ledger.records()]
                        if investigation is not None
                        else [],
                        "recorded": _recorded_summary(row, services) if row is not None else None,
                    }
                )
    except DemoError as error:
        _finish(factory, run_id, error=error, charge=charge())
    except RecordingMismatch as error:
        failure = DemoError("recording_mismatch", f"the recording was not replayed: {error}")
        _finish(factory, run_id, error=failure, charge=charge())
    except Exception as error:
        logger.error(
            "investigation run failed", extra={"run_id": run_id, "error": type(error).__name__}
        )
        failure = DemoError("internal_error", "the investigation failed unexpectedly")
        _finish(factory, run_id, error=failure, charge=charge())
    else:
        try:
            _finish(factory, run_id, charge=charge(), results=results)
        except Exception as error:
            logger.error(
                "storing an investigation failed",
                extra={"run_id": run_id, "error": type(error).__name__},
            )
            failure = DemoError("internal_error", "the investigation could not be stored")
            _finish(factory, run_id, error=failure, charge=charge())
