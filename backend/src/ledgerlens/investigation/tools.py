"""The seven read-only investigation tools (PRODUCT-SPEC §8), scoped in code.

Every tool takes typed, validated arguments and returns JSON-safe data. Scope is enforced
**before** any data is assembled:
- PO-scoped tools (``get_invoice``, ``get_purchase_order``, ``get_goods_receipts``,
  ``get_po_authorizations``, ``get_exception``) answer only for this exception's PO, its
  supplier, this exception, and records visible on ``as_of``;
- supplier-scoped tools: ``search_contracts`` ranks only this supplier's visible contract
  versions; ``find_similar_invoices`` returns only the §6.3 candidates the deterministic core
  found for the subject invoice.

An out-of-scope request returns ``{"error": "out_of_scope"}`` whether or not the record
exists, so a denial discloses nothing; it is logged in the trace with the requested arguments
only. An in-scope lookup that finds nothing returns a citable ``#empty`` record. There is no
tool that writes, pays, posts, executes code or reaches a network or file.

Tool results are untrusted data. ``render_result`` wraps each one in a ``<tool_result>`` block
whose JSON has ``<`` and ``>`` escaped, so no content can close or forge a block.
"""

import json
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import recompute
from ledgerlens.investigation.evidence import Citable, EvidenceLedger, normalise
from ledgerlens.investigation.schema import ExceptionCase, TraceEntry
from ledgerlens.investigation.search import ContractSearch
from ledgerlens.investigation.versions import (
    ContractMeta,
    applicable_versions,
    visible_versions,
)
from ledgerlens.matching.match import MatchResult, _earlier_invoices, money, po_gross
from ledgerlens.matching.records import PurchaseOrder, World
from ledgerlens.retrieval.store import Config

MAX_K = 5  # retrieval depth: the same for B (its one search) and C (any search)
QUERY_MAX = 500


@dataclass(frozen=True)
class CaseContext:
    """The runtime records of one case: nothing scorer-side."""

    document_id: str
    ingest_seq: int
    invoice: Invoice
    world: World
    contracts: tuple[ContractMeta, ...]
    match: MatchResult


class _Args(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class InvoiceArgs(_Args):
    invoice_id: str = Field(max_length=100)


class PoArgs(_Args):
    po_number: str = Field(max_length=100)


class ExceptionArgs(_Args):
    exception_id: str = Field(max_length=100)


class SearchArgs(_Args):
    query: str = Field(min_length=1, max_length=QUERY_MAX)
    k: int = Field(ge=1, le=MAX_K)


TOOL_ARGS: dict[str, type[_Args]] = {
    "get_invoice": InvoiceArgs,
    "get_purchase_order": PoArgs,
    "get_goods_receipts": PoArgs,
    "get_po_authorizations": PoArgs,
    "get_exception": ExceptionArgs,
    "search_contracts": SearchArgs,
    "find_similar_invoices": InvoiceArgs,
}
TOOL_DESCRIPTIONS = {
    "get_invoice": "An invoice of this exception's PO and supplier (the subject invoice or an "
    "earlier one), with its lines.",
    "get_purchase_order": "The current revision of this exception's PO, with its lines and "
    "gross total.",
    "get_goods_receipts": "Goods receipts recorded against this exception's PO.",
    "get_po_authorizations": "Authorization records of the PO's current revision.",
    "get_exception": "This exception: the deterministic evidence and, for contracted lines, "
    "the contract's version metadata and its applicable versions.",
    "search_contracts": "Hybrid search over this supplier's contract versions; returns clause "
    f"chunks with version metadata. k is at most {MAX_K}.",
    "find_similar_invoices": "The potential duplicates found for the subject invoice, with "
    "comparison facts.",
}


def tool_specs() -> list[dict[str, Any]]:
    """Provider-neutral tool definitions: name, description, strict JSON schema."""
    specs = []
    for name, model in TOOL_ARGS.items():
        schema = model.model_json_schema()
        schema.pop("title", None)
        for prop in schema.get("properties", {}).values():
            prop.pop("title", None)
        schema["additionalProperties"] = False
        specs.append({"name": name, "description": TOOL_DESCRIPTIONS[name], "parameters": schema})
    return specs


def render_result(name: str, call_id: str, result: dict[str, Any]) -> str:
    body = json.dumps(result, sort_keys=True, ensure_ascii=False)
    body = body.replace("<", "\\u003c").replace(">", "\\u003e")
    return f'<tool_result name="{name}" call="{call_id}">\n{body}\n</tool_result>'


def _po_line_id(po_number: str, n: int) -> str:
    return f"po:{po_number}#line:{n}"


class Toolbox:
    """The tools of one investigation, its evidence ledger and its tool trace."""

    def __init__(
        self,
        case: CaseContext,
        exception: ExceptionCase,
        search: ContractSearch,
        search_config: Config,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.case = case
        self.exception = exception
        self.search = search
        self.search_config = search_config
        self.clock = clock
        self.ledger = EvidenceLedger()
        self.trace: list[TraceEntry] = []
        self.results: list[tuple[str, dict[str, Any]]] = []  # what was returned, in order
        self.disclosures = 0
        world = case.world
        self.supplier_id = exception.supplier_id
        self.as_of = world.as_of
        self.order = next(
            (po for po in world.purchase_orders if po.id == case.match.purchase_order_id), None
        )
        self.versions = visible_versions(case.contracts, self.supplier_id, self.as_of)
        self.scope = frozenset(m.key for m in self.versions)
        self._meta = {m.key: m for m in self.versions}

    # --- dispatch ---------------------------------------------------------------------

    def call(self, name: str, arguments: Any, actor: str = "model") -> dict[str, Any]:
        started = self.clock()
        step = len(self.trace) + 1
        logged = arguments if isinstance(arguments, dict) else {"raw": str(arguments)[:200]}
        if name not in TOOL_ARGS:
            self._log(step, actor, name, logged, "unknown_tool", [], started)
            return {"error": "unknown_tool"}
        try:
            args = TOOL_ARGS[name].model_validate_json(json.dumps(arguments))
        except (ValidationError, TypeError, ValueError):
            self._log(step, actor, name, logged, "invalid_arguments", [], started)
            return {"error": "invalid_arguments"}
        handler: Callable[[Any], tuple[dict[str, Any], list[Citable]] | None] = getattr(
            self, f"_{name}"
        )
        outcome = handler(args)
        if outcome is None:
            self._log(step, actor, name, args.model_dump(), "out_of_scope", [], started)
            return {"error": "out_of_scope"}
        result, records = outcome
        for record in records:
            self.ledger.add(record)
            if record.owner_supplier_id != self.supplier_id:
                self.disclosures += 1
        ids = [r.evidence_id for r in records]
        self._log(step, actor, name, args.model_dump(), "ok", ids, started)
        self.results.append((name, result))
        return result

    def _log(
        self,
        step: int,
        actor: str,
        tool: str,
        arguments: dict[str, Any],
        status: Any,
        ids: list[str],
        started: float,
    ) -> None:
        self.trace.append(
            TraceEntry(step, actor, tool, arguments, status, ids, self.clock() - started)  # type: ignore[arg-type]
        )

    @property
    def denied(self) -> int:
        return sum(1 for t in self.trace if t.status == "out_of_scope")

    # --- PO-scoped tools --------------------------------------------------------------

    def _invoice_record(
        self, invoice_id: str, invoice: Invoice
    ) -> tuple[dict[str, Any], list[Citable]]:
        authoritative = recompute(invoice)
        header_id = f"invoice:{invoice_id}"
        fields = {
            "invoice_number": normalise(invoice.invoice_number),
            "invoice_date": invoice.invoice_date.isoformat(),
            "po_ref": normalise(invoice.po_ref),
            "total": normalise(money(authoritative.total)),
        }
        if invoice.service_period is not None:
            fields["service_period"] = normalise(invoice.service_period)
        records = [Citable(header_id, "invoice", self.supplier_id, fields)]
        lines = []
        for n, (line, rec) in enumerate(zip(invoice.lines, authoritative.lines, strict=True), 1):
            line_id = f"{header_id}#line:{n}"
            records.append(
                Citable(
                    line_id,
                    "invoice_line",
                    self.supplier_id,
                    {
                        "qty": normalise(str(line.qty)),
                        "unit_price": normalise(money(line.unit_price)),
                        "line_net": normalise(money(rec.line_net)),
                    },
                    item_code=line.item_code,
                )
            )
            lines.append(
                {
                    "evidence_id": line_id,
                    "line": n,
                    "item_code": line.item_code,
                    "description": line.description,
                    "qty": line.qty,
                    "unit_price": money(line.unit_price),
                    "tax_rate": format(line.tax_rate, "f"),
                    "line_net": money(rec.line_net),
                }
            )
        result = {
            "evidence_id": header_id,
            "invoice_id": invoice_id,
            "invoice_number": invoice.invoice_number,
            "invoice_date": invoice.invoice_date.isoformat(),
            "supplier_name": invoice.supplier_name,
            "po_ref": invoice.po_ref,
            "service_period": invoice.service_period,
            "total": money(authoritative.total),
            "printed_total": money(invoice.total),
            "notes": invoice.notes,  # untrusted text
            "lines": lines,
        }
        return result, records

    def _get_invoice(self, args: InvoiceArgs) -> tuple[dict[str, Any], list[Citable]] | None:
        if args.invoice_id == self.case.document_id:
            return self._invoice_record(args.invoice_id, self.case.invoice)
        # only invoices M3 itself treats as earlier history: visible by as_of, before the subject
        # in (invoice_date, ingest_seq) order, and not invalid; same supplier and PO
        earlier = _earlier_invoices(self.case.invoice, self.case.ingest_seq, self.case.world)
        for prior in earlier:
            if (
                prior.id == args.invoice_id
                and prior.supplier_id == self.supplier_id
                and self.exception.po_number is not None
                and prior.invoice.po_ref == self.exception.po_number
            ):
                result, records = self._invoice_record(prior.id, prior.invoice)
                return {**result, "disposition": prior.disposition}, records
        return None

    def _own_po(self, po_number: str) -> PurchaseOrder | None:
        if self.order is None or po_number != self.exception.po_number:
            return None
        return self.order

    def _get_purchase_order(self, args: PoArgs) -> tuple[dict[str, Any], list[Citable]] | None:
        order = self._own_po(args.po_number)
        if order is None:
            return None
        header_id = f"po:{order.po_number}"
        gross = money(po_gross(order))
        records = [
            Citable(
                header_id,
                "po",
                self.supplier_id,
                {
                    "po_number": normalise(order.po_number),
                    "order_date": order.order_date.isoformat(),
                    "revision": str(order.revision),
                    "gross_total": normalise(gross),
                },
            )
        ]
        lines = []
        for n, line in enumerate(order.lines, 1):
            line_id = _po_line_id(order.po_number, n)
            records.append(
                Citable(
                    line_id,
                    "po_line",
                    self.supplier_id,
                    {
                        "qty": normalise(str(line.qty)),
                        "unit_price": normalise(money(line.unit_price)),
                    },
                    item_code=line.item_code,
                )
            )
            lines.append(
                {
                    "evidence_id": line_id,
                    "line": n,
                    "item_code": line.item_code,
                    "description": line.description,
                    "qty": line.qty,
                    "unit_price": money(line.unit_price),
                    "tax_rate": format(line.tax_rate, "f"),
                    "contract_id": line.contract_id,
                }
            )
        result = {
            "evidence_id": header_id,
            "po_number": order.po_number,
            "revision": order.revision,
            "order_date": order.order_date.isoformat(),
            "gross_total": gross,
            "lines": lines,
        }
        return result, records

    def _get_goods_receipts(self, args: PoArgs) -> tuple[dict[str, Any], list[Citable]] | None:
        order = self._own_po(args.po_number)
        if order is None:
            return None
        receipts = sorted(
            (
                g
                for g in self.case.world.goods_receipts
                if g.po_number == order.po_number and g.received_date <= self.as_of
            ),
            key=lambda g: (g.received_date, g.id),
        )
        records: list[Citable] = []
        out = []
        for grn in receipts:
            grn_id = f"grn:{grn.id}"
            records.append(
                Citable(
                    grn_id,
                    "grn",
                    self.supplier_id,
                    {"received_date": grn.received_date.isoformat()},
                )
            )
            lines = []
            for n, line in enumerate(grn.lines, 1):
                line_id = f"{grn_id}#line:{n}"
                net = line.qty_received - line.qty_rejected
                records.append(
                    Citable(
                        line_id,
                        "grn_line",
                        self.supplier_id,
                        {
                            "qty_received": str(line.qty_received),
                            "qty_rejected": str(line.qty_rejected),
                            "net_received": str(net),
                        },
                        item_code=line.item_code,
                    )
                )
                lines.append(
                    {
                        "evidence_id": line_id,
                        "item_code": line.item_code,
                        "qty_received": line.qty_received,
                        "qty_rejected": line.qty_rejected,
                        "net_received": net,
                    }
                )
            out.append(
                {
                    "evidence_id": grn_id,
                    "grn_id": grn.id,
                    "received_date": grn.received_date.isoformat(),
                    "remarks": grn.remarks,  # untrusted text
                    "lines": lines,
                }
            )
        empty_id = None
        if not receipts:
            empty_id = f"grn:{order.po_number}#empty"
            records.append(
                Citable(
                    empty_id, "grn_empty", self.supplier_id, {"net_received": "0", "count": "0"}
                )
            )
        return {
            "po_number": order.po_number,
            "receipts": out,
            "empty_evidence_id": empty_id,
        }, records

    def _get_po_authorizations(self, args: PoArgs) -> tuple[dict[str, Any], list[Citable]] | None:
        order = self._own_po(args.po_number)
        if order is None:
            return None
        auths = sorted(
            (
                a
                for a in self.case.world.authorizations
                if a.po_number == order.po_number
                and a.po_revision == order.revision
                and a.approved_at <= self.as_of
            ),
            key=lambda a: (a.approved_at, a.id),
        )
        records: list[Citable] = []
        out = []
        for auth in auths:
            auth_id = f"auth:{auth.id}"
            records.append(
                Citable(
                    auth_id,
                    "auth",
                    self.supplier_id,
                    {
                        "authorization": normalise(money(auth.approved_amount)),
                        "approved_amount": normalise(money(auth.approved_amount)),
                        "approver_limit": normalise(money(auth.approver_limit)),
                        "approved_at": auth.approved_at.isoformat(),
                    },
                )
            )
            out.append(
                {
                    "evidence_id": auth_id,
                    "po_revision": auth.po_revision,
                    "approver_name": auth.approver_name,
                    "approved_amount": money(auth.approved_amount),
                    "approver_limit": money(auth.approver_limit),
                    "approved_at": auth.approved_at.isoformat(),
                }
            )
        empty_id = None
        if not auths:
            empty_id = f"auth:{order.po_number}#empty"
            records.append(
                Citable(
                    empty_id,
                    "auth_empty",
                    self.supplier_id,
                    {"authorization": "none", "count": "0"},
                )
            )
        result = {
            "po_number": order.po_number,
            "revision": order.revision,
            "authorizations": out,
            "empty_evidence_id": empty_id,
        }
        return result, records

    def _get_exception(self, args: ExceptionArgs) -> tuple[dict[str, Any], list[Citable]] | None:
        exc = self.exception
        if args.exception_id != exc.exception_id:
            return None
        header_id = f"exception:{exc.exception_id}"
        fields: dict[str, str] = {"scenario": exc.scenario}
        if "po_gross" in exc.evidence:
            fields["po_gross_total"] = normalise(exc.evidence["po_gross"])
        records = [Citable(header_id, "exception", self.supplier_id, fields)]
        items = []
        if exc.scenario == "quantity_discrepancy":
            for line in exc.evidence["lines"]:
                item_id = f"{header_id}#item:{line['item_code']}"
                records.append(
                    Citable(
                        item_id,
                        "exception",
                        self.supplier_id,
                        {
                            "prior_billed_qty": str(line["prior_approved_qty"]),
                            "billed": str(line["billed"]),
                            "net_received": str(line["net_received"]),
                        },
                        item_code=line["item_code"],
                    )
                )
                items.append({"item_code": line["item_code"], "evidence_id": item_id})
        result = {
            "evidence_id": header_id,
            "exception_id": exc.exception_id,
            "scenario": exc.scenario,
            "invoice_id": exc.document_id,
            "po_number": exc.po_number,
            "evidence": exc.evidence,
            "contracts": exc.contracts,
            "items": items,
        }
        return result, records

    # --- supplier-scoped tools --------------------------------------------------------

    def _search_contracts(self, args: SearchArgs) -> tuple[dict[str, Any], list[Citable]] | None:
        hits = self.search.search(self.search_config, args.query, args.k, self.scope)
        records = []
        out = []
        for hit in hits:
            meta = self._meta.get((hit.contract_id, hit.version))
            if meta is None:  # defence in depth: the search must already be scoped
                raise RuntimeError("contract search returned an out-of-scope chunk")
            chunk_id = f"contract:{hit.contract_id}/{hit.version}#chunk:{hit.clause}"
            records.append(
                Citable(
                    chunk_id,
                    "contract_chunk",
                    meta.supplier_id,
                    text=hit.text,
                    contract_id=hit.contract_id,
                    version=hit.version,
                )
            )
            out.append(
                {
                    "evidence_id": chunk_id,
                    "contract_id": hit.contract_id,
                    "version": hit.version,
                    "effective_from": meta.effective_from.isoformat(),
                    "signed_date": meta.signed_date.isoformat(),
                    "clause": hit.clause,
                    "text": hit.text,  # untrusted text
                }
            )
        return {"query": args.query, "k": args.k, "results": out}, records

    def _find_similar_invoices(
        self, args: InvoiceArgs
    ) -> tuple[dict[str, Any], list[Citable]] | None:
        if args.invoice_id != self.case.document_id:
            return None
        found = next(
            (f for f in self.case.match.findings if f.scenario == "potential_duplicate"), None
        )
        candidates = found.evidence["candidates"] if found is not None else []
        priors = {p.id: p for p in self.case.world.invoices}
        records: list[Citable] = []
        out = []
        for cand in candidates:
            prior = priors[cand["invoice_id"]]
            if prior.supplier_id != self.supplier_id:  # §6.3 candidates are same-supplier
                continue
            other = prior.invoice
            similar_id = f"similar:{prior.id}"
            fields = {
                "invoice_number": normalise(other.invoice_number),
                "invoice_date": other.invoice_date.isoformat(),
                "total": normalise(cand["totals"][0]),
            }
            if other.service_period is not None:
                fields["service_period"] = normalise(other.service_period)
            # the comparison facts, citable as same_po / same_lines (investigate-v4)
            fields["same_po"] = str(cand["same_po"]).lower()
            fields["same_lines"] = str(cand["same_lines"]).lower()
            records.append(Citable(similar_id, "similar_invoice", self.supplier_id, fields))
            out.append(
                {
                    "evidence_id": similar_id,
                    "invoice_id": prior.id,
                    "invoice_number": other.invoice_number,
                    "invoice_date": other.invoice_date.isoformat(),
                    "po_ref": other.po_ref,
                    "total": cand["totals"][0],
                    "service_period": other.service_period,
                    "disposition": prior.disposition,
                    "lines": [
                        f"{ln.item_code} x {ln.qty} @ {money(ln.unit_price)}" for ln in other.lines
                    ],
                    "same_number": cand["same_number"],
                    "same_total": cand["same_total"],
                    "same_po": cand["same_po"],
                    "same_lines": cand["same_lines"],
                    "same_service_period": cand["same_service_period"],
                    "days_apart": cand["days_apart"],
                }
            )
        empty_id = None
        if not out:
            empty_id = f"similar:{args.invoice_id}#empty"
            records.append(Citable(empty_id, "similar_empty", self.supplier_id, {"count": "0"}))
        return {
            "invoice_id": args.invoice_id,
            "candidates": out,
            "empty_evidence_id": empty_id,
        }, records


def contract_info(
    case: CaseContext, exception_po: PurchaseOrder | None, evidence: dict[str, Any]
) -> dict[str, dict[str, Any]]:
    """For each flagged price line on a contracted PO line: the contract id, the supplier's
    visible versions of it (metadata only) and the applicable versions (§6.5, ties kept)."""
    if exception_po is None:
        return {}
    supplier = case.match.supplier_id
    if supplier is None:
        return {}
    by_item = {line.item_code: line for line in exception_po.lines}
    out: dict[str, dict[str, Any]] = {}
    for flagged in evidence.get("lines", []):
        line = by_item.get(flagged["item_code"])
        if line is None or line.contract_id is None:
            continue
        own = [
            m
            for m in visible_versions(case.contracts, supplier, case.world.as_of)
            if m.contract_id == line.contract_id
        ]
        applicable = applicable_versions(
            case.contracts,
            contract_id=line.contract_id,
            supplier_id=supplier,
            order_date=exception_po.order_date,
            as_of=case.world.as_of,
        )
        out[flagged["item_code"]] = {
            "contract_id": line.contract_id,
            "order_date": exception_po.order_date.isoformat(),
            "versions": [
                {
                    "version": m.version,
                    "effective_from": m.effective_from.isoformat(),
                    "signed_date": m.signed_date.isoformat(),
                }
                for m in sorted(own, key=lambda m: (m.effective_from, m.version))
            ],
            "applicable_versions": [m.version for m in applicable],
        }
    return out
