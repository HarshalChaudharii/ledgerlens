"""Workspaces: load a demo case, delete one, and accept an extraction into one (M7.1).

Accepting stores the reviewed invoice and matches it **in its own workspace only**, through the
existing repository (``ingest`` and ``match_and_save``, one transaction): the routing, statuses
and exceptions are exactly what ``detect`` and ``route`` decide. An arithmetically invalid
invoice is accepted too; it routes to manual review, as PRODUCT-SPEC §10 requires.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.demo.catalogue import DemoCase
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.serialise import invoice_json
from ledgerlens.demo.services import Services
from ledgerlens.extraction.schema import Invoice
from ledgerlens.matching.match import MatchResult, Routing
from ledgerlens.matching.repository import ingest, match_and_save, persist_world


def create_workspace(session: Session, services: Services, case: DemoCase) -> models.Workspace:
    """A new workspace holding the case's world (in the caller's transaction)."""
    loaded = services.catalogue.load(case)
    workspace = models.Workspace(
        demo_case_id=case.id,
        title=f"{case.case}: {case.title}",
        as_of=loaded.world.as_of,
        subject_ingest_seq=loaded.ingest_seq,
    )
    session.add(workspace)
    session.flush()
    persist_world(session, loaded.world, workspace_id=workspace.id)
    return workspace


def counts(session: Session, workspace_id: int) -> dict[str, int]:
    def count(model: Any) -> int:
        return int(
            session.scalar(
                select(func.count()).select_from(model).where(model.workspace_id == workspace_id)
            )
            or 0
        )

    return {
        "suppliers": count(models.Supplier),
        "purchase_orders": count(models.PurchaseOrder),
        "goods_receipts": count(models.GoodsReceipt),
        "invoices": count(models.Invoice),
        "documents": count(models.Document),
    }


def delete_workspace(session: Session, services: Services, workspace_id: int) -> None:
    """Delete the workspace and everything in it; then its files nothing else uses."""
    with session.begin():
        workspace = session.get(models.Workspace, workspace_id, with_for_update=True)
        if workspace is None:
            raise DemoError("not_found", f"workspace {workspace_id} does not exist")
        active = session.scalars(
            select(models.Job.id).where(
                models.Job.workspace_id == workspace_id,
                models.Job.status.in_(models.ACTIVE_JOB_STATUSES),
            )
        ).first()
        if active is not None:
            raise DemoError(
                "job_in_progress", "a job in this workspace is still running", job_id=active
            )
        hashes = set(
            session.scalars(
                select(models.Document.sha256).where(models.Document.workspace_id == workspace_id)
            )
        )
        session.delete(workspace)
        session.flush()
        still_used = set(
            session.scalars(
                select(models.Document.sha256).where(models.Document.sha256.in_(hashes))
            )
        )
    for sha256 in hashes - still_used:
        services.store.delete(sha256)


def editable_workspace(session: Session, workspace_id: int) -> models.Workspace:
    workspace = session.get(models.Workspace, workspace_id)
    if workspace is None:
        raise DemoError("not_found", f"workspace {workspace_id} does not exist")
    if workspace.demo_case_id is None or workspace.as_of is None:
        raise DemoError(
            "workspace_read_only",
            "this workspace holds data from before workspaces; load a demo case instead",
        )
    return workspace


def _flatten(value: Any, prefix: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        return {
            k: v
            for key, item in value.items()
            for k, v in _flatten(item, f"{prefix}.{key}" if prefix else key).items()
        }
    if isinstance(value, list):
        flat = {f"{prefix}.length": len(value)}
        for index, item in enumerate(value):
            flat.update(_flatten(item, f"{prefix}[{index}]"))
        return flat
    return {prefix: value}


def edited_fields(original: Invoice | None, accepted: Invoice) -> list[str]:
    """The fields a reviewer changed, e.g. ``["lines[0].unit_price", "total"]``."""
    if original is None:
        return ["*"]  # nothing valid was extracted: the whole invoice was entered by hand
    before, after = _flatten(invoice_json(original)), _flatten(invoice_json(accepted))
    return sorted(k for k in before.keys() | after.keys() if before.get(k) != after.get(k))


@dataclass(frozen=True)
class Accepted:
    invoice: models.Invoice
    extraction: models.Extraction
    result: MatchResult
    routing: Routing
    exceptions: list[models.ExceptionRecord]


def accept_extraction(session: Session, extraction_id: int, edited: Invoice | None) -> Accepted:
    """Store and match the extraction's invoice (or the reviewer's edit of it), atomically.

    One invoice per document: a second acceptance, of this or another extraction of the same
    document, is refused (``already_accepted``)."""
    with session.begin():
        extraction = session.get(models.Extraction, extraction_id, with_for_update=True)
        if extraction is None:
            raise DemoError("not_found", f"extraction {extraction_id} does not exist")
        if extraction.invoice_id is not None:
            raise DemoError("already_accepted", "this extraction has already been accepted")
        workspace = session.get_one(models.Workspace, extraction.workspace_id, with_for_update=True)
        if workspace.as_of is None:
            raise DemoError("workspace_read_only", "this workspace cannot accept invoices")
        source = f"document-{extraction.document_id}"
        taken = session.scalars(
            select(models.Invoice.id).where(
                models.Invoice.workspace_id == workspace.id,
                models.Invoice.source_document_id == source,
            )
        ).first()
        if taken is not None:
            raise DemoError(
                "already_accepted", f"this document was already accepted as invoice {taken}"
            )
        original = (
            Invoice.model_validate(extraction.invoice) if extraction.invoice is not None else None
        )
        content = edited if edited is not None else original
        if content is None:
            raise DemoError(
                "nothing_to_accept",
                "the extraction failed the schema: correct the fields and accept the edit",
            )
        highest = session.scalar(
            select(func.max(models.Invoice.ingest_seq)).where(
                models.Invoice.workspace_id == workspace.id
            )
        )
        seq = max((highest or 0) + 1, workspace.subject_ingest_seq or 1)
        row = ingest(
            session, content, workspace_id=workspace.id, source_document_id=source, ingest_seq=seq
        )
        result, routing = match_and_save(session, row.id, as_of=workspace.as_of)
        extraction.invoice_id = row.id
        extraction.edited_fields = edited_fields(original, content) if edited is not None else []
        exceptions = list(
            session.scalars(
                select(models.ExceptionRecord)
                .where(models.ExceptionRecord.invoice_id == row.id)
                .order_by(models.ExceptionRecord.id)
            )
        )
    return Accepted(row, extraction, result, routing, exceptions)
