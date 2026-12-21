"""Workspaces: load a demo case, delete one, and accept an extraction into one (M7.1).

Accepting stores the reviewed invoice and matches it **in its own workspace only**, through the
existing repository (``ingest`` and ``match_and_save``, one transaction): the routing, statuses
and exceptions are exactly what ``detect`` and ``route`` decide. An arithmetically invalid
invoice is accepted too; it routes to manual review, as PRODUCT-SPEC §10 requires.

**Locks** (one order everywhere, so no two transactions wait on each other in opposite order):
the workspace row first (``FOR SHARE`` to add to it, ``FOR UPDATE`` to delete it or accept into
it), then its documents or extraction, then a stored file's digest lock. A stored file is shared
by every document with the same hash, in any workspace: adding a document holds the file's
digest lock until its transaction commits, and deleting a workspace removes a file only after
its own commit, in a new transaction under the same lock and only if no document still uses it.
"""

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.demo.catalogue import DemoCase
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.serialise import invoice_json
from ledgerlens.demo.services import Services
from ledgerlens.extraction.schema import Invoice
from ledgerlens.matching.match import MatchResult, Routing
from ledgerlens.matching.records import World
from ledgerlens.matching.repository import ingest, match_and_save, persist_world
from ledgerlens.retrieval.store import index_contracts


def source_ids(world: World, ids: dict[str, str]) -> dict[str, dict[str, str]]:
    """The case's own record ids, by table and database id. Refused if two records of the world
    share an id: ``persist_world``'s mapping would then have lost one."""
    tables = {
        "supplier": [s.id for s in world.suppliers],
        "purchase_order": [po.id for po in world.purchase_orders],
        "authorization": [a.id for a in world.authorizations],
        "goods_receipt": [g.id for g in world.goods_receipts],
        "invoice": [p.id for p in world.invoices],
    }
    if len(ids) != sum(len(v) for v in tables.values()):
        raise ValueError("the case's record ids are not unique across its tables")
    return {table: {ids[record]: record for record in records} for table, records in tables.items()}


def create_workspace(session: Session, services: Services, case: DemoCase) -> models.Workspace:
    """A new workspace holding the case's world and its contracts, indexed for retrieval with
    the server's embedder (in the caller's transaction)."""
    loaded = services.catalogue.load(case)
    workspace = models.Workspace(
        demo_case_id=case.id,
        title=f"{case.case}: {case.title}",
        as_of=loaded.world.as_of,
        subject_ingest_seq=loaded.ingest_seq,
    )
    session.add(workspace)
    session.flush()
    ids = persist_world(session, loaded.world, workspace_id=workspace.id)
    workspace.source_ids = source_ids(loaded.world, ids)
    contracts = services.catalogue.contracts(case, loaded.world)
    if contracts:
        index_contracts(
            session,
            [c.record for c in contracts],
            services.embedder(),
            workspace_id=workspace.id,
            supplier_ids=[int(ids[c.supplier_id]) for c in contracts],
        )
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
        "contract_versions": count(models.ContractVersion),
    }


FILE_LOCK_CLASS = 7_120_002  # pg_advisory_xact_lock(class, key) for a stored file's digest


def lock_stored_file(session: Session, sha256: str) -> None:
    """Hold the digest lock of a stored file until the transaction ends."""
    key = int(sha256[:8], 16) - 2**31  # a signed 32-bit key; a collision only serialises more
    session.execute(
        text("SELECT pg_advisory_xact_lock(:cls, :key)"), {"cls": FILE_LOCK_CLASS, "key": key}
    )


def remove_unused_file(session: Session, services: Services, sha256: str) -> None:
    """Delete a stored file if no document uses it any more (its own transaction)."""
    with session.begin():
        lock_stored_file(session, sha256)
        used = session.scalars(
            select(models.Document.id).where(models.Document.sha256 == sha256).limit(1)
        ).first()
        if used is None:
            services.store.delete(sha256)


def _read_only(workspace: models.Workspace) -> bool:
    return workspace.demo_case_id is None or workspace.as_of is None


READ_ONLY = "this workspace holds data from before workspaces; load a demo case instead"


def delete_workspace(session: Session, services: Services, workspace_id: int) -> None:
    """Delete the workspace and everything in it; then its files nothing else uses. The
    workspace of data from before workspaces is never deleted (``workspace_read_only``)."""
    with session.begin():
        workspace = session.get(models.Workspace, workspace_id, with_for_update=True)
        if workspace is None:
            raise DemoError("not_found", f"workspace {workspace_id} does not exist")
        if _read_only(workspace):
            raise DemoError("workspace_read_only", READ_ONLY)
        hashes = set(  # locked as start_extraction locks them, so no job can start meanwhile
            session.scalars(
                select(models.Document.sha256)
                .where(models.Document.workspace_id == workspace_id)
                .with_for_update()
            )
        )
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
        # start_investigation takes FOR SHARE on this workspace before enqueueing.
        # Its foreign key cascades on delete, but the background task could still be billing.
        busy = session.scalar(
            select(models.InvestigationRun.id)
            .where(
                models.InvestigationRun.workspace_id == workspace_id,
                models.InvestigationRun.status.in_(models.ACTIVE_JOB_STATUSES),
            )
            .limit(1)
        )
        if busy is not None:
            raise DemoError("job_in_progress", "an investigation in this workspace is still active")
        session.delete(workspace)
    for sha256 in sorted(hashes):
        remove_unused_file(session, services, sha256)


def editable_workspace(session: Session, workspace_id: int) -> models.Workspace:
    """The workspace, locked ``FOR SHARE`` until the transaction ends: it cannot be deleted
    while something is being added to it."""
    workspace = session.get(models.Workspace, workspace_id, with_for_update={"read": True})
    if workspace is None:
        raise DemoError("not_found", f"workspace {workspace_id} does not exist")
    if _read_only(workspace):
        raise DemoError("workspace_read_only", READ_ONLY)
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
        workspace_id = session.scalar(
            select(models.Extraction.workspace_id).where(models.Extraction.id == extraction_id)
        )
        workspace = (  # the workspace first: the lock order of delete_workspace
            session.get(models.Workspace, workspace_id, with_for_update=True)
            if workspace_id is not None
            else None
        )
        extraction = (
            session.get(models.Extraction, extraction_id, with_for_update=True)
            if workspace is not None
            else None
        )
        if workspace is None or extraction is None:
            raise DemoError("not_found", f"extraction {extraction_id} does not exist")
        if extraction.invoice_id is not None:
            raise DemoError("already_accepted", "this extraction has already been accepted")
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
