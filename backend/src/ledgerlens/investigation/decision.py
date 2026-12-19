"""Deterministic decision tables over tool results (PRODUCT-SPEC §6.1-6.4, §6.5).

``decide`` turns what the tools returned to an investigation (``Observations``) into a
``Proposal`` with citations. It is configuration A's reasoning, and the deterministic mock
provider uses it too, so both are judged by the same validator as a live model.

Price (§6.1 with §6.5):
- the applicable versions come from the exception's version metadata (computed from the
  complete metadata by ``versions.applicable_versions``), never from the search ranking;
- C needs an item-specific price clause (``(<CODE>): INR <amount>``) **returned by a search**
  from **every** applicable version; a missing one means ``abstain`` (missing evidence), and
  different prices mean ``abstain`` (conflicting evidence), citing them;
- an uncontracted line follows the no-contract rows.

``price_impact`` computes the money at stake in ``Decimal`` (§5 rounding): a model never does.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from ledgerlens.extraction.validation import round_money
from ledgerlens.investigation.evidence import item_prices
from ledgerlens.investigation.schema import MAX_CLAIMS, TEXT_MAX, AbstainReason, Claim, Proposal
from ledgerlens.synthetic.scenarios import Label


@dataclass
class Observations:
    """The successful tool results of one investigation, by kind."""

    exception: dict[str, Any] | None = None
    invoices: dict[str, dict[str, Any]] = field(default_factory=dict)
    po: dict[str, Any] | None = None
    receipts: dict[str, Any] | None = None
    authorizations: dict[str, Any] | None = None
    similar: dict[str, Any] | None = None
    chunks: dict[str, dict[str, Any]] = field(default_factory=dict)

    @classmethod
    def from_results(cls, results: Iterable[tuple[str, dict[str, Any]]]) -> "Observations":
        obs = cls()
        for tool, result in results:
            if "error" in result:
                continue
            if tool == "get_exception":
                obs.exception = result
            elif tool == "get_invoice":
                obs.invoices[result["invoice_id"]] = result
            elif tool == "get_purchase_order":
                obs.po = result
            elif tool == "get_goods_receipts":
                obs.receipts = result
            elif tool == "get_po_authorizations":
                obs.authorizations = result
            elif tool == "find_similar_invoices":
                obs.similar = result
            elif tool == "search_contracts":
                for chunk in result["results"]:
                    obs.chunks.setdefault(chunk["evidence_id"], chunk)
        return obs


def contract_prices(text: str, item_code: str) -> set[Decimal]:
    """Every price a chunk states within ``item_code``'s own entry (``item_prices``, the same
    binding the validator uses). Two different prices in one chunk are a conflict."""
    return {Decimal(p) for p in item_prices(text, item_code)}


def _abstain(
    exception_id: str, reason: AbstainReason, rationale: str, claims: list[Claim] | None = None
) -> Proposal:
    return Proposal(
        exception_id=exception_id,
        label="abstain",
        rationale=rationale,
        claims=tuple(claims or ()),
        confidence="high",
        abstained=True,
        abstain_reason=reason,
    )


def _propose(exception_id: str, label: Label, rationale: str, claims: list[Claim]) -> Proposal:
    return Proposal(
        exception_id=exception_id,
        label=label,
        rationale=rationale,
        claims=tuple(claims),
        confidence="high",
        abstained=False,
    )


def _line(record: dict[str, Any] | None, item_code: str) -> dict[str, Any] | None:
    if record is None:
        return None
    return next((ln for ln in record["lines"] if ln["item_code"] == item_code), None)


RULES_VERSION = "rules-v1"
RULES_V2 = "rules-v2"  # duplicate decisions state and cite the row that decided them


def decide(exception_id: str, obs: Observations, rules: str = RULES_VERSION) -> Proposal:
    exc = obs.exception
    if exc is None or exc["exception_id"] != exception_id:
        return _abstain(exception_id, "missing_evidence", "The exception record was not returned.")
    scenario = exc["scenario"]
    if scenario == "price_discrepancy":
        return _price(exception_id, exc, obs)
    if scenario == "quantity_discrepancy":
        return _quantity(exception_id, exc, obs)
    if scenario == "potential_duplicate":
        if rules == RULES_V2:
            return _duplicate_v2(exception_id, exc, obs)
        return _duplicate(exception_id, exc, obs)
    return _authorization(exception_id, exc, obs)


def _price(exception_id: str, exc: dict[str, Any], obs: Observations) -> Proposal:
    invoice = obs.invoices.get(exc["invoice_id"])
    po = obs.po
    if invoice is None or po is None:
        return _abstain(exception_id, "missing_evidence", "The invoice or PO was not returned.")
    decisions: list[tuple[Label | None, AbstainReason | None, list[Claim], str]] = []
    for flagged in exc["evidence"]["lines"]:
        decisions.append(_price_line(flagged["item_code"], exc, invoice, po, obs))
    labels = {d[0] for d in decisions}
    claims = [c for d in decisions for c in d[2]]
    rationale = " ".join(d[3] for d in decisions)
    if len(labels) == 1 and None not in labels:
        (label,) = labels
        if label is not None:
            return _propose(exception_id, label, rationale, claims)
    reasons = {d[1] for d in decisions if d[1] is not None}
    reason: AbstainReason = reasons.pop() if len(reasons) == 1 else "other"
    return _abstain(exception_id, reason, rationale, claims)


def _price_line(
    item: str,
    exc: dict[str, Any],
    invoice: dict[str, Any],
    po: dict[str, Any],
    obs: Observations,
) -> tuple[Label | None, AbstainReason | None, list[Claim], str]:
    inv_line = _line(invoice, item)
    po_line = _line(po, item)
    if inv_line is None or po_line is None:
        return None, "missing_evidence", [], f"{item}: the invoice or PO line is missing."
    i, p = Decimal(inv_line["unit_price"]), Decimal(po_line["unit_price"])
    base = [
        Claim(
            field="invoice_unit_price",
            item_code=item,
            value=inv_line["unit_price"],
            evidence_id=inv_line["evidence_id"],
        ),
        Claim(
            field="po_unit_price",
            item_code=item,
            value=po_line["unit_price"],
            evidence_id=po_line["evidence_id"],
        ),
        Claim(field="po_order_date", value=po["order_date"], evidence_id=po["evidence_id"]),
    ]
    info = exc["contracts"].get(item)
    if info is None:  # an uncontracted line: the no-contract rows
        label: Label = "hold_for_credit_note" if i > p else "approve"
        return label, None, base, f"{item}: no contract; invoice {i} vs PO {p}."
    contract_id, applicable = info["contract_id"], info["applicable_versions"]
    if not applicable:
        why = f"{item}: no version of {contract_id} applies on {info['order_date']}."
        return None, "missing_evidence", base, why
    prices: dict[str, tuple[Decimal, str]] = {}
    for evidence_id, chunk in sorted(obs.chunks.items()):
        if chunk["contract_id"] != contract_id or chunk["version"] not in applicable:
            continue
        stated = contract_prices(chunk["text"], item)
        if len(stated) > 1:
            why = f"{item}: {evidence_id} states different prices ({sorted(stated)})."
            return None, "conflicting_evidence", base, why
        if stated and chunk["version"] not in prices:
            prices[chunk["version"]] = (stated.pop(), evidence_id)
    contract_claims = [
        Claim(field="contract_unit_price", item_code=item, value=f"{price:.2f}", evidence_id=eid)
        for _, (price, eid) in sorted(prices.items())
    ]
    missing = [v for v in applicable if v not in prices]
    if missing:
        why = f"{item}: no price clause found for {contract_id} version(s) {', '.join(missing)}."
        return None, "missing_evidence", base + contract_claims, why
    distinct = {price for price, _ in prices.values()}
    if len(distinct) > 1:
        why = f"{item}: applicable versions of {contract_id} state different prices."
        return None, "conflicting_evidence", contract_claims, why
    (c,) = distinct
    claims = base + contract_claims
    versions = "/".join(applicable)
    if p == c and i > c:
        return (
            "hold_for_credit_note",
            None,
            claims,
            f"{item}: invoice {i} above {contract_id}/{versions} price {c}, which the PO matches.",
        )
    if p == c and i < c:
        return "approve", None, claims, f"{item}: invoice {i} below the contract price {c}."
    if i == c and p != c:
        return (
            "request_po_amendment",
            None,
            claims,
            f"{item}: invoice matches the contract price {c}; the PO says {p}.",
        )
    return (
        None,
        "conflicting_evidence",
        claims,
        f"{item}: neither invoice {i} nor PO {p} matches the contract price {c}.",
    )


def _quantity(exception_id: str, exc: dict[str, Any], obs: Observations) -> Proposal:
    invoice = obs.invoices.get(exc["invoice_id"])
    if invoice is None or obs.po is None or obs.receipts is None:
        return _abstain(exception_id, "missing_evidence", "Invoice, PO or receipts not returned.")
    claims: list[Claim] = []
    labels: set[Label] = set()
    items = {i["item_code"]: i["evidence_id"] for i in exc.get("items", [])}
    for flagged in exc["evidence"]["lines"]:
        item = flagged["item_code"]
        inv_line, po_line = _line(invoice, item), _line(obs.po, item)
        if inv_line is None or po_line is None:
            return _abstain(exception_id, "missing_evidence", f"{item}: a line is missing.")
        claims.append(
            Claim(
                field="invoice_qty",
                item_code=item,
                value=str(inv_line["qty"]),
                evidence_id=inv_line["evidence_id"],
            )
        )
        claims.append(
            Claim(
                field="po_qty",
                item_code=item,
                value=str(po_line["qty"]),
                evidence_id=po_line["evidence_id"],
            )
        )
        priors = flagged["prior_approved_invoices"]
        if not priors:
            claims.append(
                Claim(
                    field="prior_billed_qty",
                    item_code=item,
                    value="0",
                    evidence_id=items.get(item, f"exception:{exception_id}"),
                )
            )
        for prior_id in priors:
            prior_line = _line(obs.invoices.get(prior_id), item)
            if prior_line is None:
                return _abstain(
                    exception_id, "missing_evidence", f"Prior invoice {prior_id} not returned."
                )
            claims.append(
                Claim(
                    field="prior_billed_qty",
                    item_code=item,
                    value=str(prior_line["qty"]),
                    evidence_id=prior_line["evidence_id"],
                )
            )
        grn_lines = [
            ln for grn in obs.receipts["receipts"] for ln in grn["lines"] if ln["item_code"] == item
        ]
        if not grn_lines:
            empty = obs.receipts["empty_evidence_id"]
            if empty is None:  # receipts exist, but none for this item
                return _abstain(exception_id, "missing_evidence", f"{item}: no receipt line.")
            claims.append(Claim(field="net_received", item_code=item, value="0", evidence_id=empty))
        for ln in grn_lines:
            claims.append(
                Claim(
                    field="net_received",
                    item_code=item,
                    value=str(ln["net_received"]),
                    evidence_id=ln["evidence_id"],
                )
            )
        rejected = [ln for ln in grn_lines if ln["qty_rejected"] > 0]
        for ln in rejected:
            claims.append(
                Claim(
                    field="qty_rejected",
                    item_code=item,
                    value=str(ln["qty_rejected"]),
                    evidence_id=ln["evidence_id"],
                )
            )
        labels.add("hold_for_credit_note" if rejected else "hold_pending_receipt")
    if len(labels) != 1:
        return _abstain(exception_id, "other", "Lines need different labels.", claims)
    (label,) = labels
    why = (
        "A receipt records rejected goods."
        if label == "hold_for_credit_note"
        else ("No rejection is recorded; the balance has not been received.")
    )
    return _propose(exception_id, label, why, claims)


def _duplicate(exception_id: str, exc: dict[str, Any], obs: Observations) -> Proposal:
    invoice = obs.invoices.get(exc["invoice_id"])
    similar = obs.similar
    if invoice is None or similar is None or not similar["candidates"]:
        return _abstain(exception_id, "missing_evidence", "No duplicate candidate was returned.")
    outcomes: list[tuple[Label, dict[str, Any]]] = []
    for cand in similar["candidates"]:
        if cand["same_number"] and cand["same_total"]:
            outcomes.append(("reject_duplicate", cand))  # row 1
        elif cand["same_number"]:
            outcomes.append(("abstain", cand))  # row 2
        elif (
            cand["same_po"]
            and cand["same_lines"]
            and cand["same_total"]
            and cand["same_service_period"] is True
        ):
            outcomes.append(("reject_duplicate", cand))  # row 3
        elif cand["same_service_period"] is False or not cand["same_lines"] or not cand["same_po"]:
            outcomes.append(("approve", cand))  # row 4
        else:
            outcomes.append(("abstain", cand))  # row 5
    chosen = next((o for o in outcomes if o[0] == "reject_duplicate"), None)
    if chosen is None and all(o[0] == "approve" for o in outcomes):
        chosen = outcomes[0]
    claims = [
        Claim(
            field="invoice_number",
            value=invoice["invoice_number"],
            evidence_id=invoice["evidence_id"],
        ),
        Claim(field="total", value=invoice["total"], evidence_id=invoice["evidence_id"]),
    ]
    if chosen is None:
        for _, cand in outcomes:
            claims.append(
                Claim(
                    field="invoice_number",
                    value=cand["invoice_number"],
                    evidence_id=cand["evidence_id"],
                )
            )
        return _abstain(
            exception_id, "conflicting_evidence", "The candidate cannot be told apart.", claims
        )
    label, cand = chosen
    claims += [
        Claim(
            field="invoice_number", value=cand["invoice_number"], evidence_id=cand["evidence_id"]
        ),
        Claim(field="total", value=cand["total"], evidence_id=cand["evidence_id"]),
    ]
    why = (
        f"Invoice {cand['invoice_number']} has the same number and total."
        if label == "reject_duplicate"
        else f"Invoice {cand['invoice_number']} differs in service period, lines or PO."
    )
    return _propose(exception_id, label, why, claims)


def _duplicate_v2(exception_id: str, exc: dict[str, Any], obs: Observations) -> Proposal:
    """rules-v1's labels, with a rationale and claims for the row that decided each one."""
    proposal = _duplicate(exception_id, exc, obs)
    invoice, similar = obs.invoices.get(exc["invoice_id"]), obs.similar
    if proposal.label not in ("reject_duplicate", "approve") or invoice is None or not similar:
        return proposal
    if proposal.label == "reject_duplicate":
        # One matching candidate suffices. Row 1 already cites both numbers and totals.
        cited = proposal.claims[2].evidence_id
        cand = next(c for c in similar["candidates"] if c["evidence_id"] == cited)
        n = cand["invoice_number"]
        if cand["same_number"]:
            why = f"Invoice {n} has the same number and the same total."
            return _propose(exception_id, proposal.label, why, list(proposal.claims))

        # Row 3 depends on all three comparisons.
        claims = list(proposal.claims)
        for record in (invoice, cand):
            claims.append(
                Claim(
                    field="service_period",
                    value=record["service_period"],
                    evidence_id=record["evidence_id"],
                )
            )
        claims.append(Claim(field="same_po", value="true", evidence_id=cited))
        claims.append(Claim(field="same_lines", value="true", evidence_id=cited))
        why = f"Invoice {n} has another number but the same PO, lines, total and service period."
        return _propose(exception_id, proposal.label, why, claims)

    # Row 4 applies only when every candidate is distinct. Cite one decisive
    # difference per candidate, sharing the subject's details across comparisons.
    claims = list(proposal.claims[:2])
    reasons = []
    subject_period_cited = False
    for cand in similar["candidates"]:
        ref = cand["evidence_id"]
        n = cand["invoice_number"]
        claims.append(Claim(field="invoice_number", value=n, evidence_id=ref))
        claims.append(Claim(field="total", value=cand["total"], evidence_id=ref))
        if not cand["same_po"]:
            difference = "a different PO"
            claims.append(Claim(field="same_po", value="false", evidence_id=ref))
        elif not cand["same_lines"]:
            difference = "different lines"
            claims.append(Claim(field="same_lines", value="false", evidence_id=ref))
        else:
            difference = "a different service period"
            if not subject_period_cited:
                claims.append(
                    Claim(
                        field="service_period",
                        value=invoice["service_period"],
                        evidence_id=invoice["evidence_id"],
                    )
                )
                subject_period_cited = True
            claims.append(
                Claim(field="service_period", value=cand["service_period"], evidence_id=ref)
            )
        reasons.append(f"Invoice {n} has another number and {difference}.")

    why = " ".join(reasons)
    if len(claims) > MAX_CLAIMS or len(why) > TEXT_MAX:
        return _abstain(exception_id, "other", "The comparison exceeds the response limits.")
    return _propose(exception_id, proposal.label, why, claims)


def _authorization(exception_id: str, exc: dict[str, Any], obs: Observations) -> Proposal:
    if obs.po is None or obs.authorizations is None:
        return _abstain(
            exception_id, "missing_evidence", "The PO or authorizations were not returned."
        )
    claims = [
        Claim(
            field="po_gross_total", value=obs.po["gross_total"], evidence_id=obs.po["evidence_id"]
        )
    ]
    auths = obs.authorizations["authorizations"]
    for auth in auths:
        claims.append(
            Claim(
                field="authorization",
                value=auth["approved_amount"],
                evidence_id=auth["evidence_id"],
            )
        )
    if not auths:
        claims.append(
            Claim(
                field="authorization",
                value="none",
                evidence_id=obs.authorizations["empty_evidence_id"],
            )
        )
    why = f"No authorization of revision {obs.po['revision']} covers {obs.po['gross_total']}."
    return _propose(exception_id, "escalate_missing_authorization", why, claims)


def price_impact(
    qty: int, invoice_price: Decimal, reference_price: Decimal, tax_rate: Decimal
) -> dict[str, str]:
    """The overbilled amount by §5 arithmetic: net = round(qty x (I - ref)), tax rounded half
    up. 200 x (315.00 - 298.00) = 3400.00 net, 4012.00 with 18% tax."""
    net = round_money(qty * (invoice_price - reference_price))
    tax = round_money(net * tax_rate)
    return {
        "net_difference": f"{net:.2f}",
        "tax_difference": f"{tax:.2f}",
        "gross_difference": f"{net + tax:.2f}",
    }
