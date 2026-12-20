"""Extraction: start a background job, read the result, re-validate edits, accept the invoice.

- ``POST /documents/{id}/extractions`` returns the job (202). A deterministic mode that already
  succeeded returns that job instead (200): nothing is processed twice. Live mode is refused
  unless the server is armed, the request confirms, and the budget covers the reservation.
- ``GET /documents/{id}/live-estimate`` is the most a live run of the document may cost, for the
  confirmation dialog: computed locally, never by a paid request. The budget is checked again
  (under its lock) when the run is submitted.
- ``POST /validate`` is stateless and offline: the §5 validation of an edited invoice.
- ``POST /extractions/{id}/accept`` stores and matches the invoice (or the reviewer's edit) in
  the extraction's workspace, once.
"""

from decimal import Decimal

from fastapi import APIRouter, BackgroundTasks, Response, status
from pydantic import ValidationError

from ledgerlens.api import schemas
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.views import ServicesDep, SessionDep, extraction_out, job_out, usd
from ledgerlens.db import models
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.extraction import LIVE_MODEL
from ledgerlens.demo.jobs import live_estimate, live_spent, run_job, start_extraction
from ledgerlens.demo.serialise import validation_json
from ledgerlens.demo.workspaces import accept_extraction
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import validate_raw

router = APIRouter(tags=["extractions"])


@router.post(
    "/documents/{document_id}/extractions",
    operation_id="startExtraction",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        200: {"model": schemas.JobOut, "description": "This mode already succeeded: that job"},
        **responses(
            "not_found",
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
    document_id: int,
    body: schemas.StartExtraction,
    services: ServicesDep,
    session: SessionDep,
    background: BackgroundTasks,
    response: Response,
) -> schemas.JobOut:
    """Poll ``GET /jobs/{id}`` until the job finishes; its ``result_id`` is the extraction."""
    with session.begin():
        job, created = start_extraction(
            session,
            services,
            document_id,
            body.mode,
            confirm_live=body.confirm_live,
            repeat_live=body.repeat_live,
        )
        out = job_out(job)
    if created:
        background.add_task(run_job, services, job.id)
    else:
        response.status_code = status.HTTP_200_OK
    return out


@router.get(
    "/documents/{document_id}/live-estimate",
    operation_id="estimateLiveExtraction",
    responses=responses("not_found", "live_disabled", "provider_unavailable"),
)
def estimate_live(
    document_id: int, services: ServicesDep, session: SessionDep
) -> schemas.LiveEstimate:
    """No paid request is made. Refused unless the server is armed for live AI."""
    document = session.get(models.Document, document_id)
    if document is None:
        raise ApiProblem("not_found", f"document {document_id} does not exist")
    if not services.live_armed:
        raise DemoError("live_disabled", "live AI is off: no live run can be estimated or made")
    estimate = live_estimate(services, document)
    remaining = max(services.settings.live_budget_usd - live_spent(session), Decimal("0"))
    return schemas.LiveEstimate(
        document_id=document.id,
        model=LIVE_MODEL,
        estimate_usd=usd(estimate),
        remaining_usd=usd(remaining),
        fits_budget=estimate <= remaining,
    )


@router.get(
    "/extractions/{extraction_id}", operation_id="getExtraction", responses=responses("not_found")
)
def get_extraction(extraction_id: int, session: SessionDep) -> schemas.ExtractionOut:
    row = session.get(models.Extraction, extraction_id)
    if row is None:
        raise ApiProblem("not_found", f"extraction {extraction_id} does not exist")
    return extraction_out(row)


@router.post("/validate", operation_id="validateInvoice", responses=responses())
def validate(body: schemas.ValidateRequest) -> schemas.Validation:
    """Schema and §5 arithmetic validation of untrusted invoice data. Stateless and offline:
    a schema problem is an issue in the result, not an error."""
    _, result = validate_raw(body.invoice)
    return schemas.Validation.model_validate(validation_json(result))


@router.post(
    "/extractions/{extraction_id}/accept",
    operation_id="acceptExtraction",
    status_code=status.HTTP_201_CREATED,
    responses=responses(
        "not_found", "already_accepted", "nothing_to_accept", "workspace_read_only"
    ),
)
def accept(
    extraction_id: int, body: schemas.AcceptRequest, session: SessionDep
) -> schemas.AcceptOut:
    edited = None
    if body.invoice is not None:
        try:
            edited = Invoice.model_validate(body.invoice.model_dump())
        except ValidationError as error:  # e.g. a date that does not exist
            raise ApiProblem(
                "validation_failed",
                "; ".join(
                    f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in error.errors()
                )[:500],
            ) from None
    accepted = accept_extraction(session, extraction_id, edited)
    return schemas.AcceptOut(
        invoice_id=accepted.invoice.id,
        workspace_id=accepted.invoice.workspace_id,
        extraction_id=accepted.extraction.id,
        edited_fields=accepted.extraction.edited_fields,
        status=accepted.result.status,
        route=accepted.routing.route,
        reasons=list(accepted.routing.reasons),
        unmatched_items=list(accepted.result.unmatched_items),
        exceptions=[
            schemas.ExceptionRef.model_validate({"id": e.id, "scenario": e.scenario})
            for e in accepted.exceptions
        ],
    )
