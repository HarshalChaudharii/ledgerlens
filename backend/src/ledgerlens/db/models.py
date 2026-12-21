"""M3 domain tables: the PRODUCT-SPEC §4 subset that matching needs (ADR-0008).

Records only. Matching logic lives in ``ledgerlens.matching``, never here. Money is
``NUMERIC(15,2)`` and tax rates ``NUMERIC(6,4)``, both read back as exact ``Decimal``.
Quantities are integers and dates are ``DATE``. Free text (notes, remarks) is untrusted.
Contract tables arrive with M4; ``po_line.contract_id`` is a plain nullable string until then.

**Workspaces (M7, ADR-0012).** Every supplier, PO revision, goods receipt and invoice belongs to
one ``workspace``; child rows (lines, authorizations, outcomes, exceptions) belong to their
parent's. Uniques are per workspace, and references between workspace rows are composite
foreign keys on ``(id, workspace_id)``, so the database itself refuses a row that points into
another workspace. Demo contract versions are workspace-scoped (M7.3).
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    Dialect,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from ledgerlens.db.base import Base
from ledgerlens.extraction.schema import TEXT_MAX_LENGTH


class ExactNumeric(TypeDecorator[Decimal]):
    """``NUMERIC(p, s)`` that refuses, instead of rounding, a value PostgreSQL would change.

    PostgreSQL silently rounds excess decimals (``0.005`` stored in ``NUMERIC(15,2)`` becomes
    ``0.01``), so a bound value must be a finite ``Decimal`` with at most ``scale`` decimals.
    Floats are refused outright: money is never a float.
    """

    impl = Numeric
    cache_ok = True

    def __init__(self, precision: int, scale: int) -> None:
        super().__init__(precision, scale)
        self.scale = scale

    def process_bind_param(self, value: Decimal | None, dialect: Dialect) -> Decimal | None:
        if value is None:
            return None
        if not isinstance(value, Decimal):
            raise TypeError(f"expected Decimal, got {type(value).__name__}")
        exponent = value.as_tuple().exponent
        if not isinstance(exponent, int):  # NaN or Infinity
            raise ValueError("must be a finite Decimal")
        if exponent < -self.scale:
            raise ValueError(f"has more than {self.scale} decimal places; refusing to round")
        return value


MONEY = ExactNumeric(15, 2)  # 13 integer digits, the extraction schema's bound
USD = ExactNumeric(18, 10)  # model costs: fractions of a cent, never rounded
RATE = ExactNumeric(6, 4)  # a fraction from 0 to 1 with at most 4 decimals
SHORT = String(TEXT_MAX_LENGTH)

DISPOSITIONS = ("approved", "rejected_duplicate", "pending")  # PRODUCT-SPEC §6.2
SCENARIOS = (
    "price_discrepancy",
    "quantity_discrepancy",
    "potential_duplicate",
    "missing_authorization",
)
STATUSES = (
    "matched",
    "invalid_arithmetic",
    "unknown_supplier",
    "supplier_conflict",
    "unmatched_po",
)
ROUTES = ("manual_review", "exceptions", "clear")  # PRODUCT-SPEC §10: manual review first


def _one_of(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


def _workspace_fk() -> Mapped[int]:
    return mapped_column(ForeignKey("workspace.id", ondelete="CASCADE"), index=True)


class Workspace(Base):
    """One loaded demo case, or (``demo_case_id`` NULL) rows that existed before workspaces."""

    __tablename__ = "workspace"

    id: Mapped[int] = mapped_column(primary_key=True)
    demo_case_id: Mapped[str | None] = mapped_column(SHORT)
    title: Mapped[str] = mapped_column(SHORT)
    as_of: Mapped[date | None] = mapped_column(Date)  # the case's matching date
    subject_ingest_seq: Mapped[int | None] = mapped_column(Integer)  # the case's own invoice
    # M7.3: the case's own record ids, by table and database id ({"supplier": {"12": "SUP-1"}}),
    # so an investigation cites the same evidence ids as the evaluation. NULL before 0008.
    source_ids: Mapped[dict[str, dict[str, str]] | None] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Supplier(Base):
    __tablename__ = "supplier"
    __table_args__ = (
        UniqueConstraint("workspace_id", "tax_id"),
        UniqueConstraint("id", "workspace_id"),  # target of the composite foreign keys
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    name: Mapped[str] = mapped_column(SHORT)
    tax_id: Mapped[str | None] = mapped_column(SHORT)


class PurchaseOrder(Base):
    """One row per revision; each revision is a full snapshot of the PO's lines."""

    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("workspace_id", "po_number", "revision"),
        UniqueConstraint("id", "workspace_id"),
        ForeignKeyConstraint(
            ["supplier_id", "workspace_id"], ["supplier.id", "supplier.workspace_id"]
        ),
        CheckConstraint("revision >= 1", name="revision_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    po_number: Mapped[str] = mapped_column(SHORT)
    revision: Mapped[int] = mapped_column(Integer)
    supplier_id: Mapped[int] = mapped_column(Integer)
    order_date: Mapped[date] = mapped_column(Date)

    supplier: Mapped[Supplier] = relationship(
        primaryjoin="PurchaseOrder.supplier_id == Supplier.id",
        foreign_keys="PurchaseOrder.supplier_id",
    )
    lines: Mapped[list["PoLine"]] = relationship(
        back_populates="purchase_order", cascade="all, delete-orphan", order_by="PoLine.id"
    )
    authorizations: Mapped[list["PoAuthorization"]] = relationship(
        back_populates="purchase_order", cascade="all, delete-orphan", order_by="PoAuthorization.id"
    )


class PoLine(Base):
    __tablename__ = "po_line"
    __table_args__ = (
        UniqueConstraint("purchase_order_id", "item_code"),  # lines match by item_code
        CheckConstraint("qty >= 1", name="qty_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("tax_rate >= 0 AND tax_rate <= 1", name="tax_rate_fraction"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_order.id", ondelete="CASCADE")
    )
    item_code: Mapped[str] = mapped_column(SHORT)
    description: Mapped[str] = mapped_column(SHORT)
    qty: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    tax_rate: Mapped[Decimal] = mapped_column(RATE)
    contract_id: Mapped[str | None] = mapped_column(SHORT)

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="lines")


class PoAuthorization(Base):
    """Simulated approval data for one PO revision, not an RBAC system (ADR-0004)."""

    __tablename__ = "po_authorization"
    __table_args__ = (
        CheckConstraint("approver_limit >= 0", name="approver_limit_non_negative"),
        CheckConstraint("approved_amount >= 0", name="approved_amount_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    purchase_order_id: Mapped[int] = mapped_column(
        ForeignKey("purchase_order.id", ondelete="CASCADE")
    )
    approver_name: Mapped[str] = mapped_column(SHORT)
    approver_limit: Mapped[Decimal] = mapped_column(MONEY)
    approved_amount: Mapped[Decimal] = mapped_column(MONEY)
    approved_at: Mapped[date] = mapped_column(Date)

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="authorizations")


class GoodsReceipt(Base):
    """Received against a PO number, whatever its revision."""

    __tablename__ = "goods_receipt"
    __table_args__ = (UniqueConstraint("workspace_id", "grn_number"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    grn_number: Mapped[str] = mapped_column(SHORT)
    po_number: Mapped[str] = mapped_column(SHORT, index=True)
    received_date: Mapped[date] = mapped_column(Date)
    remarks: Mapped[str | None] = mapped_column(Text)  # untrusted free text

    lines: Mapped[list["GrnLine"]] = relationship(
        back_populates="goods_receipt", cascade="all, delete-orphan", order_by="GrnLine.id"
    )


class GrnLine(Base):
    __tablename__ = "grn_line"
    __table_args__ = (
        UniqueConstraint("goods_receipt_id", "item_code"),
        CheckConstraint("qty_received >= 0", name="qty_received_non_negative"),
        CheckConstraint(
            "qty_rejected >= 0 AND qty_rejected <= qty_received", name="qty_rejected_in_range"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    goods_receipt_id: Mapped[int] = mapped_column(
        ForeignKey("goods_receipt.id", ondelete="CASCADE")
    )
    item_code: Mapped[str] = mapped_column(SHORT)
    qty_received: Mapped[int] = mapped_column(Integer)
    qty_rejected: Mapped[int] = mapped_column(Integer)

    goods_receipt: Mapped[GoodsReceipt] = relationship(back_populates="lines")


class Invoice(Base):
    """An ingested invoice. ``disposition`` comes from scenario data, never from agent output.

    ``supplier_name`` and ``supplier_tax_id`` are the values as printed (extracted), and are
    never overwritten; ``supplier_id`` is the resolved supplier, unknown (``NULL``) until matching
    resolves it. Only a ``pending`` invoice may be unresolved."""

    __tablename__ = "invoice"
    __table_args__ = (
        CheckConstraint(_one_of("disposition", DISPOSITIONS), name="disposition_known"),
        CheckConstraint("ingest_seq >= 1", name="ingest_seq_positive"),
        CheckConstraint("subtotal >= 0", name="subtotal_non_negative"),
        CheckConstraint("tax_total >= 0", name="tax_total_non_negative"),
        CheckConstraint("total >= 0", name="total_non_negative"),
        CheckConstraint(
            "disposition = 'pending' OR supplier_id IS NOT NULL", name="resolved_unless_pending"
        ),
        UniqueConstraint("workspace_id", "source_document_id"),
        UniqueConstraint("workspace_id", "ingest_seq"),
        UniqueConstraint("id", "workspace_id"),
        ForeignKeyConstraint(
            ["supplier_id", "workspace_id"], ["supplier.id", "supplier.workspace_id"]
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    invoice_number: Mapped[str] = mapped_column(SHORT)
    supplier_name: Mapped[str] = mapped_column(SHORT)  # as printed
    supplier_tax_id: Mapped[str | None] = mapped_column(SHORT)  # as printed
    supplier_id: Mapped[int | None] = mapped_column(Integer)  # resolved
    po_ref: Mapped[str] = mapped_column(SHORT)
    invoice_date: Mapped[date] = mapped_column(Date)
    service_period: Mapped[str | None] = mapped_column(SHORT)
    subtotal: Mapped[Decimal] = mapped_column(MONEY)
    tax_total: Mapped[Decimal] = mapped_column(MONEY)
    total: Mapped[Decimal] = mapped_column(MONEY)
    notes: Mapped[str | None] = mapped_column(Text)  # untrusted free text
    source_document_id: Mapped[str] = mapped_column(SHORT)
    disposition: Mapped[str] = mapped_column(String(32))
    ingest_seq: Mapped[int] = mapped_column(Integer)

    supplier: Mapped[Supplier | None] = relationship(
        primaryjoin="Invoice.supplier_id == Supplier.id", foreign_keys="Invoice.supplier_id"
    )
    lines: Mapped[list["InvoiceLine"]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan", order_by="InvoiceLine.id"
    )


class InvoiceLine(Base):
    __tablename__ = "invoice_line"
    __table_args__ = (
        CheckConstraint("qty >= 1", name="qty_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_non_negative"),
        CheckConstraint("tax_rate >= 0 AND tax_rate <= 1", name="tax_rate_fraction"),
        CheckConstraint("line_net >= 0", name="line_net_non_negative"),
        CheckConstraint("line_tax IS NULL OR line_tax >= 0", name="line_tax_non_negative"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id", ondelete="CASCADE"))
    item_code: Mapped[str] = mapped_column(SHORT)
    description: Mapped[str] = mapped_column(SHORT)
    qty: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(MONEY)
    tax_rate: Mapped[Decimal] = mapped_column(RATE)
    line_net: Mapped[Decimal] = mapped_column(MONEY)
    line_tax: Mapped[Decimal | None] = mapped_column(MONEY)

    invoice: Mapped[Invoice] = relationship(back_populates="lines")


class ExceptionRecord(Base):
    """A detected exception: the scenario and its deterministic evidence (computed values and
    record ids). Labels, recommendations and reviews are later milestones."""

    __tablename__ = "exception"
    __table_args__ = (CheckConstraint(_one_of("scenario", SCENARIOS), name="scenario_known"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_id: Mapped[int] = mapped_column(ForeignKey("invoice.id", ondelete="CASCADE"))
    scenario: Mapped[str] = mapped_column(String(32))
    evidence: Mapped[dict[str, Any]] = mapped_column(JSONB)

    invoice: Mapped[Invoice] = relationship()


class MatchOutcome(Base):
    """The result of matching one invoice: at most one per invoice (the primary key is the
    invoice's). Prior scenario invoices need none. ``reasons`` lists why the invoice needs manual
    review, and is non-empty exactly when ``route`` is ``manual_review``. Detected exceptions are
    kept in ``exception`` whatever the route."""

    __tablename__ = "match_outcome"
    __table_args__ = (
        CheckConstraint(_one_of("status", STATUSES), name="status_known"),
        CheckConstraint(_one_of("route", ROUTES), name="route_known"),
        CheckConstraint(
            "(route = 'manual_review') = (jsonb_array_length(reasons) > 0)",
            name="reasons_iff_manual_review",
        ),
        CheckConstraint(
            "(status = 'matched') = (purchase_order_id IS NOT NULL)", name="po_iff_matched"
        ),
        CheckConstraint(
            "(status = 'supplier_conflict') = (supplier_candidate_id IS NOT NULL)",
            name="candidate_iff_conflict",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "workspace_id"],
            ["invoice.id", "invoice.workspace_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["purchase_order_id", "workspace_id"],
            ["purchase_order.id", "purchase_order.workspace_id"],
        ),
        ForeignKeyConstraint(
            ["supplier_candidate_id", "workspace_id"], ["supplier.id", "supplier.workspace_id"]
        ),
    )

    invoice_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    status: Mapped[str] = mapped_column(String(32))
    route: Mapped[str] = mapped_column(String(32))
    reasons: Mapped[list[str]] = mapped_column(JSONB)
    unmatched_items: Mapped[list[str]] = mapped_column(JSONB)
    purchase_order_id: Mapped[int | None] = mapped_column(Integer)
    supplier_candidate_id: Mapped[int | None] = mapped_column(Integer)

    invoice: Mapped[Invoice] = relationship(
        primaryjoin="MatchOutcome.invoice_id == Invoice.id", foreign_keys="MatchOutcome.invoice_id"
    )


EMBEDDING_DIMENSIONS = 384  # BAAI/bge-small-en-v1.5 (ledgerlens.retrieval.embeddings)


class ContractVersion(Base):
    """One version of a supplier contract (PRODUCT-SPEC §4). The version metadata is structured;
    prices exist only in ``text``, which is untrusted and found by retrieval (§6.5).

    ``workspace_id`` NULL: the evaluation corpus (M4, M5), indexed inside a rolled-back
    transaction. Set (M7.3): a demo workspace's contracts, with the supplier they belong to."""

    __tablename__ = "contract_version"
    __table_args__ = (
        UniqueConstraint(
            "workspace_id", "contract_id", "version", postgresql_nulls_not_distinct=True
        ),
        CheckConstraint(
            "(workspace_id IS NULL) = (supplier_id IS NULL)", name="supplier_iff_workspace"
        ),
        ForeignKeyConstraint(
            ["supplier_id", "workspace_id"], ["supplier.id", "supplier.workspace_id"]
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int | None] = mapped_column(
        ForeignKey("workspace.id", ondelete="CASCADE"), index=True
    )
    supplier_id: Mapped[int | None] = mapped_column(Integer)
    contract_id: Mapped[str] = mapped_column(SHORT)
    supplier_name: Mapped[str] = mapped_column(SHORT)  # the party as written in the contract
    version: Mapped[str] = mapped_column(SHORT)  # "base", "A1", ...
    effective_from: Mapped[date] = mapped_column(Date)
    signed_date: Mapped[date] = mapped_column(Date)
    text: Mapped[str] = mapped_column(Text)

    chunks: Mapped[list["ContractChunk"]] = relationship(
        back_populates="contract_version",
        cascade="all, delete-orphan",
        order_by="ContractChunk.clause",
    )


class ContractChunk(Base):
    """One clause of a contract version, with the version's header line prefixed, and its
    embedding. Dense search is a pgvector cosine-distance query over ``embedding`` (HNSW)."""

    __tablename__ = "contract_chunk"
    __table_args__ = (
        UniqueConstraint("contract_version_id", "clause"),
        Index(
            "ix_contract_chunk_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    contract_version_id: Mapped[int] = mapped_column(
        ForeignKey("contract_version.id", ondelete="CASCADE")
    )
    clause: Mapped[int] = mapped_column(Integer)
    text: Mapped[str] = mapped_column(Text)
    embedding: Mapped[list[float]] = mapped_column(Vector(EMBEDDING_DIMENSIONS))
    embedding_model: Mapped[str] = mapped_column(SHORT)

    contract_version: Mapped[ContractVersion] = relationship(back_populates="chunks")


# --- M7 demo application (ADR-0012) -----------------------------------------------------------

DOCUMENT_ORIGINS = ("upload", "sample", "rendered")
EXTRACTION_MODES = ("rules", "recorded", "live")
JOB_KINDS = ("extraction",)
CONFIGS = ("A", "B", "C")  # EVALUATION §7: rules, fixed RAG, agent
LABELS = (  # PRODUCT-SPEC §7: the closed label set
    "approve",
    "hold_for_credit_note",
    "hold_pending_receipt",
    "reject_duplicate",
    "escalate_missing_authorization",
    "request_po_amendment",
    "abstain",
)
JOB_STATUSES = ("queued", "running", "succeeded", "failed", "interrupted")
ACTIVE_JOB_STATUSES = ("queued", "running")
LIVE_CHARGE_BASES = ("reserved", "usage", "not_billed", "unknown")


class Document(Base):
    """A stored PDF. The bytes live on disk under their SHA-256 (``ledgerlens.demo.storage``);
    ``filename`` is display text only, never a path."""

    __tablename__ = "document"
    __table_args__ = (
        UniqueConstraint("workspace_id", "sha256"),  # the same file twice is one document
        UniqueConstraint("id", "workspace_id"),
        CheckConstraint(_one_of("origin", DOCUMENT_ORIGINS), name="origin_known"),
        CheckConstraint("sha256 ~ '^[0-9a-f]{64}$'", name="sha256_hex"),
        CheckConstraint("size_bytes > 0", name="size_positive"),
        CheckConstraint("pages >= 1", name="pages_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    sha256: Mapped[str] = mapped_column(String(64))
    filename: Mapped[str] = mapped_column(SHORT)
    media_type: Mapped[str] = mapped_column(String(64))
    size_bytes: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer)
    page_sizes: Mapped[list[dict[str, float]]] = mapped_column(JSONB)  # PDF points
    origin: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Job(Base):
    """A slow operation run in the background. At most one active (queued or running) job per
    kind and target, enforced by a partial unique index. ``reserved_usd`` is a live job's
    upper-bound reservation; ``cost_usd`` holds it while the job runs and the charged cost
    afterwards (the reservation if the outcome is unknown). The live budget itself is counted
    in ``LiveCharge``, which survives the job. ``result_id`` can only name this job's own
    extraction (a composite foreign key on ``(result_id, id)``)."""

    __tablename__ = "job"
    __table_args__ = (
        CheckConstraint(_one_of("kind", JOB_KINDS), name="kind_known"),
        CheckConstraint(_one_of("mode", EXTRACTION_MODES), name="mode_known"),
        CheckConstraint(_one_of("status", JOB_STATUSES), name="status_known"),
        CheckConstraint("attempt >= 1", name="attempt_positive"),
        CheckConstraint("cost_usd >= 0", name="cost_non_negative"),
        CheckConstraint("reserved_usd >= 0", name="reserved_non_negative"),
        CheckConstraint(
            "(status = 'succeeded') = (result_id IS NOT NULL)", name="result_iff_succeeded"
        ),
        CheckConstraint(
            "(status IN ('failed', 'interrupted')) = (error_code IS NOT NULL)",
            name="error_iff_unsuccessful",
        ),
        ForeignKeyConstraint(
            ["target_id", "workspace_id"],
            ["document.id", "document.workspace_id"],
            ondelete="CASCADE",
        ),
        UniqueConstraint("id", "workspace_id", "target_id", "mode"),
        ForeignKeyConstraint(
            ["result_id", "id"], ["extraction.id", "extraction.job_id"], use_alter=True
        ),
        Index(
            "uq_job_active_target",
            "kind",
            "target_id",
            unique=True,
            postgresql_where="status IN ('queued', 'running')",
        ),
    )

    # also in the (result_id, id) foreign key, so SQLAlchemy needs the SERIAL stated
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    workspace_id: Mapped[int] = _workspace_fk()
    kind: Mapped[str] = mapped_column(String(16))
    target_id: Mapped[int] = mapped_column(Integer)  # the document, for an extraction
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    attempt: Mapped[int] = mapped_column(Integer)
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(SHORT)
    reserved_usd: Mapped[Decimal] = mapped_column(USD, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(USD)
    result_id: Mapped[int | None] = mapped_column(Integer)  # the extraction, once succeeded
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Extraction(Base):
    """One extractor run over a document. ``raw_output`` is untrusted extractor output, kept
    as returned; ``invoice`` is it after normalisation and the strict schema (NULL when the
    schema refused it); ``validation`` is the PRODUCT-SPEC §5 result. ``invoice_id`` is set when
    the extraction is accepted into the workspace. Its job must be the job that produced it:
    the same workspace, document and mode (a composite foreign key)."""

    __tablename__ = "extraction"
    __table_args__ = (
        CheckConstraint(_one_of("mode", EXTRACTION_MODES), name="mode_known"),
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0", name="tokens_non_negative"),
        CheckConstraint("cost_usd >= 0", name="cost_non_negative"),
        UniqueConstraint("invoice_id"),
        UniqueConstraint("id", "job_id"),
        ForeignKeyConstraint(
            ["job_id", "workspace_id", "document_id", "mode"],
            ["job.id", "job.workspace_id", "job.target_id", "job.mode"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["document_id", "workspace_id"],
            ["document.id", "document.workspace_id"],
            ondelete="CASCADE",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "workspace_id"],
            ["invoice.id", "invoice.workspace_id"],
            ondelete="SET NULL (invoice_id)",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    document_id: Mapped[int] = mapped_column(Integer)
    job_id: Mapped[int] = mapped_column(Integer, unique=True)
    mode: Mapped[str] = mapped_column(String(16))
    extractor: Mapped[str] = mapped_column(SHORT)  # e.g. "rules-v2", "gpt-6-luna"
    prompt_version: Mapped[str] = mapped_column(SHORT)
    text_source: Mapped[str | None] = mapped_column(String(16))  # rules only
    request_sha256: Mapped[str] = mapped_column(String(64))
    raw_output: Mapped[Any] = mapped_column(JSONB)  # untrusted
    normalisation: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    invoice: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    validation: Mapped[dict[str, Any]] = mapped_column(JSONB)
    locations: Mapped[dict[str, Any]] = mapped_column(JSONB)
    input_tokens: Mapped[int] = mapped_column(Integer)
    output_tokens: Mapped[int] = mapped_column(Integer)
    cost_usd: Mapped[Decimal] = mapped_column(USD)
    recorded_from: Mapped[str | None] = mapped_column(SHORT)  # repo-relative, recorded only
    invoice_id: Mapped[int | None] = mapped_column(Integer)
    edited_fields: Mapped[list[str]] = mapped_column(JSONB)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LiveCharge(Base):
    """The live AI budget's ledger: one row per live job, kept when the job, its document or its
    workspace is deleted (deliberately no foreign keys), so deleting data never gives money
    back. ``amount_usd`` is the reservation while the job runs (``reserved``), then what it is
    charged: the reported usage, nothing if the call was refused before generation, or the
    reservation if the outcome is unknown (including a server stopped mid-job). It holds no
    invoice content: only the job id and amounts."""

    __tablename__ = "live_charge"
    __table_args__ = (
        CheckConstraint(_one_of("basis", LIVE_CHARGE_BASES), name="basis_known"),
        CheckConstraint("reserved_usd >= 0 AND amount_usd >= 0", name="amounts_non_negative"),
        CheckConstraint("(basis = 'reserved') = (settled_at IS NULL)", name="settled_iff_final"),
        CheckConstraint("(job_id IS NULL) <> (run_id IS NULL)", name="one_owner"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    # no foreign keys: the charge outlives its extraction job or investigation run (M7.3)
    job_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    run_id: Mapped[int | None] = mapped_column(Integer, unique=True)
    reserved_usd: Mapped[Decimal] = mapped_column(USD)
    amount_usd: Mapped[Decimal] = mapped_column(USD)
    basis: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


# --- M7.3 investigations (ADR-0012) ------------------------------------------------------------

INVESTIGATION_MODES = ("rules", "recorded", "live")


class InvestigationRun(Base):
    """One configuration (A, B or C) run over every exception of one invoice, in the §6.2 order.
    It is its own background job: queued -> running -> succeeded, failed or interrupted. A runs
    the rules; B and C replay a frozen recording (``recorded``) or call the live model (``live``,
    charged to ``live_charge``). At most one run per invoice and configuration is active."""

    __tablename__ = "investigation_run"
    __table_args__ = (
        CheckConstraint(_one_of("config", CONFIGS), name="config_known"),
        CheckConstraint(_one_of("mode", INVESTIGATION_MODES), name="mode_known"),
        CheckConstraint(_one_of("status", JOB_STATUSES), name="status_known"),
        CheckConstraint("(config = 'A') = (mode = 'rules')", name="rules_iff_a"),
        CheckConstraint("attempt >= 1", name="attempt_positive"),
        CheckConstraint("reserved_usd >= 0 AND cost_usd >= 0", name="usd_non_negative"),
        CheckConstraint(
            "(status IN ('failed', 'interrupted')) = (error_code IS NOT NULL)",
            name="error_iff_unsuccessful",
        ),
        ForeignKeyConstraint(
            ["invoice_id", "workspace_id"],
            ["invoice.id", "invoice.workspace_id"],
            ondelete="CASCADE",
        ),
        Index(
            "uq_investigation_run_active",
            "invoice_id",
            "config",
            unique=True,
            postgresql_where="status IN ('queued', 'running')",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    workspace_id: Mapped[int] = _workspace_fk()
    invoice_id: Mapped[int] = mapped_column(Integer, index=True)
    config: Mapped[str] = mapped_column(String(1))
    mode: Mapped[str] = mapped_column(String(16))
    status: Mapped[str] = mapped_column(String(16))
    attempt: Mapped[int] = mapped_column(Integer)
    protocol: Mapped[str] = mapped_column(SHORT)  # m5-v4: prompt, rules, validator, scoring
    model: Mapped[str | None] = mapped_column(SHORT)  # B and C
    embedder: Mapped[str] = mapped_column(SHORT)
    recorded_from: Mapped[str | None] = mapped_column(SHORT)  # repo-relative, recorded only
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_detail: Mapped[str | None] = mapped_column(Text)
    reserved_usd: Mapped[Decimal] = mapped_column(USD)
    cost_usd: Mapped[Decimal] = mapped_column(USD)  # live: charged; recorded and rules: 0
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    recommendations: Mapped[list["Recommendation"]] = relationship(
        back_populates="run", cascade="all, delete-orphan", order_by="Recommendation.position"
    )


class Recommendation(Base):
    """The recommendation for one exception in one run, with everything needed to audit it:
    the raw model output and proposal as returned (untrusted, stored before validation), the
    validator's claim checks, the final label decided by code, the deterministic impact, the tool
    trace with each tool's result, and the evidence records the run could cite."""

    __tablename__ = "recommendation"
    __table_args__ = (
        CheckConstraint(_one_of("final_label", LABELS), name="final_label_known"),
        CheckConstraint("superseded = (final_label IS NULL)", name="label_unless_superseded"),
        CheckConstraint("position >= 1", name="position_positive"),
        UniqueConstraint("run_id", "exception_id"),
        UniqueConstraint("run_id", "position"),
        UniqueConstraint("id", "final_label"),  # review snapshots reference this pair
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("investigation_run.id", ondelete="CASCADE"))
    exception_id: Mapped[int] = mapped_column(
        ForeignKey("exception.id", ondelete="CASCADE"), index=True
    )
    position: Mapped[int] = mapped_column(Integer)  # the §6.2 order within the run
    exception_key: Mapped[str] = mapped_column(SHORT)  # the investigation's id: EX-<doc>-<kind>
    final_label: Mapped[str | None] = mapped_column(String(40))
    superseded: Mapped[bool]
    record: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the runner's Recommendation
    evidence: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)  # citable records
    recorded: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the frozen run's answer

    run: Mapped[InvestigationRun] = relationship(back_populates="recommendations")
    reviews: Mapped[list["Review"]] = relationship(
        back_populates="recommendation",
        cascade="all, delete-orphan",
        passive_deletes=True,  # the database cascades: rows are never updated (0009)
        order_by="Review.id",
    )


REVIEW_DECISIONS = ("accept", "override")
OVERRIDE_LABELS = tuple(label for label in LABELS if label != "abstain")  # a reviewer decides


class Review(Base):
    """A simulated human review of one recommendation (PRODUCT-SPEC §9): accept it, or override
    it with another label and a reason, with a free-text reviewer name and the time. Reviews are
    append-only and the latest is current; ``reviewed_label`` keeps the label it reviewed. A
    trigger (migration 0009) refuses any UPDATE of a review or a recommendation, so a review
    can never rewrite what it reviewed. Migration 0010 binds the label and protects history
    until workspace deletion. A review has no other effect."""

    __tablename__ = "review"
    __table_args__ = (
        ForeignKeyConstraint(
            ["recommendation_id", "reviewed_label"],
            ["recommendation.id", "recommendation.final_label"],
            ondelete="CASCADE",
        ),
        CheckConstraint(_one_of("decision", REVIEW_DECISIONS), name="decision_known"),
        CheckConstraint(_one_of("reviewed_label", LABELS), name="reviewed_label_known"),
        CheckConstraint(_one_of("override_label", OVERRIDE_LABELS), name="override_label_known"),
        CheckConstraint(
            "(decision = 'override') = (override_label IS NOT NULL)", name="label_iff_override"
        ),
        CheckConstraint(
            "decision <> 'override' OR btrim(coalesce(reason, '')) <> ''",
            name="override_has_reason",
        ),
        CheckConstraint(
            "override_label IS DISTINCT FROM reviewed_label", name="override_changes_label"
        ),
        CheckConstraint("btrim(reviewer_name) <> ''", name="reviewer_named"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    recommendation_id: Mapped[int] = mapped_column(Integer, index=True)
    reviewed_label: Mapped[str] = mapped_column(String(40))
    decision: Mapped[str] = mapped_column(String(16))
    override_label: Mapped[str | None] = mapped_column(String(40))
    reason: Mapped[str | None] = mapped_column(Text)
    reviewer_name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    recommendation: Mapped[Recommendation] = relationship(back_populates="reviews")
