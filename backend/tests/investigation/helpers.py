"""Builders for investigation tests: the §6.5 hard-hat case and variants, in memory."""

from datetime import date
from decimal import Decimal

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import recompute
from ledgerlens.investigation.search import ChunkHit, ListSearch
from ledgerlens.investigation.tools import CaseContext
from ledgerlens.investigation.versions import ContractMeta
from ledgerlens.matching.match import detect
from ledgerlens.matching.records import (
    Authorization,
    GoodsReceipt,
    GrnLine,
    PoLine,
    PriorInvoice,
    PurchaseOrder,
    Supplier,
    World,
)
from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.synthetic.contracts import Version

KONKAN = Supplier("konkan", "Konkan Safety Equipment Co", "SYN-TX-51983")
SAHYADRI = Supplier("sahyadri", "Sahyadri Packaging Works", "SYN-TX-84512")
ORDER_DATE = date(2026, 3, 10)
AS_OF = date(2026, 4, 15)
# (version, effective_from, signed_date, HAT-02 price or None when the item is not listed)
C77 = (
    ("base", date(2025, 4, 1), date(2025, 3, 18), "300.00"),
    ("A1", date(2025, 10, 1), date(2025, 9, 15), "315.00"),
    ("A2", date(2026, 2, 1), date(2026, 1, 20), "298.00"),
)


def invoice(
    lines: list[tuple[str, int, str, str]],
    *,
    number: str = "HH/26/0412",
    on: date = date(2026, 4, 2),
    po_ref: str = "PO-1042",
    supplier: Supplier = KONKAN,
    notes: str | None = None,
) -> Invoice:
    """An invoice printed by §5 arithmetic. ``lines``: (item, qty, unit price, tax rate)."""
    draft = Invoice.model_validate(
        {
            "invoice_number": number,
            "invoice_date": on.isoformat(),
            "supplier_name": supplier.name,
            "supplier_tax_id": supplier.tax_id,
            "po_ref": po_ref,
            "notes": notes,
            "lines": [
                {
                    "item_code": i,
                    "description": i,
                    "qty": q,
                    "unit_price": p,
                    "tax_rate": r,
                    "line_net": "0.00",
                }
                for i, q, p, r in lines
            ],
            "subtotal": "0.00",
            "tax_total": "0.00",
            "total": "0.00",
        }
    )
    figures = recompute(draft)
    data = draft.model_dump(mode="json")
    for line, rec in zip(data["lines"], figures.lines, strict=True):
        line["line_net"] = f"{rec.line_net:.2f}"
    data |= {
        "subtotal": f"{figures.subtotal:.2f}",
        "tax_total": f"{figures.tax_total:.2f}",
        "total": f"{figures.total:.2f}",
    }
    return Invoice.model_validate(data)


def contract(
    contract_id: str = "C-77",
    supplier: Supplier = KONKAN,
    versions: tuple[tuple[str, date, date, str | None], ...] = C77,
) -> tuple[list[ContractMeta], list[ChunkHit]]:
    """Version metadata and every clause chunk, rendered like the M4 corpus."""
    meta, chunks = [], []
    for name, effective, signed, price in versions:
        items = ("HAT-02", "VEST-05") if price is not None else ("VEST-05",)
        prices = {"VEST-05": Decimal("145.00")} | ({"HAT-02": Decimal(price)} if price else {})
        text = Version(
            contract_id,
            supplier.name,
            name,
            effective,
            signed,
            items,
            prices,
            14,
            45,
            12,
            60,
            "Pune",
            "Chakan plant",
            False,
        ).text()
        meta.append(ContractMeta(contract_id, supplier.id, name, effective, signed))
        chunks += [ChunkHit(contract_id, name, c.clause, c.text) for c in chunk_contract(text)]
    return meta, chunks


def price_chunks(chunks: list[ChunkHit]) -> list[ChunkHit]:
    return [c for c in chunks if c.clause == 2]


def case(
    *,
    po_price: str = "298.00",
    invoice_price: str = "315.00",
    qty: int = 200,
    contract_id: str | None = "C-77",
    meta: list[ContractMeta] | None = None,
    as_of: date = AS_OF,
    order_date: date = ORDER_DATE,
    notes: str | None = None,
    extra_priors: tuple[PriorInvoice, ...] = (),
    receipts: tuple[GoodsReceipt, ...] | None = None,
    authorizations: tuple[Authorization, ...] | None = None,
    subject: Invoice | None = None,
    orders: tuple[PurchaseOrder, ...] = (),
) -> CaseContext:
    po = PurchaseOrder(
        "PO-1042r1",
        "PO-1042",
        1,
        KONKAN.id,
        order_date,
        (
            PoLine(
                "HAT-02",
                qty,
                Decimal(po_price),
                Decimal("0.18"),
                "Hard hat with chin strap",
                contract_id,
            ),
        ),
    )
    other = PurchaseOrder(
        "PO-2001r1",
        "PO-2001",
        1,
        SAHYADRI.id,
        date(2026, 2, 1),
        (PoLine("HAT-02", 50, Decimal("250.00"), Decimal("0.18")),),
    )
    spw = PriorInvoice(
        "inv-001-spw",
        SAHYADRI.id,
        invoice(
            [("HAT-02", 50, "250.00", "0.18")],
            number="SPW/26/0091",
            on=date(2026, 2, 15),
            po_ref="PO-2001",
            supplier=SAHYADRI,
        ),
        "approved",
        1,
    )
    world = World(
        as_of=as_of,
        suppliers=(KONKAN, SAHYADRI),
        purchase_orders=(po, other, *orders),
        authorizations=authorizations
        if authorizations is not None
        else (
            Authorization(
                "AUTH-1",
                "PO-1042",
                1,
                "R. Mehta",
                Decimal("9999999.00"),
                Decimal("9999999.00"),
                order_date,
            ),
        ),
        goods_receipts=receipts
        if receipts is not None
        else (GoodsReceipt("GRN-1", "PO-1042", date(2026, 3, 15), (GrnLine("HAT-02", qty),)),),
        invoices=(spw, *extra_priors),
    )
    subject = subject or invoice([("HAT-02", qty, invoice_price, "0.18")], notes=notes)
    if meta is None:
        meta = contract()[0]
    match = detect(subject, document_id="inv-001", ingest_seq=100, world=world)
    return CaseContext("inv-001", 100, subject, world, tuple(meta), match)


def hard_hat(**kwargs: object) -> tuple[CaseContext, ListSearch]:
    """The §6.5 case with a search over C-77's chunks (price clauses ranked first)."""
    meta, chunks = contract()
    ranked = price_chunks(chunks) + [c for c in chunks if c.clause != 2]
    return case(meta=meta, **kwargs), ListSearch(ranked)  # type: ignore[arg-type]
