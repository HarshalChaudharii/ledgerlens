"""Dependencies and row -> response-model builders shared by the demo routers."""

from collections.abc import Iterator
from decimal import Decimal
from typing import Annotated, Any, Literal, cast

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerlens.api import schemas
from ledgerlens.db import models
from ledgerlens.demo.services import Services
from ledgerlens.demo.workspaces import counts


def get_services(request: Request) -> Services:
    return cast(Services, request.app.state.services)


def get_session(services: Annotated[Services, Depends(get_services)]) -> Iterator[Session]:
    """A session with no transaction open: each route begins its own."""
    with services.session_factory() as session:
        yield session


ServicesDep = Annotated[Services, Depends(get_services)]
SessionDep = Annotated[Session, Depends(get_session)]


def usd(value: Decimal) -> str:
    return format(value.normalize(), "f") if value else "0"


def job_out(job: models.Job) -> schemas.JobOut:
    error = (
        schemas.JobError(code=job.error_code, detail=job.error_detail or "")
        if job.error_code is not None
        else None
    )
    return schemas.JobOut(
        id=job.id,
        workspace_id=job.workspace_id,
        kind=cast(Literal["extraction"], job.kind),
        target_id=job.target_id,
        mode=cast(schemas.ExtractionMode, job.mode),
        status=cast(schemas.JobStatus, job.status),
        attempt=job.attempt,
        reserved_usd=usd(job.reserved_usd),
        cost_usd=usd(job.cost_usd),
        result_id=job.result_id,
        error=error,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
    )


def extraction_out(row: models.Extraction) -> schemas.ExtractionOut:
    basis: Literal["none", "recorded", "live"] = (
        "live" if row.mode == "live" else "recorded" if row.mode == "recorded" else "none"
    )
    return schemas.ExtractionOut(
        id=row.id,
        workspace_id=row.workspace_id,
        document_id=row.document_id,
        job_id=row.job_id,
        mode=cast(schemas.ExtractionMode, row.mode),
        extractor=row.extractor,
        prompt_version=row.prompt_version,
        text_source=cast(Any, row.text_source),
        request_sha256=row.request_sha256,
        raw_output=row.raw_output,
        normalisation=[schemas.NormalisationRecord.model_validate(r) for r in row.normalisation],
        invoice=schemas.InvoiceData.model_validate(row.invoice) if row.invoice else None,
        validation=schemas.Validation.model_validate(row.validation),
        locations={
            name: [schemas.Box.model_validate(b) for b in boxes]
            for name, boxes in row.locations.items()
        },
        usage=schemas.Usage(
            input_tokens=row.input_tokens,
            output_tokens=row.output_tokens,
            cost_usd=usd(row.cost_usd),
            cost_basis=basis,
        ),
        recorded_from=row.recorded_from,
        accepted_invoice_id=row.invoice_id,
        edited_fields=row.edited_fields,
        created_at=row.created_at,
    )


def extraction_modes(services: Services, sha256: str) -> list[schemas.ExtractionMode]:
    """What the user can choose for this file. Live is listed even when the server is not
    armed: the request is then refused with ``live_disabled``, and ``/meta`` says so."""
    if services.recordings.available(sha256):
        return ["rules", "recorded", "live"]
    return ["rules", "live"]


def document_out(
    session: Session, services: Services, document: models.Document
) -> schemas.DocumentOut:
    extractions = session.scalars(
        select(models.Extraction)
        .where(models.Extraction.document_id == document.id)
        .order_by(models.Extraction.id.desc())
    )
    jobs = session.scalars(
        select(models.Job)
        .where(models.Job.kind == "extraction", models.Job.target_id == document.id)
        .order_by(models.Job.id.desc())
    )
    return schemas.DocumentOut(
        id=document.id,
        workspace_id=document.workspace_id,
        sha256=document.sha256,
        filename=document.filename,
        media_type="application/pdf",
        size_bytes=document.size_bytes,
        pages=document.pages,
        page_sizes=[schemas.PageSize.model_validate(s) for s in document.page_sizes],
        origin=cast(Any, document.origin),
        created_at=document.created_at,
        file_url=f"/api/documents/{document.id}/file",
        extraction_modes=extraction_modes(services, document.sha256),
        extractions=[
            schemas.ExtractionSummary(
                id=e.id,
                mode=cast(schemas.ExtractionMode, e.mode),
                extractor=e.extractor,
                validation_status=e.validation["status"],
                accepted_invoice_id=e.invoice_id,
                created_at=e.created_at,
            )
            for e in extractions
        ],
        jobs=[job_out(j) for j in jobs],
    )


def workspace_out(session: Session, workspace: models.Workspace) -> schemas.WorkspaceOut:
    documents = session.scalars(
        select(models.Document)
        .where(models.Document.workspace_id == workspace.id)
        .order_by(models.Document.id)
    )
    return schemas.WorkspaceOut(
        id=workspace.id,
        demo_case_id=workspace.demo_case_id,
        title=workspace.title,
        as_of=workspace.as_of,
        created_at=workspace.created_at,
        counts=schemas.WorkspaceCounts(**counts(session, workspace.id)),
        documents=[
            schemas.DocumentSummary(
                id=d.id, filename=d.filename, origin=cast(Any, d.origin), created_at=d.created_at
            )
            for d in documents
        ],
    )
