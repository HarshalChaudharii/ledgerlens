"""The world state that deterministic matching reads (PRODUCT-SPEC §4, §6).

Plain frozen dataclasses: matching never imports SQLAlchemy, so it is tested without a database
and the repository (step 4) only has to translate rows into these records. Money is ``Decimal``.
Free text (``remarks``, invoice ``notes``) is untrusted and is never read by matching.
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Literal

from ledgerlens.extraction.schema import Invoice

Disposition = Literal["approved", "rejected_duplicate", "pending"]


@dataclass(frozen=True)
class Supplier:
    id: str
    name: str
    tax_id: str | None = None


@dataclass(frozen=True)
class PoLine:
    item_code: str
    qty: int
    unit_price: Decimal
    tax_rate: Decimal
    description: str = ""
    contract_id: str | None = None


@dataclass(frozen=True)
class PurchaseOrder:
    """One revision of a PO: a full snapshot of its lines."""

    id: str
    po_number: str
    revision: int
    supplier_id: str
    order_date: date
    lines: tuple[PoLine, ...]


@dataclass(frozen=True)
class Authorization:
    """Simulated approval of one PO revision (ADR-0004: not an RBAC system)."""

    id: str
    po_number: str
    po_revision: int
    approver_name: str
    approver_limit: Decimal
    approved_amount: Decimal
    approved_at: date


@dataclass(frozen=True)
class GrnLine:
    item_code: str
    qty_received: int
    qty_rejected: int = 0


@dataclass(frozen=True)
class GoodsReceipt:
    """Received against a PO number, whatever its revision."""

    id: str
    po_number: str
    received_date: date
    lines: tuple[GrnLine, ...]
    remarks: str | None = None


@dataclass(frozen=True)
class PriorInvoice:
    """An invoice already in the world state. ``disposition`` comes from scenario data, never
    from agent output."""

    id: str
    supplier_id: str
    invoice: Invoice
    disposition: Disposition
    ingest_seq: int


@dataclass(frozen=True)
class World:
    """Every record of one case. Only records dated on or before ``as_of`` are visible."""

    as_of: date
    suppliers: tuple[Supplier, ...]
    purchase_orders: tuple[PurchaseOrder, ...] = ()
    authorizations: tuple[Authorization, ...] = ()
    goods_receipts: tuple[GoodsReceipt, ...] = ()
    invoices: tuple[PriorInvoice, ...] = ()
