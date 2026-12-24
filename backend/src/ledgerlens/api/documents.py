"""Documents: upload a PDF or add the case's sample, read its record, stream its bytes.

Uploads are checked before anything is stored (``demo.storage.inspect_pdf``): a PDF signature,
opened by pdfium, at most 10 MiB and 10 pages. The request body itself is bounded while it
streams, before multipart parsing (``ledgerlens.api.limits``). The upload handler is
synchronous, so its PDF, disk and database work runs on the threadpool, never on the event
loop. The same file twice in one workspace is one document (200 with the existing record). The
original filename is display text only; files are stored and served by hash and id, never by a
client-supplied name or path.
"""

import unicodedata
from typing import Annotated

from fastapi import APIRouter, File, Response, UploadFile, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ledgerlens.api import schemas
from ledgerlens.api.problems import ApiProblem, responses
from ledgerlens.api.views import ServicesDep, SessionDep, document_out
from ledgerlens.db import models
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.services import Services
from ledgerlens.demo.storage import (
    MAX_BYTES,
    MEDIA_TYPE,
    StoredFileMismatch,
    inspect_pdf,
    sha256_hex,
)
from ledgerlens.demo.workspaces import editable_workspace, lock_stored_file

router = APIRouter(tags=["documents"])

ACCEPTED_CONTENT_TYPES = {"application/pdf", "application/x-pdf", "application/octet-stream", ""}
FILENAME_MAX = 200


def display_name(filename: str | None, default: str) -> str:
    """The last path segment, without control characters, at most 200 characters."""
    name = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
    return name[:FILENAME_MAX] or default


def add_document(
    session: Session,
    services: Services,
    workspace_id: int,
    data: bytes,
    *,
    filename: str,
    origin: str,
) -> tuple[models.Document, bool]:
    """(document, created), in the caller's transaction. The file is stored first: a stored
    file without a row is harmless (content-addressed), a row without its file is not. The
    file's digest lock is held until the caller commits, so a workspace being deleted elsewhere
    cannot remove the shared file before this document is visible."""
    info = inspect_pdf(data)
    lock_stored_file(session, sha256_hex(data))
    sha256 = services.store.save(data)
    existing = session.scalars(
        select(models.Document).where(
            models.Document.workspace_id == workspace_id, models.Document.sha256 == sha256
        )
    ).first()
    if existing is not None:
        return existing, False
    document = models.Document(
        workspace_id=workspace_id,
        sha256=sha256,
        filename=filename,
        media_type=MEDIA_TYPE,
        size_bytes=len(data),
        pages=info.pages,
        page_sizes=[{"width": w, "height": h} for w, h in info.page_sizes],
        origin=origin,
    )
    try:
        with session.begin_nested():
            session.add(document)
    except IntegrityError:  # the same file, added concurrently
        return session.scalars(
            select(models.Document).where(
                models.Document.workspace_id == workspace_id, models.Document.sha256 == sha256
            )
        ).one(), False
    return document, True


@router.post(
    "/workspaces/{workspace_id}/documents",
    operation_id="uploadDocument",
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": schemas.DocumentOut, "description": "The same file was already there"},
        **responses(
            "bad_request",
            "not_found",
            "unsupported_media",
            "file_too_large",
            "too_many_pages",
            "workspace_read_only",
        ),
    },
)
def upload_document(
    workspace_id: int,
    file: Annotated[UploadFile, File(description="A PDF invoice, at most 10 MB and 10 pages")],
    services: ServicesDep,
    session: SessionDep,
    response: Response,
) -> schemas.DocumentOut:
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ACCEPTED_CONTENT_TYPES:
        raise ApiProblem("unsupported_media", f"expected a PDF, got {content_type[:64]!r}")
    data = file.file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ApiProblem("file_too_large", f"the file is larger than {MAX_BYTES} bytes")
    with session.begin():
        editable_workspace(session, workspace_id)
        document, created = add_document(
            session,
            services,
            workspace_id,
            data,
            filename=display_name(file.filename, "document.pdf"),
            origin="upload",
        )
        if not created:
            response.status_code = status.HTTP_200_OK
        return document_out(session, services, document)


@router.post(
    "/workspaces/{workspace_id}/documents/sample",
    operation_id="addSampleDocument",
    status_code=status.HTTP_201_CREATED,
    responses={
        200: {"model": schemas.DocumentOut, "description": "The sample was already added"},
        **responses("not_found", "sample_unavailable", "workspace_read_only"),
    },
)
def add_sample_document(
    workspace_id: int, services: ServicesDep, session: SessionDep, response: Response
) -> schemas.DocumentOut:
    """The case's own invoice PDF: the frozen dataset file (matching cases), or the case invoice
    rendered with template T1 (investigation cases)."""
    with session.begin():
        workspace = editable_workspace(session, workspace_id)
        case = services.catalogue.get(workspace.demo_case_id or "")
        if case is None:
            raise ApiProblem("not_found", "this workspace's demo case no longer exists")
        data = services.catalogue.sample_pdf(case)
        if data is None:
            raise ApiProblem(
                "sample_unavailable",
                "this case's invoice cannot be laid out as a PDF by the demo templates; "
                "upload a PDF instead",
            )
        document, created = add_document(
            session,
            services,
            workspace_id,
            data,
            filename=f"{case.case}.pdf",
            origin="sample" if case.sample == "dataset" else "rendered",
        )
        if not created:
            response.status_code = status.HTTP_200_OK
        return document_out(session, services, document)


@router.get(
    "/documents/{document_id}", operation_id="getDocument", responses=responses("not_found")
)
def get_document(
    document_id: int, services: ServicesDep, session: SessionDep
) -> schemas.DocumentOut:
    document = session.get(models.Document, document_id)
    if document is None:
        raise ApiProblem("not_found", f"document {document_id} does not exist")
    return document_out(session, services, document)


@router.get(
    "/documents/{document_id}/file",
    operation_id="getDocumentFile",
    response_class=Response,
    responses={
        200: {
            "content": {MEDIA_TYPE: {"schema": {"type": "string", "format": "binary"}}},
            "description": "The PDF",
        },
        **responses("not_found", "stored_file_damaged"),
    },
)
def get_document_file(document_id: int, services: ServicesDep, session: SessionDep) -> Response:
    document = session.get(models.Document, document_id)
    if document is None:
        raise ApiProblem("not_found", f"document {document_id} does not exist")
    try:
        data = services.store.read(document.sha256)
    except (StoredFileMismatch, FileNotFoundError):
        raise DemoError("stored_file_damaged", "the stored file is missing or changed") from None
    return Response(
        content=data,
        media_type=MEDIA_TYPE,
        headers={
            "Content-Disposition": f'inline; filename="document-{document.id}.pdf"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=3600",
        },
    )
