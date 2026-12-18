"""M3 domain tables: the PRODUCT-SPEC §4 subset that matching needs (ADR-0008).

Records only. Matching logic lives in ``ledgerlens.matching``, never here. Money is
``NUMERIC(15,2)`` and tax rates ``NUMERIC(6,4)``, both read back as exact ``Decimal``.
Quantities are integers and dates are ``DATE``. Free text (notes, remarks) is untrusted.
Contract tables arrive with M4; ``po_line.contract_id`` is a plain nullable string until then.
"""

from datetime import date
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    CheckConstraint,
    Date,
    Dialect,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    TypeDecorator,
    UniqueConstraint,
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


class Supplier(Base):
    __tablename__ = "supplier"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(SHORT)
    tax_id: Mapped[str | None] = mapped_column(SHORT, unique=True)


class PurchaseOrder(Base):
    """One row per revision; each revision is a full snapshot of the PO's lines."""

    __tablename__ = "purchase_order"
    __table_args__ = (
        UniqueConstraint("po_number", "revision"),
        CheckConstraint("revision >= 1", name="revision_positive"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    po_number: Mapped[str] = mapped_column(SHORT)
    revision: Mapped[int] = mapped_column(Integer)
    supplier_id: Mapped[int] = mapped_column(ForeignKey("supplier.id"))
    order_date: Mapped[date] = mapped_column(Date)

    supplier: Mapped[Supplier] = relationship()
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

    id: Mapped[int] = mapped_column(primary_key=True)
    grn_number: Mapped[str] = mapped_column(SHORT, unique=True)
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
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(SHORT)
    supplier_name: Mapped[str] = mapped_column(SHORT)  # as printed
    supplier_tax_id: Mapped[str | None] = mapped_column(SHORT)  # as printed
    supplier_id: Mapped[int | None] = mapped_column(ForeignKey("supplier.id"))  # resolved
    po_ref: Mapped[str] = mapped_column(SHORT)
    invoice_date: Mapped[date] = mapped_column(Date)
    service_period: Mapped[str | None] = mapped_column(SHORT)
    subtotal: Mapped[Decimal] = mapped_column(MONEY)
    tax_total: Mapped[Decimal] = mapped_column(MONEY)
    total: Mapped[Decimal] = mapped_column(MONEY)
    notes: Mapped[str | None] = mapped_column(Text)  # untrusted free text
    source_document_id: Mapped[str] = mapped_column(SHORT, unique=True)
    disposition: Mapped[str] = mapped_column(String(32))
    ingest_seq: Mapped[int] = mapped_column(Integer, unique=True)

    supplier: Mapped[Supplier | None] = relationship()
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
    )

    invoice_id: Mapped[int] = mapped_column(
        ForeignKey("invoice.id", ondelete="CASCADE"), primary_key=True
    )
    status: Mapped[str] = mapped_column(String(32))
    route: Mapped[str] = mapped_column(String(32))
    reasons: Mapped[list[str]] = mapped_column(JSONB)
    unmatched_items: Mapped[list[str]] = mapped_column(JSONB)
    purchase_order_id: Mapped[int | None] = mapped_column(ForeignKey("purchase_order.id"))
    supplier_candidate_id: Mapped[int | None] = mapped_column(ForeignKey("supplier.id"))

    invoice: Mapped[Invoice] = relationship()


EMBEDDING_DIMENSIONS = 384  # BAAI/bge-small-en-v1.5 (ledgerlens.retrieval.embeddings)


class ContractVersion(Base):
    """One version of a supplier contract (PRODUCT-SPEC §4). The version metadata is structured;
    prices exist only in ``text``, which is untrusted and found by retrieval (§6.5)."""

    __tablename__ = "contract_version"
    __table_args__ = (UniqueConstraint("contract_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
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
