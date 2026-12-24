"""Investigations: what can run on an invoice, start a run, read a run (M7.3).

- ``GET /invoices/{id}/investigations`` says whether the invoice can be investigated and why
  not, which configuration runs in which mode on this server, and the runs so far.
- ``POST /invoices/{id}/investigations`` starts configuration A (rules), or B or C (recorded or
  live) over every exception of the invoice, in the §6.2 order. It returns the run (202); a
  deterministic mode that already succeeded returns that run (200). Poll ``GET
  /investigations/{id}`` until it finishes.
- ``GET /investigations/{id}``: per exception, the recommendation, the validator's claim checks,
  the deterministic impact, the tool trace with each tool's result, and the evidence the run
  could cite. Citations resolve against this evidence: what the investigation was shown.
"""

from typing import Any, cast

from fastapi import APIRouter, BackgroundTasks, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from ledgerlens.api import schemas
from ledgerlens.api.invoices import RowId, _snapshot
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.reviews import current_review
from ledgerlens.api.views import ServicesDep, SessionDep, usd
from ledgerlens.db import models
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.investigations import load_subject, options, run_investigation
from ledgerlens.demo.investigations import start_investigation as start_run
from ledgerlens.demo.recorded import RECORDED_DATE, RECORDED_MODEL
from ledgerlens.investigation.runner import ORDER

router = APIRouter(tags=["investigations"])


@router.get(
    "/invoices/{invoice_id}/investigations",
    operation_id="getInvestigations",
    responses=responses("not_found"),
)
def overview(
    invoice_id: RowId, services: ServicesDep, session: SessionDep
) -> schemas.InvestigationOverview:
    _snapshot(session)
    row = session.get(models.Invoice, invoice_id)
    if row is None:
        raise ApiProblem("not_found", f"invoice {invoice_id} does not exist")
    reason = None
    try:
        subject = load_subject(session, invoice_id)
        modes = options(services, subject)
    except DemoError as error:
        if error.code != "not_investigable":
            raise
        reason, modes = error.detail, {}
    stored = session.scalars(
        select(models.ExceptionRecord).where(models.ExceptionRecord.invoice_id == invoice_id)
    ).all()
    recordings = services.investigations
    runs = session.scalars(
        select(models.InvestigationRun)
        .where(models.InvestigationRun.invoice_id == invoice_id)
        .options(selectinload(models.InvestigationRun.recommendations))
        .order_by(models.InvestigationRun.id.desc())
    ).all()
    return schemas.InvestigationOverview(
        invoice_id=invoice_id,
        investigable=reason is None,
        reason=reason,
        exceptions=[
            schemas.InvestigatedException(id=e.id, scenario=cast(schemas.Scenario, e.scenario))
            for e in sorted(stored, key=lambda e: ORDER.index(e.scenario))
        ],
        options=[
            schemas.ConfigOptions(
                config=config,
                modes=[
                    schemas.ModeOptionOut(mode=o.mode, available=o.available, reason=o.reason)
                    for o in found
                ],
            )
            for config, found in modes.items()
        ],
        recording=schemas.RecordingInfo(
            source=recordings.source,
            date=RECORDED_DATE,
            model=RECORDED_MODEL,
            embedder=recordings.embedder,
        )
        if recordings.embedder is not None
        else None,
        runs=[_summary(run) for run in runs],
    )


@router.post(
    "/invoices/{invoice_id}/investigations",
    operation_id="startInvestigation",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"model": schemas.RunSummary, "description": "This mode already succeeded: that run"},
        **responses(
            "not_found",
            "not_investigable",
            "mode_unavailable",
            "job_in_progress",
            "recording_unavailable",
            "live_disabled",
            "live_confirmation_required",
            "live_result_exists",
            "budget_exhausted",
            "provider_unavailable",
        ),
    },
)
def start(
    invoice_id: RowId,
    body: schemas.StartInvestigation,
    services: ServicesDep,
    session: SessionDep,
    background: BackgroundTasks,
    response: Response,
) -> schemas.RunSummary:
    """Poll ``GET /investigations/{id}`` until the run finishes."""
    with session.begin():
        run, created = start_run(
            session,
            services,
            invoice_id,
            body.config,
            body.mode,
            confirm_live=body.confirm_live,
            repeat_live=body.repeat_live,
        )
        out = _summary(run)
    if created:
        background.add_task(run_investigation, services, run.id)
    else:
        response.status_code = status.HTTP_200_OK
    return out


@router.get(
    "/investigations/{run_id}", operation_id="getInvestigation", responses=responses("not_found")
)
def get_run(run_id: RowId, session: SessionDep) -> schemas.RunDetail:
    _snapshot(session)
    run = _run(session, run_id)
    stored = {
        e.id: e
        for e in session.scalars(
            select(models.ExceptionRecord).where(
                models.ExceptionRecord.invoice_id == run.invoice_id
            )
        )
    }
    return schemas.RunDetail(
        **_summary(run).model_dump(),
        recommendations=[_recommendation(r, stored[r.exception_id]) for r in run.recommendations],
    )


# --- helpers -------------------------------------------------------------------------------


def _run(session: Session, run_id: int) -> models.InvestigationRun:
    run = session.scalars(
        select(models.InvestigationRun)
        .where(models.InvestigationRun.id == run_id)
        .options(
            selectinload(models.InvestigationRun.recommendations).selectinload(
                models.Recommendation.reviews
            )
        )
    ).one_or_none()
    if run is None:
        raise ApiProblem("not_found", f"investigation {run_id} does not exist")
    return run


def _summary(run: models.InvestigationRun) -> schemas.RunSummary:
    error = (
        schemas.JobError(code=run.error_code, detail=run.error_detail or "")
        if run.error_code is not None
        else None
    )
    return schemas.RunSummary(
        id=run.id,
        workspace_id=run.workspace_id,
        invoice_id=run.invoice_id,
        config=cast(schemas.Config, run.config),
        mode=cast(schemas.InvestigationMode, run.mode),
        status=cast(schemas.JobStatus, run.status),
        attempt=run.attempt,
        protocol=run.protocol,
        model=run.model,
        embedder=run.embedder,
        recorded_from=run.recorded_from,
        reserved_usd=usd(run.reserved_usd),
        cost_usd=usd(run.cost_usd),
        error=error,
        created_at=run.created_at,
        started_at=run.started_at,
        finished_at=run.finished_at,
        labels=[
            schemas.RunLabel(
                exception_id=r.exception_id,
                scenario=cast(schemas.Scenario, r.record["scenario"]),
                final_label=cast(schemas.Label | None, r.final_label),
                superseded=r.superseded,
            )
            for r in run.recommendations
        ]
        if run.status == "succeeded"
        else [],
    )


def _recommendation(
    row: models.Recommendation, exception: models.ExceptionRecord
) -> schemas.RecommendationOut:
    record: dict[str, Any] = row.record
    proposal: dict[str, Any] = record["raw_proposal"] or {}
    return schemas.RecommendationOut(
        id=row.id,
        exception_id=row.exception_id,
        exception_key=row.exception_key,
        scenario=cast(schemas.Scenario, exception.scenario),
        position=row.position,
        superseded=row.superseded,
        final_label=record["final_label"],
        raw_label=record["raw_label"],
        abstained=record["abstained"],
        cause=record["cause"],
        abstain_reason=record["abstain_reason"],
        override=record["override"],
        rationale=proposal.get("rationale"),
        confidence=proposal.get("confidence"),
        claims=[schemas.ClaimCheckOut.model_validate(c) for c in record["claim_checks"]],
        validator_version=record["validator_version"],
        validator_failures=record["validator_failures"],
        abstain_support=record["abstain_support"],
        impact=schemas.Impact.model_validate(record["impact"]) if record["impact"] else None,
        impact_suppressed=record["impact_suppressed"],
        rule_check=schemas.RuleCheck.model_validate(record["rule_check"])
        if record["rule_check"]
        else None,
        trace=[schemas.TraceStep.model_validate(step) for step in record["trace"]],
        evidence=[schemas.EvidenceRecord.model_validate(e) for e in row.evidence],
        usage=schemas.RecommendationUsage(
            model_calls=record["model_calls"],
            input_tokens=record["input_tokens"],
            output_tokens=record["output_tokens"],
            schema_failures=record["schema_failures"],
            disclosures=record["disclosures"],
            latency_s=record["latency_s"],
        ),
        raw_output=record["raw_output"],
        recorded=schemas.RecordedAnswer.model_validate(row.recorded) if row.recorded else None,
        review=current_review(row),
        review_count=len(row.reviews),
    )
