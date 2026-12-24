"""Background extraction jobs (M7.1, ADR-0012): start, run, interrupt.

**Starting** (``start_extraction``, in the request's transaction, with the document row locked):
- an active (queued or running) job for the document is refused: ``job_in_progress``, with its
  id. A partial unique index enforces the same rule in the database;
- a deterministic mode (rules, recorded) that already succeeded is not run again: the earlier
  job is returned, so a repeated click never duplicates work;
- recorded mode needs a verified recording of this exact document (``recording_unavailable``);
- live mode needs an armed server (``live_disabled``), the request's explicit confirmation
  (``live_confirmation_required``), ``repeat_live`` if a live result already exists
  (``live_result_exists``), and a reservation, the provider's estimate at exact
  cost, that fits the remaining live budget (``budget_exhausted``). The budget check and the
  reservation hold a transaction-level advisory lock, so two requests cannot both spend it.

**Running** (``run_job``, a FastAPI background task on the threadpool, with its own sessions):
the job moves queued -> running -> succeeded or failed, and always ends in a terminal state
unless the process dies; then ``interrupt_active_jobs`` marks it ``interrupted`` at the next
startup. A job is never resumed or retried automatically: a retry is a new request.

**Live cost:** a live job holds its reservation while it runs. Afterwards it is charged the
actual cost as soon as the provider reports usage, even if a later step (validation, field
location, storing the result) fails; nothing if the request was refused before generation; and
the whole reservation if the outcome is unknown. An actual cost above the reservation is charged
in full and logged; the remaining budget then refuses further requests. The live budget is the
sum of the ``live_charge`` ledger, which has no foreign keys: deleting a workspace never gives
money back, and a server restart turns open reservations into charges (outcome unknown).
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, NamedTuple

from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from ledgerlens.db.models import (
    ACTIVE_JOB_STATUSES,
    Document,
    Extraction,
    InvestigationRun,
    Job,
    LiveCharge,
    Workspace,
)
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.extraction import Outcome, locate_fields, outcome_from_live, run_rules
from ledgerlens.demo.pdfium_lock import PDFIUM
from ledgerlens.demo.serialise import invoice_json, normalisation_json, validation_json
from ledgerlens.demo.services import Services, exact_cost
from ledgerlens.evaluation.providers import ProviderError
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import ValidationResult

logger = logging.getLogger(__name__)

LIVE_BUDGET_LOCK = 7_120_001  # pg_advisory_xact_lock key for the live budget
DETERMINISTIC = ("rules", "recorded")


def now() -> datetime:
    return datetime.now(UTC)


Charge = tuple[Decimal, str]  # (amount, basis): see ``LiveCharge``


class LiveBudget(NamedTuple):
    spent: Decimal
    remaining: Decimal
    overrun: bool

    def fits(self, estimate: Decimal) -> bool:
        return self.remaining > 0 and estimate <= self.remaining


def live_budget(session: Session, cap: Decimal) -> LiveBudget:
    """Use the same ledger snapshot for charges and the overrun stop.

    Once an estimate has been exceeded it cannot be trusted to bound the next call.
    Keep actual spend exact and make the spendable balance zero, even after a restart.
    """
    total, exceeded = session.execute(
        select(
            func.sum(LiveCharge.amount_usd),
            func.bool_or(LiveCharge.amount_usd > LiveCharge.reserved_usd),
        )
    ).one()
    spent = total if total is not None else Decimal("0")
    remaining = Decimal("0") if exceeded else max(cap - spent, Decimal("0"))
    return LiveBudget(spent, remaining, bool(exceeded))


def live_estimate(services: Services, document: Document) -> Decimal:
    """The estimated cost of one live extraction of ``document``: computed locally from the
    PDF, never by a paid request. Raises ``provider_unavailable`` if live AI is not set up."""
    try:
        provider = services.live_provider()
        price = services.live_price()
    except Exception:  # a missing API key, an unknown model: never echo the cause
        raise DemoError("provider_unavailable", "the live provider is not configured") from None
    pdf = services.store.read(document.sha256)
    with PDFIUM:
        usage = provider.estimate(pdf)
    return exact_cost(usage, price)


def _active(session: Session, document_id: int) -> Job | None:
    return session.scalars(
        select(Job).where(
            Job.kind == "extraction",
            Job.target_id == document_id,
            Job.status.in_(ACTIVE_JOB_STATUSES),
        )
    ).first()


def _succeeded(session: Session, document_id: int, mode: str) -> Job | None:
    return session.scalars(
        select(Job)
        .where(
            Job.kind == "extraction",
            Job.target_id == document_id,
            Job.mode == mode,
            Job.status == "succeeded",
        )
        .order_by(Job.id.desc())
    ).first()


def _reserve_live(session: Session, services: Services, document: Document) -> Decimal:
    reservation = live_estimate(services, document)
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
            f"estimated cost {reservation} USD. {budget.remaining} USD of the live budget remains",
        )
    return reservation


def start_extraction(
    session: Session,
    services: Services,
    document_id: int,
    mode: str,
    *,
    confirm_live: bool = False,
    repeat_live: bool = False,
) -> tuple[Job, bool]:
    """(job, created). Runs in the caller's transaction; the caller commits, then schedules
    ``run_job`` for a created job."""
    # DELETE locks the workspace, then its documents. The job FK also locks the workspace
    # during INSERT, so take the shared parent lock first, including for offline modes.
    workspace_id = session.scalar(
        select(Workspace.id)
        .join(Document, Document.workspace_id == Workspace.id)
        .where(Document.id == document_id)
        .with_for_update(read=True, of=Workspace)
    )
    if workspace_id is None:
        raise DemoError("not_found", f"document {document_id} does not exist")
    document = session.scalars(
        select(Document)
        .where(Document.id == document_id, Document.workspace_id == workspace_id)
        .with_for_update()
    ).one_or_none()
    if document is None:
        raise DemoError("not_found", f"document {document_id} does not exist")
    active = _active(session, document.id)
    if active is not None:
        raise DemoError(
            "job_in_progress", "an extraction of this document is in progress", job_id=active.id
        )
    reservation = Decimal("0")
    if mode in DETERMINISTIC:
        done = _succeeded(session, document.id, mode)
        if done is not None:
            return done, False
        if mode == "recorded" and not services.recordings.available(document.sha256):
            raise DemoError(
                "recording_unavailable",
                "no recorded extraction exists for this exact document; use rules or live",
            )
    else:
        if not services.live_armed:
            raise DemoError(
                "live_disabled",
                "live AI is off: start the server with LEDGERLENS_LIVE_AI=armed and a budget",
            )
        if not confirm_live:
            raise DemoError(
                "live_confirmation_required",
                "a live extraction is a paid request: confirm it with confirm_live",
            )
        done = _succeeded(session, document.id, "live")
        if done is not None and not repeat_live:
            raise DemoError(
                "live_result_exists",
                "a live extraction of this document already succeeded; set repeat_live to pay "
                "for another",
                job_id=done.id,
            )
        reservation = _reserve_live(session, services, document)
    attempt = session.scalar(
        select(func.count())
        .select_from(Job)
        .where(Job.kind == "extraction", Job.target_id == document.id, Job.mode == mode)
    )
    job = Job(
        workspace_id=document.workspace_id,
        kind="extraction",
        target_id=document.id,
        mode=mode,
        status="queued",
        attempt=(attempt or 0) + 1,
        reserved_usd=reservation,
        cost_usd=reservation,
    )
    try:
        with session.begin_nested():
            session.add(job)
            session.flush()
    except IntegrityError:  # the partial unique index: a concurrent request won
        raise DemoError(
            "job_in_progress", "an extraction of this document is in progress"
        ) from None
    if mode == "live":  # recorded under the budget lock, in the same transaction as the job
        session.add(
            LiveCharge(
                job_id=job.id, reserved_usd=reservation, amount_usd=reservation, basis="reserved"
            )
        )
    return job, True


# --- running -------------------------------------------------------------------------------


def _finish(
    session_factory: sessionmaker[Session],
    job_id: int,
    *,
    error: DemoError | None = None,
    charge: Charge | None = None,
    extraction: dict[str, Any] | None = None,
) -> None:
    """Record the job's end, and for a live job its charge, in one transaction."""
    with session_factory() as session, session.begin():
        job = session.get(Job, job_id, with_for_update=True)
        if job is None or job.status != "running":
            return
        if job.mode == "live":
            amount, basis = charge if charge is not None else (job.reserved_usd, "unknown")
            ledger = session.scalars(
                select(LiveCharge).where(LiveCharge.job_id == job.id).with_for_update()
            ).one()
            ledger.amount_usd, ledger.basis, ledger.settled_at = amount, basis, now()
            job.cost_usd = amount
            if amount > job.reserved_usd:
                logger.warning(
                    "live cost exceeded its reservation",
                    extra={
                        "job_id": job.id,
                        "reserved": str(job.reserved_usd),
                        "cost": str(amount),
                    },
                )
        else:
            job.cost_usd = Decimal("0")
        job.finished_at = now()
        if extraction is not None:
            row = Extraction(
                workspace_id=job.workspace_id,
                document_id=job.target_id,
                job_id=job.id,
                mode=job.mode,
                **extraction,
            )
            session.add(row)
            session.flush()
            job.status, job.result_id = "succeeded", row.id
        else:
            if error is None:
                raise ValueError("a job finishes with an extraction or an error")
            job.status, job.error_code, job.error_detail = "failed", error.code, error.detail[:500]


def _extraction_fields(
    outcome: Outcome, invoice: Invoice | None, result: ValidationResult, pdf: bytes
) -> dict[str, Any]:
    return {
        "extractor": outcome.extractor,
        "prompt_version": outcome.prompt_version,
        "text_source": outcome.text_source,
        "request_sha256": outcome.request_sha256,
        "raw_output": outcome.raw,
        "normalisation": normalisation_json(outcome.normalised()[1]),
        "invoice": invoice_json(invoice) if invoice is not None else None,
        "validation": validation_json(result),
        "locations": locate_fields(pdf, invoice) if invoice is not None else {},
        "input_tokens": outcome.usage.input_tokens,
        "output_tokens": outcome.usage.output_tokens,
        "cost_usd": outcome.cost_usd,
        "recorded_from": outcome.recorded_from,
        "edited_fields": [],
    }


def run_job(services: Services, job_id: int) -> None:
    """Run one queued extraction job to a terminal state. Never raises."""
    factory = services.session_factory
    with factory() as session, session.begin():
        job = session.get(Job, job_id, with_for_update=True)
        if job is None or job.status != "queued":
            return
        job.status, job.started_at = "running", now()
        mode, reservation = job.mode, job.cost_usd
        sha256 = session.get_one(Document, job.target_id).sha256
    called = False
    known: Charge | None = None  # set as soon as the provider reports usage

    def charge() -> Charge:
        if known is not None:
            return known
        return (reservation, "unknown") if called else (Decimal("0"), "not_billed")

    try:
        pdf = services.store.read(sha256)
        if mode == "rules":
            outcome = run_rules(pdf, services.tesseract)
        elif mode == "recorded":
            outcome = services.recordings.replay(pdf, sha256)
        else:
            provider = services.live_provider()
            price = services.live_price()
            called = True
            response = provider.extract(pdf)
            known = (exact_cost(response.usage, price), "usage")
            outcome = outcome_from_live(provider, response, known[0])
        invoice, result = outcome.parsed()
        fields = _extraction_fields(outcome, invoice, result, pdf)
    except DemoError as error:
        _finish(factory, job_id, error=error, charge=charge())
    except ProviderError as error:
        if error.billing == "not_billed":
            known = (Decimal("0"), "not_billed")
        elif error.billing == "billed" and error.usage is not None:
            known = (exact_cost(error.usage, services.live_price()), "usage")
        detail = f"the provider call failed ({error}); billing: {error.billing}"
        _finish(factory, job_id, error=DemoError("provider_error", detail), charge=charge())
    except Exception as error:
        logger.error(
            "extraction job failed", extra={"job_id": job_id, "error": type(error).__name__}
        )
        failure = DemoError("internal_error", "the extraction failed unexpectedly")
        _finish(factory, job_id, error=failure, charge=charge())
    else:
        try:
            _finish(factory, job_id, charge=charge(), extraction=fields)
        except Exception as error:
            logger.error(
                "storing an extraction failed",
                extra={"job_id": job_id, "error": type(error).__name__},
            )
            failure = DemoError("internal_error", "the extraction result could not be stored")
            _finish(factory, job_id, error=failure, charge=charge())


def interrupt_active_jobs(session_factory: sessionmaker[Session]) -> int:
    """At startup: jobs and investigation runs left queued or running by a stopped server are
    marked interrupted, never resumed. A live one keeps its reservation as its cost (its outcome
    is unknown), and every open ledger reservation is settled as charged (``unknown``), even one
    whose job or run is gone. Returns how many were interrupted."""
    with session_factory() as session, session.begin():
        session.execute(
            update(LiveCharge)
            .where(LiveCharge.basis == "reserved")
            .values(basis="unknown", settled_at=now())
        )
        interrupted = 0
        for model in (Job, InvestigationRun):
            result = session.execute(
                update(model)
                .where(model.status.in_(ACTIVE_JOB_STATUSES))
                .values(
                    status="interrupted",
                    error_code="interrupted",
                    error_detail="the server stopped before it finished; start it again",
                    finished_at=now(),
                )
            )
            interrupted += int(getattr(result, "rowcount", 0) or 0)
        return interrupted
