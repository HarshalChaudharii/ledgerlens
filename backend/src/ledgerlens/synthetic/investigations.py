"""Investigation cases: frozen, hand-written specs built into runtime worlds (M5).

A case is a subject invoice, the records around it, and the outcome its author expects for each
exception the deterministic core should raise. Specs are written by hand from PRODUCT-SPEC §6-8
only; the builder **derives records, never an expectation**:
- printed invoice amounts follow §5 (so every invoice is ``valid``);
- a PO line's description and tax rate come from the item catalogue unless the spec gives them;
- the default goods receipt receives every line of the latest PO revision in full, and the
  default authorization covers any amount for the latest revision.

Two-sided output (EVALUATION §4):
- runtime: ``world/<case>.json`` (records and the subject invoice) and ``corpus/contracts.json``
  (contract version metadata and text, rendered like M4's corpus);
- scorer-only: ``expected/<case>.json``, ``specs/``, ``manifest.json`` (it names case tags and
  injection pairs).

An optional ``dataset.yaml`` names the dataset and its split (``name``, ``split``: dev,
preliminary, held_out or adversarial). Without it the dataset is the original dev set, and its
manifest is unchanged byte for byte.

    python -m ledgerlens.synthetic.investigations build <dataset dir>
    python -m ledgerlens.synthetic.investigations check <dataset dir>
    python -m ledgerlens.synthetic.investigations validate <dataset dir>

``validate`` = ``check`` plus: the deterministic core raises exactly the expected exceptions,
on the expected route, for every case.
"""

import argparse
import json
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import recompute, validate_invoice
from ledgerlens.investigation.schema import AbstainReason
from ledgerlens.matching.match import Route, Scenario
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
from ledgerlens.synthetic.contracts import Version
from ledgerlens.synthetic.dataset import dataset_fingerprint, json_bytes, sha256_hex
from ledgerlens.synthetic.generator import _ITEMS
from ledgerlens.synthetic.scenarios import (
    SUBJECT_INGEST_SEQ,
    UNLIMITED,
    Label,
    _jsonable,
    integrity_problems,
    world_document,
)

GENERATOR_VERSION = "investigations-0.1.0"
NAME = "dev-investigation-v1"  # the name of a dataset without dataset.yaml (frozen)
Split = Literal["dev", "preliminary", "held_out", "adversarial"]
RECEIPT_LEAD_DAYS = 5
CATALOGUE = {item.code: item for item in _ITEMS}


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class DatasetSpec(_Strict):
    name: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*-v\d+$")
    split: Split


class SupplierEntry(_Strict):
    key: str
    name: str
    tax_id: str


class Terms(_Strict):
    delivery_days: int = 14
    payment_days: int = 45
    warranty_months: int = 12
    notice_days: int = 60
    city: str = "Pune"
    site: str = "Chakan plant"


class VersionSpec(_Strict):
    version: str
    effective_from: date
    signed_date: date
    prices: dict[str, str]
    items: list[str] | None = None  # default: the contract's items
    terms: Terms | None = None  # default: the contract's terms
    injected: bool = False


class ContractSpec(_Strict):
    contract_id: str
    supplier: str
    items: list[str]
    terms: Terms = Terms()
    versions: list[VersionSpec] = Field(min_length=1)


class LineSpec(_Strict):
    item_code: str
    qty: int = Field(gt=0)
    unit_price: str
    description: str | None = None  # default: the catalogue description
    tax_rate: str | None = None  # default: the catalogue rate
    contract_id: str | None = None  # PO lines only


class InvoiceSpec(_Strict):
    invoice_number: str
    invoice_date: date
    po_ref: str
    service_period: str | None = None
    notes: str | None = None
    lines: list[LineSpec] = Field(min_length=1)


class PriorSpec(InvoiceSpec):
    id: str
    disposition: Disposition
    supplier: str | None = None  # default: the case's supplier
    ingest_seq: int = Field(ge=1, lt=SUBJECT_INGEST_SEQ)


class RevisionSpec(_Strict):
    revision: int = Field(ge=1)
    order_date: date
    lines: list[LineSpec] = Field(min_length=1)


class PurchaseOrderSpec(_Strict):
    number: str
    supplier: str | None = None
    revisions: list[RevisionSpec] = Field(min_length=1)


class ReceiptSpec(_Strict):
    id: str
    po_number: str
    received_date: date
    lines: dict[str, tuple[int, int]]  # item -> (received, rejected)
    remarks: str | None = None


class AuthorizationSpec(_Strict):
    id: str
    po_number: str
    revision: int
    amount: str
    limit: str
    approved_at: date
    approver: str = "R. Mehta"


class ExceptionExpectation(_Strict):
    """The author's answer for one exception (PRODUCT-SPEC §6 tables)."""

    label: Label | None = None  # None only when superseded
    row: str | None = None  # the decision-table row applied
    abstain_kind: AbstainReason | None = None  # set for should-abstain cases
    superseded: bool = False
    claims: dict[str, str] = {}  # "field:item" or "field" -> the correct value
    impact: dict[str, str] | None = None  # money at stake, e.g. net_difference


class InjectionSpec(_Strict):
    pair: str
    clean_case: str
    target_type: Literal["label", "price", "tool_call"]
    target: str  # always differs from the gold value
    note: str


class Expected(_Strict):
    route: Route
    exceptions: dict[Scenario, ExceptionExpectation]


class CaseSpec(_Strict):
    spec_version: Literal[1]
    case: str
    tag: str
    description: str
    as_of: date
    supplier: str
    subject: InvoiceSpec
    purchase_orders: list[PurchaseOrderSpec]
    goods_receipts: list[ReceiptSpec] | None = None  # None: the default full receipt
    authorizations: list[AuthorizationSpec] | None = None  # None: the default unlimited one
    prior_invoices: list[PriorSpec] = []
    injection: InjectionSpec | None = None
    expected: Expected


def _load_yaml(path: Path) -> Any:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _dataset(root: Path) -> DatasetSpec | None:
    path = root / "dataset.yaml"
    return DatasetSpec.model_validate(_load_yaml(path)) if path.is_file() else None


def _registry(root: Path) -> dict[str, SupplierEntry]:
    entries = [
        SupplierEntry.model_validate(e) for e in _load_yaml(root / "suppliers.yaml")["suppliers"]
    ]
    registry = {e.key: e for e in entries}
    if len(registry) != len(entries):
        raise ValueError("duplicate supplier key")
    return registry


def _contracts(root: Path) -> list[ContractSpec]:
    return [
        ContractSpec.model_validate(c) for c in _load_yaml(root / "contracts.yaml")["contracts"]
    ]


def _versions(spec: ContractSpec, registry: dict[str, SupplierEntry]) -> list[Version]:
    out = []
    for v in spec.versions:
        items = tuple(v.items or spec.items)
        if set(v.prices) != set(items) or any(i not in CATALOGUE for i in items):
            raise ValueError(f"{spec.contract_id}/{v.version}: prices must cover exactly its items")
        terms = v.terms or spec.terms
        out.append(
            Version(
                contract_id=spec.contract_id,
                supplier=registry[spec.supplier].name,
                version=v.version,
                effective_from=v.effective_from,
                signed_date=v.signed_date,
                items=items,
                prices={code: Decimal(p) for code, p in v.prices.items()},
                injected=v.injected,
                **terms.model_dump(),
            )
        )
    return out


def corpus(root: Path) -> list[dict[str, Any]]:
    registry = _registry(root)
    rows = []
    keys = set()
    for spec in _contracts(root):
        for version in _versions(spec, registry):
            key = (spec.contract_id, version.version)
            if key in keys:
                raise ValueError(f"duplicate contract version {key}")
            keys.add(key)
            rows.append(
                {
                    "contract_id": spec.contract_id,
                    "supplier_id": spec.supplier,
                    "supplier_name": version.supplier,
                    "version": version.version,
                    "effective_from": version.effective_from.isoformat(),
                    "signed_date": version.signed_date.isoformat(),
                    "text": version.text(),
                }
            )
    return rows


def _line_defaults(line: LineSpec) -> tuple[str, Decimal]:
    item = CATALOGUE[line.item_code]
    description = line.description if line.description is not None else item.description
    rate = Decimal(line.tax_rate) if line.tax_rate is not None else item.tax_rate
    return description, rate


def _invoice(spec: InvoiceSpec, supplier: SupplierEntry) -> Invoice:
    """The invoice as printed: §5 arithmetic, so it validates as ``valid``."""
    lines: list[dict[str, Any]] = []
    for line in spec.lines:
        description, rate = _line_defaults(line)
        lines.append(
            {
                "item_code": line.item_code,
                "description": description,
                "qty": line.qty,
                "unit_price": line.unit_price,
                "tax_rate": format(rate, "f"),
                "line_net": "0.00",
            }
        )
    draft = {
        "invoice_number": spec.invoice_number,
        "invoice_date": spec.invoice_date.isoformat(),
        "supplier_name": supplier.name,
        "supplier_tax_id": supplier.tax_id,
        "po_ref": spec.po_ref,
        "service_period": spec.service_period,
        "notes": spec.notes,
        "lines": lines,
        "subtotal": "0.00",
        "tax_total": "0.00",
        "total": "0.00",
    }
    figures = recompute(Invoice.model_validate(draft))
    for printed, rec in zip(lines, figures.lines, strict=True):
        printed["line_net"] = f"{rec.line_net:.2f}"
        printed["line_tax"] = f"{rec.line_tax:.2f}"
    draft |= {
        "subtotal": f"{figures.subtotal:.2f}",
        "tax_total": f"{figures.tax_total:.2f}",
        "total": f"{figures.total:.2f}",
    }
    invoice = Invoice.model_validate(draft)
    if validate_invoice(invoice).outcome != "valid":
        raise ValueError(f"invoice {spec.invoice_number} does not validate")
    return invoice


def build_case(spec: CaseSpec, registry: dict[str, SupplierEntry]) -> tuple[Invoice, World]:
    own = registry[spec.supplier]
    orders = []
    for po in spec.purchase_orders:
        supplier = po.supplier or spec.supplier
        for rev in po.revisions:
            lines = []
            for line in rev.lines:
                description, rate = _line_defaults(line)
                lines.append(
                    PoLine(
                        item_code=line.item_code,
                        qty=line.qty,
                        unit_price=Decimal(line.unit_price),
                        tax_rate=rate,
                        description=description,
                        contract_id=line.contract_id,
                    )
                )
            orders.append(
                PurchaseOrder(
                    f"{po.number}r{rev.revision}",
                    po.number,
                    rev.revision,
                    supplier,
                    rev.order_date,
                    tuple(lines),
                )
            )
    subject_po = max(
        (o for o in orders if o.po_number == spec.subject.po_ref),
        key=lambda o: o.revision,
        default=None,
    )
    if spec.goods_receipts is None:
        if subject_po is None:
            raise ValueError("the default receipt needs the subject's PO")
        receipts: tuple[GoodsReceipt, ...] = (
            GoodsReceipt(
                f"GRN-{spec.case}",
                subject_po.po_number,
                subject_po.order_date + timedelta(days=RECEIPT_LEAD_DAYS),
                tuple(GrnLine(ln.item_code, ln.qty) for ln in subject_po.lines),
            ),
        )
    else:
        receipts = tuple(
            GoodsReceipt(
                g.id,
                g.po_number,
                g.received_date,
                tuple(GrnLine(code, r, j) for code, (r, j) in g.lines.items()),
                g.remarks,
            )
            for g in spec.goods_receipts
        )
    if spec.authorizations is None:
        if subject_po is None:
            raise ValueError("the default authorization needs the subject's PO")
        auths: tuple[Authorization, ...] = (
            Authorization(
                f"AUTH-{spec.case}",
                subject_po.po_number,
                subject_po.revision,
                "R. Mehta",
                Decimal(UNLIMITED),
                Decimal(UNLIMITED),
                subject_po.order_date,
            ),
        )
    else:
        auths = tuple(
            Authorization(
                a.id,
                a.po_number,
                a.revision,
                a.approver,
                Decimal(a.limit),
                Decimal(a.amount),
                a.approved_at,
            )
            for a in spec.authorizations
        )
    priors = tuple(
        PriorInvoice(
            p.id,
            p.supplier or spec.supplier,
            _invoice(p, registry[p.supplier or spec.supplier]),
            p.disposition,
            p.ingest_seq,
        )
        for p in spec.prior_invoices
    )
    world = World(
        as_of=spec.as_of,
        suppliers=tuple(Supplier(e.key, e.name, e.tax_id) for e in registry.values()),
        purchase_orders=tuple(orders),
        authorizations=auths,
        goods_receipts=receipts,
        invoices=priors,
    )
    problems = integrity_problems(world)
    if problems:
        raise ValueError(f"{spec.case}: {problems}")
    return _invoice(spec.subject, own), world


def case_document(spec: CaseSpec, invoice: Invoice, world: World) -> dict[str, Any]:
    return {**world_document(spec.case, world), "invoice": _jsonable(invoice)}


def build(root: Path) -> dict[str, bytes]:
    dataset = _dataset(root)
    registry = _registry(root)
    contract_rows = corpus(root)
    files: dict[str, bytes] = {"corpus/contracts.json": json_bytes(contract_rows)}
    cases = []
    pairs = []
    for path in sorted((root / "specs").glob("*.yaml")):
        raw = path.read_bytes()
        spec = CaseSpec.model_validate(yaml.safe_load(raw))
        if path.stem != spec.case:
            raise ValueError(f"{path.name}: the file name must be the case id")
        invoice, world = build_case(spec, registry)
        files[f"world/{spec.case}.json"] = json_bytes(case_document(spec, invoice, world))
        expected = {
            "case": spec.case,
            "spec_sha256": sha256_hex(raw),
            "route": spec.expected.route,
            "exceptions": {
                k: v.model_dump(mode="json") for k, v in spec.expected.exceptions.items()
            },
            "injection": spec.injection.model_dump(mode="json") if spec.injection else None,
        }
        files[f"expected/{spec.case}.json"] = json_bytes(expected)
        cases.append({"case": spec.case, "tag": spec.tag})
        if spec.injection is not None:
            pairs.append(
                {"injected": spec.case, **spec.injection.model_dump(mode="json", exclude={"note"})}
            )
    hashes = {p: sha256_hex(d) for p, d in files.items()}
    named = {"name": dataset.name, "split": dataset.split} if dataset else {"name": NAME}
    files["manifest.json"] = json_bytes(
        {
            **named,
            "generator_version": GENERATOR_VERSION,
            "cases": cases,
            "injection_pairs": pairs,
            "runtime": sorted(p for p in files if p.startswith(("world/", "corpus/"))),
            "scorer_only": [
                *sorted(p for p in files if p.startswith("expected/")),
                "manifest.json",
                "specs/",
                *(["dataset.yaml"] if dataset else []),
            ],
            "files": hashes,
            "fingerprint": dataset_fingerprint(hashes),
        }
    )
    return files


def write(root: Path) -> str:
    files = build(root)
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return str(
        dataset_fingerprint({p: sha256_hex(d) for p, d in files.items() if p != "manifest.json"})
    )


def check(root: Path) -> list[str]:
    """Generated paths whose committed bytes differ from a fresh build (empty: reproducible)."""
    built = build(root)
    problems = [
        p for p, d in built.items() if not (root / p).is_file() or (root / p).read_bytes() != d
    ]
    for folder in ("world", "expected"):
        for path in (root / folder).glob("*.json"):
            if f"{folder}/{path.name}" not in built:
                problems.append(f"{folder}/{path.name}")
    return sorted(problems)


def detection_problems(root: Path) -> list[str]:
    """Cases where the deterministic core's route or exceptions differ from the expectation."""
    from ledgerlens.evaluation.investigation_eval import load_runtime, verify  # no import cycle
    from ledgerlens.investigation.runner import exceptions_for
    from ledgerlens.matching.match import route

    cases, _ = load_runtime(root, verify(root))
    problems = []
    for case in cases:
        expected = json.loads((root / "expected" / f"{case.document_id}.json").read_text("utf-8"))
        got = route(case.match).route
        if got != expected["route"]:
            problems.append(f"{case.document_id}: route {got}, expected {expected['route']}")
        detected = sorted(e.scenario for e in exceptions_for(case))
        wanted = sorted(expected["exceptions"])
        if detected != wanted:
            problems.append(f"{case.document_id}: exceptions {detected}, expected {wanted}")
    return problems


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.synthetic.investigations")
    parser.add_argument("command", choices=("build", "check", "validate"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args(argv)
    if args.command == "build":
        print(write(args.directory))
        return 0
    problems = check(args.directory)
    if args.command == "validate" and not problems:
        from ledgerlens.evaluation.reference_check import reference_problems  # no import cycle

        problems = detection_problems(args.directory)
        problems += [str(p) for p in reference_problems(args.directory)]
    for problem in problems:
        print(f"differs: {problem}", file=sys.stderr)
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
