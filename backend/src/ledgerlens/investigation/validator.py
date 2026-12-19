"""The deterministic evidence validator (PRODUCT-SPEC §7, checks 1-4).

It is a **structural** check: it proves that every claim cites something this investigation was
shown, that the cited record holds the claimed value (and item), that contract prices come from
the applicable version(s), and that the label has its required claims. It cannot prove a claim
is the *right* one (a chunk saying "previously 315, now 298" passes for 315): evaluation scores
correctness separately against independent expected values (EVALUATION §5).

Any failure downgrades the proposal to ``abstain`` (cause ``validator``). Per-claim results are
returned too, so the citation levels can be scored on the raw proposal.

validator-v3: duplicate citations identify the subject and a distinct M3 candidate. Either
a returned candidate invoice or its comparison record can establish the prior identity.

validator-v2 (GPT review of d22df32):
- a contract price must be stated within the claimed item's own entry (``item_prices``), not
  merely somewhere in a chunk that mentions the item;
- every abstention gets an ``abstain_support`` verdict from the passing claims and the ledger.
  A conflict abstention must cite the conflict (PRODUCT-SPEC §7: citations required): if not,
  it fails validation. A missing-evidence abstention may stay uncited (§7: optional), but then
  it is recorded as unsupported and earns no investigation credit (EVALUATION §5).
"""

from dataclasses import dataclass, field
from typing import Any

from ledgerlens.investigation.evidence import (
    ITEM_CODE,
    Citable,
    EvidenceLedger,
    amounts_in,
    item_prices,
    normalise,
)
from ledgerlens.investigation.schema import Claim, ExceptionCase, Proposal
from ledgerlens.synthetic.scenarios import Label

VALIDATOR_VERSION = "validator-v3"

# claim field -> {record kind: record field holding the value}; None: a number in the text
FIELD_SOURCES: dict[str, dict[str, str | None]] = {
    "invoice_unit_price": {"invoice_line": "unit_price"},
    "po_unit_price": {"po_line": "unit_price"},
    "po_order_date": {"po": "order_date"},
    "contract_unit_price": {"contract_chunk": None},
    "invoice_qty": {"invoice_line": "qty"},
    "prior_billed_qty": {"invoice_line": "qty", "exception": "prior_billed_qty"},
    "po_qty": {"po_line": "qty"},
    "net_received": {"grn_line": "net_received", "grn_empty": "net_received"},
    "qty_rejected": {"grn_line": "qty_rejected"},
    "invoice_number": {"invoice": "invoice_number", "similar_invoice": "invoice_number"},
    "total": {"invoice": "total", "similar_invoice": "total"},
    "service_period": {"invoice": "service_period", "similar_invoice": "service_period"},
    "po_gross_total": {"po": "gross_total", "exception": "po_gross_total"},
    "authorization": {"auth": "authorization", "auth_empty": "authorization"},
}
ITEM_BOUND = frozenset(
    {
        "invoice_unit_price",
        "po_unit_price",
        "contract_unit_price",
        "invoice_qty",
        "prior_billed_qty",
        "po_qty",
        "net_received",
        "qty_rejected",
    }
)
SUBJECT_ONLY = frozenset({"invoice_unit_price", "invoice_qty"})  # the subject invoice's lines
ALLOWED_LABELS: dict[str, frozenset[Label]] = {
    "price_discrepancy": frozenset(
        {"approve", "hold_for_credit_note", "request_po_amendment", "abstain"}
    ),
    "quantity_discrepancy": frozenset({"hold_for_credit_note", "hold_pending_receipt", "abstain"}),
    "potential_duplicate": frozenset({"reject_duplicate", "approve", "abstain"}),
    "missing_authorization": frozenset({"escalate_missing_authorization", "abstain"}),
}


@dataclass
class Validation:
    passed: bool
    failures: list[str] = field(default_factory=list)
    claim_checks: list[dict[str, Any]] = field(default_factory=list)
    abstain_support: dict[str, Any] | None = None  # abstentions only


def _claim_failures(
    claim: Claim, record: Citable | None, exception: ExceptionCase
) -> tuple[bool, list[str]]:
    """(exists, structural failures) for one claim: checks 1-3."""
    ref = f"{claim.field}@{claim.evidence_id}"
    if record is None:
        return False, [f"unknown_evidence:{ref}"]  # check 1: invented, stale or foreign
    sources = FIELD_SOURCES[claim.field]
    if record.kind not in sources:
        return True, [f"wrong_record:{ref}"]
    failures = []
    if claim.field in SUBJECT_ONLY and not claim.evidence_id.startswith(
        f"invoice:{exception.document_id}#line:"
    ):
        failures.append(f"wrong_record:{ref}")
    # check 2: the cited record holds the value, and (item-bound) the same line mentions the item
    source_field = sources[record.kind]
    value = normalise(claim.value)
    if source_field is None:
        stated = (
            item_prices(record.text or "", claim.item_code)
            if claim.item_code is not None
            else amounts_in(record.text or "")
        )
        if value not in stated:
            failures.append(f"value_not_found:{ref}")
    elif record.fields.get(source_field) != value:
        failures.append(f"value_not_found:{ref}")
    if claim.field in ITEM_BOUND:
        if claim.item_code is None:
            failures.append(f"item_missing:{ref}")
        elif record.kind == "contract_chunk":
            if claim.item_code not in (record.text or ""):
                failures.append(f"item_not_found:{ref}")
        elif record.kind not in ("grn_empty",) and record.item_code != claim.item_code:
            failures.append(f"item_not_found:{ref}")
    # check 3: contract claims cite the line's contract, in an applicable version
    if claim.field == "contract_unit_price":
        info = exception.contracts.get(claim.item_code or "")
        if info is None or record.contract_id != info["contract_id"]:
            failures.append(f"wrong_contract:{ref}")
        elif record.version not in info["applicable_versions"]:
            failures.append(f"not_applicable_version:{ref}")
    return True, failures


def _duplicate_requirements(exception: ExceptionCase, passing: list[Claim]) -> list[str]:
    """§7 requires evidence for both invoices. Two views of one prior are still one ID."""
    subject = exception.document_id
    candidates = {c["invoice_id"] for c in exception.evidence["candidates"]} - {subject}
    # Only claims already checked against records returned to this investigation reach here.
    # A similar:<id> and an invoice:<id> refer to the same invoice.
    numbered = {c.evidence_id.partition(":")[2] for c in passing if c.field == "invoice_number"}
    cited = candidates & numbered
    missing = []
    if not any(
        c.field == "invoice_number" and c.evidence_id == f"invoice:{subject}" for c in passing
    ):
        missing.append("missing_claim:invoice_number:subject")
    if not cited:
        missing.append("missing_claim:invoice_number:candidate")
    if not any(
        c.field == "total" and c.evidence_id.partition(":")[2] in cited | {subject} for c in passing
    ):
        missing.append("missing_claim:total")
    return missing


def _required(proposal: Proposal, exception: ExceptionCase, passing: list[Claim]) -> list[str]:
    """Check 4 (and the label-level part of check 3): the required claims, among passing ones."""
    label = proposal.label
    have = {(c.field, c.item_code) for c in passing}
    fields = {c.field for c in passing}
    missing: list[str] = []
    scenario = exception.scenario
    if label == "abstain":
        return missing  # abstentions: see abstain_support
    if scenario == "price_discrepancy":
        for line in exception.evidence["lines"]:
            item = line["item_code"]
            needed = ["invoice_unit_price", "po_unit_price"]
            if item in exception.contracts:
                needed.append("contract_unit_price")
            missing += [f"missing_claim:{f}:{item}" for f in needed if (f, item) not in have]
            info = exception.contracts.get(item)
            if info is not None:
                cited = [
                    c for c in passing if c.field == "contract_unit_price" and c.item_code == item
                ]
                versions = {c.evidence_id.split("/", 1)[1].split("#", 1)[0] for c in cited}
                missing += [
                    f"missing_version_citation:{item}:{v}"
                    for v in info["applicable_versions"]
                    if v not in versions
                ]
                if len({normalise(c.value) for c in cited}) > 1:
                    missing.append(f"tie_prices_differ:{item}")
        if (
            label in ("hold_for_credit_note", "request_po_amendment")
            and "po_order_date" not in fields
        ):
            missing.append("missing_claim:po_order_date")
    elif scenario == "quantity_discrepancy":
        for line in exception.evidence["lines"]:
            item = line["item_code"]
            needed = ["invoice_qty", "prior_billed_qty", "po_qty", "net_received"]
            if label == "hold_for_credit_note":
                needed.append("qty_rejected")
            missing += [f"missing_claim:{f}:{item}" for f in needed if (f, item) not in have]
            prior_cited = {
                c.evidence_id.split("#", 1)[0]
                for c in passing
                if c.field == "prior_billed_qty" and c.item_code == item
            }
            missing += [
                f"missing_claim:prior_billed_qty:{item}:{prior}"
                for prior in line["prior_approved_invoices"]
                if f"invoice:{prior}" not in prior_cited
            ]
    elif scenario == "potential_duplicate":
        missing += _duplicate_requirements(exception, passing)
    else:
        missing += [
            f"missing_claim:{f}" for f in ("po_gross_total", "authorization") if f not in fields
        ]
    return missing


def _states_some_price(text: str) -> bool:
    return any(item_prices(text, code) for code in set(ITEM_CODE.findall(text)))


def _applicable_chunks(ledger: EvidenceLedger, contract_id: str, version: str) -> list[Citable]:
    return [
        r
        for r in ledger.records()
        if r.kind == "contract_chunk" and r.contract_id == contract_id and r.version == version
    ]


def abstain_support(
    proposal: Proposal, exception: ExceptionCase, ledger: EvidenceLedger, passing: list[Claim]
) -> dict[str, Any]:
    """Does the abstention cite what it claims? Gold-free: passing claims and the ledger only.

    conflicting_evidence (price), for some flagged item: contract prices from two or more
    applicable versions that differ; or an applicable contract price C with the invoice price I
    and PO price P, C != I and C != P. missing_evidence (price), for every flagged item: the
    invoice and PO prices are cited, and either no version applies, or for each applicable
    version a returned chunk states a price entry for some item but none for this one (the
    schedule was seen and lacks the item). Other scenarios: at least one passing claim.
    """
    reason = proposal.abstain_reason
    if exception.scenario != "price_discrepancy" or reason == "other":
        return {"reason": reason, "supported": bool(passing), "rule": "any_passing_claim"}
    by_item: dict[str, dict[str, list[Claim]]] = {}
    for claim in passing:
        by_item.setdefault(claim.item_code or "", {}).setdefault(claim.field, []).append(claim)
    supported_items = []
    for line in exception.evidence["lines"]:
        item = line["item_code"]
        have = by_item.get(item, {})
        info = exception.contracts.get(item)
        applicable = info["applicable_versions"] if info else []
        prices = {
            c.evidence_id.split("/", 1)[1].split("#", 1)[0]: normalise(c.value)
            for c in have.get("contract_unit_price", [])
        }
        i = {normalise(c.value) for c in have.get("invoice_unit_price", [])}
        p = {normalise(c.value) for c in have.get("po_unit_price", [])}
        if reason == "conflicting_evidence":
            tie_conflict = len(set(prices.values())) > 1
            neither = bool(prices and i and p) and all(
                c not in i and c not in p for c in prices.values()
            )
            supported_items.append(tie_conflict or neither)
        else:  # missing_evidence
            if not (i and p):
                supported_items.append(False)
                continue
            if info is None or not applicable:
                supported_items.append(info is not None)  # uncontracted lines are decidable
                continue
            seen_gap = all(
                any(
                    _states_some_price(r.text or "") and not item_prices(r.text or "", item)
                    for r in _applicable_chunks(ledger, info["contract_id"], version)
                )
                for version in applicable
            )
            supported_items.append(seen_gap)
    if reason == "conflicting_evidence":
        supported = any(supported_items)
    else:
        supported = bool(supported_items) and all(supported_items)
    return {"reason": reason, "supported": supported, "rule": f"price_{reason}"}


def validate(proposal: Proposal, exception: ExceptionCase, ledger: EvidenceLedger) -> Validation:
    failures: list[str] = []
    if proposal.exception_id != exception.exception_id:
        failures.append("wrong_exception_id")
    if proposal.label not in ALLOWED_LABELS[exception.scenario]:
        failures.append(f"label_not_applicable:{proposal.label}")
    checks = []
    passing = []
    for index, claim in enumerate(proposal.claims):
        exists, claim_failures = _claim_failures(claim, ledger.get(claim.evidence_id), exception)
        checks.append(
            {
                "index": index,
                "field": claim.field,
                "item_code": claim.item_code,
                "value": claim.value,
                "evidence_id": claim.evidence_id,
                "exists": exists,
                "structural": exists and not claim_failures,
                "failures": claim_failures,
            }
        )
        failures += claim_failures
        if exists and not claim_failures:
            passing.append(claim)
    failures += _required(proposal, exception, passing)
    support = None
    if proposal.label == "abstain":
        support = abstain_support(proposal, exception, ledger, passing)
        if proposal.abstain_reason == "conflicting_evidence" and not support["supported"]:
            failures.append("missing_claim:conflict_support")  # §7: citations required
    return Validation(not failures, failures, checks, support)
