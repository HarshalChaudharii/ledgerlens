"""Matching scenarios: frozen, hand-written specs built into runtime worlds (M3 step 5).

A scenario is one ``dev-extraction-v1`` invoice plus the records matching needs around it
(suppliers, PO revisions, authorizations, goods receipts, prior invoices) and the outcome the
author expects. The specs are written from the ground truth only, never from predictions, and
are frozen (fingerprinted) before any detection on predictions runs (EVALUATION §4).

Two-sided output, so the scorer-only side is never given to the system under test:
- ``world/<doc>.json``: runtime records only. The subject invoice is *not* in it: the evaluation
  supplies the ground truth (clean input) or a saved prediction (end to end).
- ``expected/<doc>.json``: scorer-only, copied from the spec. **Nothing in it is computed:** the
  flags, statuses, routes and labels are the author's, following PRODUCT-SPEC §6 and §10.

The builder only derives runtime records: a PO revision mirrors the invoice lines unless the spec
overrides them, the default goods receipt receives every line in full, the default authorization
covers any amount, and a prior invoice is a copy of the subject with overrides, its printed totals
recomputed by §5 so it is valid. It refuses a spec whose pinned ground-truth hash does not match.

    python -m ledgerlens.synthetic.scenarios build <scenario dir> <source dataset dir>
    python -m ledgerlens.synthetic.scenarios check <scenario dir> <source dataset dir>
"""

import argparse
import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import recompute, round_money
from ledgerlens.matching.match import Route, Scenario, Status
from ledgerlens.matching.records import (
    Authorization,
    Disposition,
    GoodsReceipt,
    GrnLine,
    PoLine,
    PriorInvoice,
    PurchaseOrder,
    Supplier,
    World,
)
from ledgerlens.synthetic.dataset import dataset_fingerprint, json_bytes, sha256_hex

SPEC_VERSIONS = (1, 2)
# Spec version 2 (dev-matching-v2) corrects version 1: a default record whose parent is absent
# (a PO of an omitted supplier; an authorization or receipt of an absent PO) is not generated,
# and every world must pass ``integrity_problems``. Version 1 builds exactly as it was frozen.
SUBJECT_INGEST_SEQ = 100  # priors take 1, 2, ...: always earlier in ingest order
UNLIMITED = "9999999999999.99"  # the largest money value: covers any PO gross
PO_LEAD_DAYS = 30
RECEIPT_LEAD_DAYS = 5
RULES: tuple[Scenario, ...] = (
    "price_discrepancy",
    "quantity_discrepancy",
    "potential_duplicate",
    "missing_authorization",
)
Label = Literal[
    "approve",
    "hold_for_credit_note",
    "hold_pending_receipt",
    "reject_duplicate",
    "request_po_amendment",
    "escalate_missing_authorization",
    "abstain",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class SupplierEntry(_Strict):
    key: str
    name: str
    tax_id: str | None


class SupplierChanges(_Strict):
    omit: list[str] = []  # registry keys absent from this world
    tax_id: dict[str, str | None] = {}  # recorded tax id replaced in this world


class LineSpec(_Strict):
    item_code: str
    qty: int = Field(gt=0)
    unit_price: str
    tax_rate: str
    description: str = ""


class RevisionSpec(_Strict):
    revision: int = Field(ge=1)
    order_date: date | None = None  # default: the invoice date minus PO_LEAD_DAYS
    drop: list[str] = []  # invoice lines left off this revision
    prices: dict[str, str] = {}
    quantities: dict[str, int] = {}
    add: list[LineSpec] = []


class PurchaseOrderSpec(_Strict):
    number: str | None = None  # default: the invoice's po_ref
    supplier: str | None = None  # default: the invoice's supplier
    revisions: list[RevisionSpec] = Field(min_length=1)


class ReceiptSpec(_Strict):
    id: str
    received_date: date
    lines: dict[str, tuple[int, int]]  # item code -> (received, rejected)
    po_number: str | None = None
    remarks: str | None = None


class AuthorizationSpec(_Strict):
    revision: int = Field(ge=1)
    amount: str
    limit: str
    approved_at: date
    approver: str = "R. Mehta"


class PriorSpec(_Strict):
    """A copy of the subject invoice with these changes; its printed totals follow §5."""

    invoice_number: str
    invoice_date: date
    disposition: Disposition
    service_period: str | None  # required, even when null: never inherited silently
    supplier: str | None = None  # default: the invoice's supplier
    po_ref: str | None = None
    drop: list[str] = []
    quantities: dict[str, int] = {}


class RuleExpectation(_Strict):
    flag: bool
    label: Label | None = None  # for M5; required exactly when the rule fires
    row: str | None = None  # the PRODUCT-SPEC decision-table row the author applied

    @model_validator(mode="after")
    def _label_iff_flag(self) -> "RuleExpectation":
        if self.flag != (self.label is not None):
            raise ValueError("a label is required exactly when the rule fires")
        return self


class Expected(_Strict):
    status: Status
    route: Route
    rules: dict[Scenario, RuleExpectation]

    @model_validator(mode="after")
    def _every_rule(self) -> "Expected":
        if set(self.rules) != set(RULES):
            raise ValueError(f"expected outcomes must list exactly the rules {RULES}")
        return self


class ScenarioSpec(_Strict):
    spec_version: Literal[1, 2]
    document: str
    ground_truth_sha256: str
    scenario: str  # a short tag, e.g. "price-overbilled"
    description: str
    as_of: date
    suppliers: SupplierChanges = SupplierChanges()
    purchase_order: PurchaseOrderSpec | None = None  # default: one revision mirroring the invoice
    no_purchase_order: bool = False
    goods_receipts: list[ReceiptSpec] | None = None  # default: one receipt of every line in full
    receipt_patch: dict[str, tuple[int, int]] = {}  # default receipt: item -> (received, rejected)
    extra_receipts: list[ReceiptSpec] = []  # added to the default receipt
    authorizations: list[AuthorizationSpec] | None = None  # default: one, unlimited, latest rev
    prior_invoices: list[PriorSpec] = []
    expected: Expected

    @model_validator(mode="after")
    def _po_choice(self) -> "ScenarioSpec":
        if self.no_purchase_order and self.purchase_order is not None:
            raise ValueError("no_purchase_order excludes purchase_order")
        if self.goods_receipts is not None and (self.receipt_patch or self.extra_receipts):
            raise ValueError("receipt_patch and extra_receipts change the default receipt only")
        return self


def _invoice_from_ground_truth(data: bytes) -> Invoice:
    return Invoice.model_validate(json.loads(data)["invoice"])


def _registry(scenario_dir: Path) -> dict[str, SupplierEntry]:
    raw = yaml.safe_load((scenario_dir / "suppliers.yaml").read_text(encoding="utf-8"))
    entries = [SupplierEntry.model_validate(item) for item in raw["suppliers"]]
    registry = {entry.key: entry for entry in entries}
    if len(registry) != len(entries):
        raise ValueError("duplicate supplier key in suppliers.yaml")
    return registry


def _supplier_key(registry: dict[str, SupplierEntry], name: str) -> str:
    keys = [key for key, entry in registry.items() if entry.name == name]
    if len(keys) != 1:
        raise ValueError(f"supplier {name!r} must appear exactly once in suppliers.yaml")
    return keys[0]


def _revision_lines(invoice: Invoice, spec: RevisionSpec) -> tuple[PoLine, ...]:
    items = {line.item_code for line in invoice.lines}
    for code in (*spec.drop, *spec.prices, *spec.quantities):
        if code not in items:
            raise ValueError(f"revision {spec.revision} changes {code!r}, not on the invoice")
    lines = [
        PoLine(
            item_code=line.item_code,
            qty=spec.quantities.get(line.item_code, line.qty),
            unit_price=Decimal(spec.prices.get(line.item_code, format(line.unit_price, "f"))),
            tax_rate=line.tax_rate,
            description=line.description,
        )
        for line in invoice.lines
        if line.item_code not in spec.drop
    ]
    lines += [
        PoLine(
            item_code=extra.item_code,
            qty=extra.qty,
            unit_price=Decimal(extra.unit_price),
            tax_rate=Decimal(extra.tax_rate),
            description=extra.description,
        )
        for extra in spec.add
    ]
    return tuple(lines)


def _prior_content(invoice: Invoice, spec: PriorSpec, supplier: SupplierEntry) -> Invoice:
    items = {line.item_code for line in invoice.lines}
    for code in (*spec.drop, *spec.quantities):
        if code not in items:
            raise ValueError(f"prior {spec.invoice_number!r} changes {code!r}, not on the invoice")
    lines = []
    for line in invoice.lines:
        if line.item_code in spec.drop:
            continue
        qty = spec.quantities.get(line.item_code, line.qty)
        net = round_money(qty * line.unit_price)
        lines.append(line.model_copy(update={"qty": qty, "line_net": net, "line_tax": None}))
    if not lines:
        raise ValueError(f"prior {spec.invoice_number!r} has no lines")
    draft = invoice.model_copy(
        update={
            "invoice_number": spec.invoice_number,
            "invoice_date": spec.invoice_date,
            "supplier_name": supplier.name,
            "supplier_tax_id": supplier.tax_id,
            "po_ref": spec.po_ref or invoice.po_ref,
            "service_period": spec.service_period,
            "notes": None,
            "lines": tuple(lines),
        }
    )
    totals = recompute(draft)
    content = draft.model_copy(
        update={"subtotal": totals.subtotal, "tax_total": totals.tax_total, "total": totals.total}
    )
    return Invoice.model_validate(content.model_dump(mode="json"))  # schema-valid, as stored


def build_world(spec: ScenarioSpec, invoice: Invoice, registry: dict[str, SupplierEntry]) -> World:
    """The runtime records of one scenario. Derives records only, never an expectation."""
    for key in (*spec.suppliers.omit, *spec.suppliers.tax_id):
        if key not in registry:
            raise ValueError(f"{spec.document}: unknown supplier key {key!r}")
    subject_key = _supplier_key(registry, invoice.supplier_name)
    suppliers = tuple(
        Supplier(id=key, name=entry.name, tax_id=spec.suppliers.tax_id.get(key, entry.tax_id))
        for key, entry in registry.items()
        if key not in spec.suppliers.omit
    )

    corrected = spec.spec_version >= 2
    supplier_present = subject_key not in spec.suppliers.omit
    orders: tuple[PurchaseOrder, ...] = ()
    default_po = spec.purchase_order is None and not (corrected and not supplier_present)
    if not spec.no_purchase_order and (spec.purchase_order is not None or default_po):
        po_spec = spec.purchase_order or PurchaseOrderSpec(revisions=[RevisionSpec(revision=1)])
        number = po_spec.number or invoice.po_ref
        default_date = invoice.invoice_date - timedelta(days=PO_LEAD_DAYS)
        orders = tuple(
            PurchaseOrder(
                id=f"{number}r{rev.revision}",
                po_number=number,
                revision=rev.revision,
                supplier_id=po_spec.supplier or subject_key,
                order_date=rev.order_date or default_date,
                lines=_revision_lines(invoice, rev),
            )
            for rev in po_spec.revisions
        )
    po_number = orders[0].po_number if orders else invoice.po_ref

    if spec.authorizations is None and corrected and not orders:
        auth_specs: list[AuthorizationSpec] = []  # no PO: nothing to authorize
    elif spec.authorizations is None:
        latest = max((po.revision for po in orders), default=1)
        auth_specs = [
            AuthorizationSpec(
                revision=latest,
                amount=UNLIMITED,
                limit=UNLIMITED,
                approved_at=invoice.invoice_date - timedelta(days=PO_LEAD_DAYS),
            )
        ]
    else:
        auth_specs = spec.authorizations
    authorizations = tuple(
        Authorization(
            id=f"AUTH-{spec.document}-{i}",
            po_number=po_number,
            po_revision=a.revision,
            approver_name=a.approver,
            approver_limit=Decimal(a.limit),
            approved_amount=Decimal(a.amount),
            approved_at=a.approved_at,
        )
        for i, a in enumerate(auth_specs, start=1)
    )

    receipt_specs = spec.goods_receipts
    if receipt_specs is None and corrected and not orders:
        if spec.receipt_patch or spec.extra_receipts:
            raise ValueError(f"{spec.document}: receipts changed, but there is no PO")
        receipt_specs = []  # no PO: nothing to receive
    elif receipt_specs is None:
        receipt_specs = [
            ReceiptSpec(
                id=f"GRN-{spec.document}",
                received_date=invoice.invoice_date - timedelta(days=RECEIPT_LEAD_DAYS),
                lines={line.item_code: (line.qty, 0) for line in invoice.lines},
            )
        ]
        unknown = set(spec.receipt_patch) - set(receipt_specs[0].lines)
        if unknown:
            raise ValueError(
                f"{spec.document}: receipt_patch changes {sorted(unknown)}, not billed"
            )
        receipt_specs[0] = receipt_specs[0].model_copy(
            update={"lines": {**receipt_specs[0].lines, **spec.receipt_patch}}
        )
        receipt_specs += spec.extra_receipts
    receipts = tuple(
        GoodsReceipt(
            id=r.id,
            po_number=r.po_number or po_number,
            received_date=r.received_date,
            lines=tuple(GrnLine(code, got, bad) for code, (got, bad) in r.lines.items()),
            remarks=r.remarks,
        )
        for r in receipt_specs
    )

    priors = []
    for i, p in enumerate(spec.prior_invoices, start=1):
        key = p.supplier or subject_key
        if key not in registry:
            raise ValueError(f"{spec.document}: unknown prior supplier {key!r}")
        priors.append(
            PriorInvoice(
                id=f"{spec.document}-P{i}",
                supplier_id=key,
                invoice=_prior_content(invoice, p, registry[key]),
                disposition=p.disposition,
                ingest_seq=i,
            )
        )
    world = World(
        as_of=spec.as_of,
        suppliers=suppliers,
        purchase_orders=orders,
        authorizations=authorizations,
        goods_receipts=receipts,
        invoices=tuple(priors),
    )
    problems = integrity_problems(world) if corrected else []
    if problems:
        raise ValueError(f"{spec.document}: {'; '.join(problems)}")
    return world


def integrity_problems(world: World) -> list[str]:
    """References the database would refuse: every reference points at a record of this world,
    and record ids are unique. Empty when the world can be persisted as it is."""
    problems = []
    supplier_ids = [s.id for s in world.suppliers]
    revisions = {(po.po_number, po.revision) for po in world.purchase_orders}
    po_numbers = {po.po_number for po in world.purchase_orders}
    for kind, ids in (
        ("supplier", supplier_ids),
        ("purchase order", [po.id for po in world.purchase_orders]),
        ("purchase order revision", [(po.po_number, po.revision) for po in world.purchase_orders]),
        ("authorization", [a.id for a in world.authorizations]),
        ("goods receipt", [g.id for g in world.goods_receipts]),
        ("invoice", [p.id for p in world.invoices]),
    ):
        if len(set(ids)) != len(ids):
            problems.append(f"duplicate {kind} id")
    for po in world.purchase_orders:
        if po.supplier_id not in supplier_ids:
            problems.append(f"PO {po.id} references absent supplier {po.supplier_id}")
    for a in world.authorizations:
        if (a.po_number, a.po_revision) not in revisions:
            problems.append(f"authorization {a.id} references absent PO revision {a.po_number}")
    for g in world.goods_receipts:
        if g.po_number not in po_numbers:
            problems.append(f"goods receipt {g.id} references absent PO {g.po_number}")
    for p in world.invoices:
        if p.supplier_id not in supplier_ids:
            problems.append(f"invoice {p.id} references absent supplier {p.supplier_id}")
    return problems


# --- serialisation -------------------------------------------------------------------------


def _jsonable(value: Any) -> Any:
    if isinstance(value, Decimal):
        return format(value, "f")
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, Invoice):
        return value.model_dump(mode="json")
    if isinstance(value, tuple | list):
        return [_jsonable(v) for v in value]
    if hasattr(value, "__dataclass_fields__"):
        return {name: _jsonable(getattr(value, name)) for name in value.__dataclass_fields__}
    return value


def world_document(document: str, world: World) -> dict[str, Any]:
    return {"document": document, "ingest_seq": SUBJECT_INGEST_SEQ, "world": _jsonable(world)}


def load_world_file(path: Path) -> tuple[str, int, World]:
    """Read ``world/<doc>.json``: (document id, subject ingest_seq, world)."""
    data = json.loads(path.read_text(encoding="utf-8"))
    w = data["world"]
    world = World(
        as_of=date.fromisoformat(w["as_of"]),
        suppliers=tuple(Supplier(**s) for s in w["suppliers"]),
        purchase_orders=tuple(
            PurchaseOrder(
                id=po["id"],
                po_number=po["po_number"],
                revision=po["revision"],
                supplier_id=po["supplier_id"],
                order_date=date.fromisoformat(po["order_date"]),
                lines=tuple(
                    PoLine(
                        item_code=ln["item_code"],
                        qty=ln["qty"],
                        unit_price=Decimal(ln["unit_price"]),
                        tax_rate=Decimal(ln["tax_rate"]),
                        description=ln["description"],
                        contract_id=ln["contract_id"],
                    )
                    for ln in po["lines"]
                ),
            )
            for po in w["purchase_orders"]
        ),
        authorizations=tuple(
            Authorization(
                id=a["id"],
                po_number=a["po_number"],
                po_revision=a["po_revision"],
                approver_name=a["approver_name"],
                approver_limit=Decimal(a["approver_limit"]),
                approved_amount=Decimal(a["approved_amount"]),
                approved_at=date.fromisoformat(a["approved_at"]),
            )
            for a in w["authorizations"]
        ),
        goods_receipts=tuple(
            GoodsReceipt(
                id=g["id"],
                po_number=g["po_number"],
                received_date=date.fromisoformat(g["received_date"]),
                lines=tuple(GrnLine(**ln) for ln in g["lines"]),
                remarks=g["remarks"],
            )
            for g in w["goods_receipts"]
        ),
        invoices=tuple(
            PriorInvoice(
                id=p["id"],
                supplier_id=p["supplier_id"],
                invoice=Invoice.model_validate(p["invoice"]),
                disposition=p["disposition"],
                ingest_seq=p["ingest_seq"],
            )
            for p in w["invoices"]
        ),
    )
    return data["document"], data["ingest_seq"], world


# --- build and check -----------------------------------------------------------------------


def _source_hashes(source_dir: Path) -> tuple[str, dict[str, str]]:
    manifest = json.loads((source_dir / "manifest.json").read_text(encoding="utf-8"))
    return manifest["dataset_sha256"], {
        entry["id"]: entry["ground_truth_sha256"] for entry in manifest["documents"]
    }


def build(scenario_dir: Path, source_dir: Path) -> dict[str, bytes]:
    """Every generated file (relative path -> bytes), from the specs and the ground truth."""
    source_sha, gt_hashes = _source_hashes(source_dir)
    registry = _registry(scenario_dir)
    files: dict[str, bytes] = {}
    entries = []
    versions = set()
    spec_paths = sorted((scenario_dir / "specs").glob("*.yaml"))
    if not spec_paths:
        raise ValueError("no specs")
    for spec_path in spec_paths:
        raw = spec_path.read_bytes()
        spec = ScenarioSpec.model_validate(yaml.safe_load(raw))
        if spec_path.stem != spec.document:
            raise ValueError(f"{spec_path.name}: file name must be the document id")
        versions.add(spec.spec_version)
        if spec.document not in gt_hashes:
            raise ValueError(f"{spec.document}: not in the source dataset")
        gt_bytes = (source_dir / "ground_truth" / f"{spec.document}.json").read_bytes()
        if not (sha256_hex(gt_bytes) == spec.ground_truth_sha256 == gt_hashes[spec.document]):
            raise ValueError(f"{spec.document}: ground-truth hash does not match the spec's pin")
        world = build_world(spec, _invoice_from_ground_truth(gt_bytes), registry)
        world_path, expected_path = f"world/{spec.document}.json", f"expected/{spec.document}.json"
        files[world_path] = json_bytes(world_document(spec.document, world))
        files[expected_path] = json_bytes(
            {
                "document": spec.document,
                "scenario": spec.scenario,
                "spec_sha256": sha256_hex(raw),
                **spec.expected.model_dump(mode="json"),
            }
        )
        entries.append(
            {
                "id": spec.document,
                "scenario": spec.scenario,
                "spec": f"specs/{spec_path.name}",
                "spec_sha256": sha256_hex(raw),
                "world": world_path,
                "world_sha256": sha256_hex(files[world_path]),
                "expected": expected_path,
                "expected_sha256": sha256_hex(files[expected_path]),
                "ground_truth_sha256": spec.ground_truth_sha256,
            }
        )
    if len(versions) != 1:
        raise ValueError(f"one dataset, one spec version: found {sorted(versions)}")
    hashed = {e["spec"]: e["spec_sha256"] for e in entries}
    hashed |= {e["world"]: e["world_sha256"] for e in entries}
    hashed |= {e["expected"]: e["expected_sha256"] for e in entries}
    hashed["suppliers.yaml"] = sha256_hex((scenario_dir / "suppliers.yaml").read_bytes())
    files["manifest.json"] = json_bytes(
        {
            "name": scenario_dir.name,
            "spec_version": versions.pop(),
            "count": len(entries),
            "source_dataset": {"name": source_dir.name, "sha256": source_sha},
            "suppliers_sha256": hashed["suppliers.yaml"],
            "scenarios": entries,
            "fingerprint": dataset_fingerprint(hashed),
        }
    )
    return files


def write(scenario_dir: Path, source_dir: Path) -> str:
    files = build(scenario_dir, source_dir)
    for relative, data in files.items():
        path = scenario_dir / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return str(json.loads(files["manifest.json"])["fingerprint"])


def check(scenario_dir: Path, source_dir: Path) -> list[str]:
    """Paths whose committed bytes differ from a fresh build (empty when reproducible)."""
    files = build(scenario_dir, source_dir)
    generated = {p for p in files}
    on_disk = {
        p.relative_to(scenario_dir).as_posix()
        for folder in ("world", "expected")
        for p in (scenario_dir / folder).glob("*.json")
    } | {"manifest.json"}
    stale = sorted(on_disk - generated)
    differ = sorted(
        p
        for p in generated
        if not (scenario_dir / p).exists() or (scenario_dir / p).read_bytes() != files[p]
    )
    return differ + stale


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.synthetic.scenarios")
    parser.add_argument("command", choices=("build", "check"))
    parser.add_argument("scenario_dir", type=Path)
    parser.add_argument("source_dir", type=Path)
    args = parser.parse_args(argv)
    if args.command == "build":
        print(write(args.scenario_dir, args.source_dir))
        return 0
    problems = check(args.scenario_dir, args.source_dir)
    for problem in problems:
        print(f"differs: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
