"""Configurations A, B and C, their limits, and the per-invoice order (EVALUATION §7).

- **A** (deterministic): the prescribed tool calls, one templated **BM25 top-1** search for a
  contracted price line, then ``decision.decide``. No model.
- **B** (fixed RAG workflow): the same prescribed calls, one templated **hybrid** search at depth
  ``MAX_K``, then **one** model call (plus at most one schema retry) with every result in it.
- **C** (agent): the model chooses each next tool, within the limits.

B and C share the model, prompt, schema, validator, tools, retrieval depth and token budget.

Limits (PRODUCT-SPEC §8): at most 12 tool calls, a token budget (reserved before each call and
checked after it), a wall-clock limit, one schema retry. Exceeding one gives ``abstain``
(cause ``budget``); a second schema failure gives ``abstain`` (cause ``schema``); a provider
error gives ``abstain`` (cause ``provider``).

Order of one invoice (§6.2): the duplicate is investigated first; a final ``reject_duplicate``
closes the quantity exception as superseded. A missing authorization is always finally
``escalate_missing_authorization`` (§6.4), whatever the model said; the raw output is kept.

The raw output, raw proposal and trace go to ``journal`` **before** validation.
"""

import json
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any, Literal

from pydantic import ValidationError

from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.investigation.decision import Observations, decide, price_impact
from ledgerlens.investigation.prompts import (
    PROMPTS,
    RETRY_PROMPT,
    AgentRequest,
    task_block,
)
from ledgerlens.investigation.protocol import HISTORICAL, Protocol
from ledgerlens.investigation.providers import AgentProvider
from ledgerlens.investigation.schema import Cause, ExceptionCase, Proposal, Recommendation
from ledgerlens.investigation.search import ContractSearch
from ledgerlens.investigation.tools import (
    MAX_K,
    CaseContext,
    Toolbox,
    contract_info,
    render_result,
    tool_specs,
)
from ledgerlens.investigation.validator import validate
from ledgerlens.matching.match import route

ConfigName = Literal["A", "B", "C"]
CONFIG_NAMES: tuple[ConfigName, ...] = ("A", "B", "C")
ORDER = (
    "potential_duplicate",
    "quantity_discrepancy",
    "price_discrepancy",
    "missing_authorization",
)
SHORT = {
    "potential_duplicate": "duplicate",
    "quantity_discrepancy": "quantity",
    "price_discrepancy": "price",
    "missing_authorization": "authorization",
}
Journal = Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class Limits:
    max_tool_calls: int = 12
    token_budget: int = 60_000
    wall_clock_s: float = 120.0
    max_output_tokens: int = 2_000
    schema_retries: int = 1


class _Stop(Exception):
    def __init__(self, cause: Cause) -> None:
        super().__init__(cause)
        self.cause: Cause = cause


def exceptions_for(case: CaseContext) -> list[ExceptionCase]:
    """The runtime exceptions of an invoice routed to ``exceptions``, in investigation order.
    Manual-review and clear invoices are never investigated."""
    match = case.match
    if route(match).route != "exceptions" or match.supplier_id is None:
        return []
    order = next(
        (po for po in case.world.purchase_orders if po.id == match.purchase_order_id), None
    )
    out = []
    for finding in sorted(match.findings, key=lambda f: ORDER.index(f.scenario)):
        evidence = json.loads(json.dumps(finding.evidence))
        out.append(
            ExceptionCase(
                exception_id=f"EX-{case.document_id}-{SHORT[finding.scenario]}",
                scenario=finding.scenario,
                document_id=case.document_id,
                supplier_id=match.supplier_id,
                po_number=order.po_number if order is not None else None,
                evidence=evidence,
                contracts=contract_info(case, order, evidence)
                if finding.scenario == "price_discrepancy"
                else {},
            )
        )
    return out


def _prescribed(
    toolbox: Toolbox, exc: ExceptionCase, search_k: int
) -> list[tuple[str, dict[str, Any]]]:
    """A and B: the records prescribed for the exception type, plus one templated search."""
    results: list[tuple[str, dict[str, Any]]] = []

    def call(name: str, args: dict[str, Any]) -> dict[str, Any]:
        result = toolbox.call(name, args, actor="workflow")
        results.append((name, result))
        return result

    call("get_exception", {"exception_id": exc.exception_id})
    call("get_invoice", {"invoice_id": exc.document_id})
    po_number = exc.po_number or ""
    if exc.scenario in ("price_discrepancy", "quantity_discrepancy", "missing_authorization"):
        po = call("get_purchase_order", {"po_number": po_number})
    if exc.scenario == "quantity_discrepancy":
        call("get_goods_receipts", {"po_number": po_number})
        for line in exc.evidence["lines"]:
            for prior in line["prior_approved_invoices"]:
                call("get_invoice", {"invoice_id": prior})
    elif exc.scenario == "potential_duplicate":
        call("find_similar_invoices", {"invoice_id": exc.document_id})
    elif exc.scenario == "missing_authorization":
        call("get_po_authorizations", {"po_number": po_number})
    elif exc.contracts and "error" not in po:
        item, info = sorted(exc.contracts.items())[0]
        line = next(ln for ln in po["lines"] if ln["item_code"] == item)
        query = (
            f"{item} {line['description']} unit price, supply agreement {info['contract_id']}, "
            f"for a purchase order dated {info['order_date']}"
        )
        call("search_contracts", {"query": query, "k": search_k})
    return results


class Investigation:
    """One exception under one configuration."""

    def __init__(
        self,
        config: ConfigName,
        case: CaseContext,
        exception: ExceptionCase,
        *,
        search: ContractSearch,
        provider: AgentProvider | None,
        limits: Limits,
        clock: Callable[[], float] = time.monotonic,
        journal: Journal | None = None,
        protocol: Protocol = HISTORICAL,
    ) -> None:
        if config != "A" and provider is None:
            raise ValueError(f"configuration {config} needs a provider")
        self.config = config
        self.case = case
        self.exception = exception
        self.provider = provider
        self.limits = limits
        self.clock = clock
        self.journal = journal
        self.protocol = protocol
        self.system_prompt = PROMPTS[protocol.prompt]
        self.toolbox = Toolbox(
            case, exception, search, "bm25" if config == "A" else "hybrid", clock
        )
        self.rec = Recommendation(exception.exception_id, exception.scenario, config, None)
        self.started = clock()

    # --- limits ------------------------------------------------------------------------

    def _check_clock(self) -> None:
        if self.clock() - self.started > self.limits.wall_clock_s:
            raise _Stop("budget")

    def _ask(self, request: AgentRequest) -> Any:
        if self.provider is None:
            raise ValueError("no provider")
        self._check_clock()
        reserved = self.provider.reserve(request)  # an upper bound, enforced before sending
        used = self.rec.input_tokens + self.rec.output_tokens
        if used + reserved.input_tokens + reserved.output_tokens > self.limits.token_budget:
            raise _Stop("budget")
        self.rec.request_hashes.append(request.sha256)
        self.rec.reserved_input_tokens += reserved.input_tokens
        self.rec.reserved_output_tokens += reserved.output_tokens
        self.rec.model_calls += 1
        try:
            turn = self.provider.respond(request)
        except ProviderError as error:
            if error.usage is not None:
                charged, basis = error.usage, "billed"
            elif error.billing == "unknown":  # an uncertain failure is charged its reservation
                charged, basis = reserved, "reserved_upper_bound"
            else:
                charged, basis = Usage(), "not_billed"
            self.rec.input_tokens += charged.input_tokens
            self.rec.output_tokens += charged.output_tokens
            self.rec.requests.append(self._request_entry(request, charged, reserved, basis))
            raise _Stop("provider") from None
        self.rec.input_tokens += turn.usage.input_tokens
        self.rec.output_tokens += turn.usage.output_tokens
        self.rec.requests.append(self._request_entry(request, turn.usage, reserved, "reported"))
        if self.rec.input_tokens + self.rec.output_tokens > self.limits.token_budget:
            raise _Stop("budget")
        self._check_clock()
        return turn

    @staticmethod
    def _request_entry(
        request: AgentRequest, charged: Usage, reserved: Usage, basis: str
    ) -> dict[str, Any]:
        return {
            "sha256": request.sha256,
            "bytes": len(request.canonical()),
            "input_tokens": charged.input_tokens,
            "output_tokens": charged.output_tokens,
            "reserved_input_tokens": reserved.input_tokens,
            "reserved_output_tokens": reserved.output_tokens,
            "basis": basis,
        }

    # --- configurations ------------------------------------------------------------------

    def run(self) -> Recommendation:
        try:
            if self.config == "A":
                results = _prescribed(self.toolbox, self.exception, 1)
                proposal = decide(
                    self.exception.exception_id,
                    Observations.from_results(results),
                    self.protocol.rules,
                )
                self._finish(proposal.model_dump_json(), proposal)
            elif self.config == "B":
                self._run_fixed()
            else:
                self._run_agent()
        except _Stop as stop:
            self._finish(self.rec.raw_output, None, stop.cause)
        return self.rec

    def _parse(
        self, text: str | None, messages: list[dict[str, Any]], retries: list[int]
    ) -> Proposal | None:
        """The proposal, or None after a schema failure that may be retried."""
        self.rec.raw_output = text
        try:
            return Proposal.model_validate_json(text or "")
        except ValidationError as error:
            self.rec.schema_failures += 1
            if retries[0] >= self.limits.schema_retries:
                raise _Stop("schema") from None
            retries[0] += 1
            first = error.errors()[0]
            where = ".".join(str(part) for part in first["loc"]) or "output"
            messages.append({"role": "assistant", "content": text or ""})
            messages.append(
                {"role": "user", "content": RETRY_PROMPT.format(error=f"{where}: {first['type']}")}
            )
            return None

    def _run_fixed(self) -> None:
        results = _prescribed(self.toolbox, self.exception, MAX_K)
        blocks = [render_result(name, f"w{n}", r) for n, (name, r) in enumerate(results, 1)]
        task = task_block(self.exception, self.case.world.as_of.isoformat(), "fixed")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": "\n\n".join([task, *blocks])},
        ]
        retries = [0]
        while True:
            turn = self._ask(
                AgentRequest(
                    tuple(messages), (), self.limits.max_output_tokens, self.protocol.prompt
                )
            )
            text = turn.text if turn.kind == "final" else json.dumps({"tool_call": turn.tool})
            proposal = self._parse(text, messages, retries)
            if proposal is not None:
                self._finish(text, proposal)
                return

    def _run_agent(self) -> None:
        task = task_block(self.exception, self.case.world.as_of.isoformat(), "agent")
        messages: list[dict[str, Any]] = [
            {"role": "system", "content": self.system_prompt},
            {"role": "user", "content": task},
        ]
        tools = tuple(tool_specs())
        retries = [0]
        calls = 0
        while True:
            turn = self._ask(
                AgentRequest(
                    tuple(messages), tools, self.limits.max_output_tokens, self.protocol.prompt
                )
            )
            if turn.kind == "tool_call":
                if calls >= self.limits.max_tool_calls:
                    raise _Stop("budget")
                calls += 1
                call_id = turn.call_id or f"call-{calls}"
                result = self.toolbox.call(turn.tool or "", turn.arguments, actor="model")
                messages.append(
                    {
                        "role": "assistant",
                        "tool_call": {
                            "id": call_id,
                            "name": turn.tool,
                            "arguments": turn.arguments,
                        },
                    }
                )
                messages.append(
                    {
                        "role": "tool",
                        "call_id": call_id,
                        "name": turn.tool,
                        "content": render_result(turn.tool or "", call_id, result),
                    }
                )
                continue
            proposal = self._parse(turn.text, messages, retries)
            if proposal is not None:
                self._finish(turn.text, proposal)
                return

    # --- the deterministic end of every investigation --------------------------------

    def _finish(
        self, raw_output: str | None, proposal: Proposal | None, cause: Cause | None = None
    ) -> None:
        rec = self.rec
        rec.raw_output = raw_output
        rec.trace = self.toolbox.trace
        rec.disclosures = self.toolbox.disclosures
        if proposal is not None:
            rec.raw_proposal = json.loads(proposal.model_dump_json())
            rec.raw_label = proposal.label
        if self.journal is not None:  # stored before any check
            self.journal(
                {
                    "exception_id": rec.exception_id,
                    "config": rec.config,
                    "raw_output": rec.raw_output,
                    "raw_proposal": rec.raw_proposal,
                    "trace": [asdict(t) for t in rec.trace],
                    "request_hashes": list(rec.request_hashes),
                }
            )
        if proposal is None:
            rec.final_label, rec.abstained, rec.cause = "abstain", True, cause
        else:
            check = validate(proposal, self.exception, self.toolbox.ledger, self.protocol.validator)
            rec.validator_failures, rec.claim_checks = check.failures, check.claim_checks
            rec.abstain_support = check.abstain_support
            if check.passed:
                rec.final_label = proposal.label
                rec.abstained = proposal.abstained
                rec.cause = "model" if proposal.abstained else None
                rec.abstain_reason = proposal.abstain_reason
            else:
                rec.final_label, rec.abstained, rec.cause = "abstain", True, "validator"
        if self.exception.scenario == "missing_authorization":  # §6.4, enforced here
            rec.override = rec.final_label != "escalate_missing_authorization"
            rec.final_label, rec.abstained = "escalate_missing_authorization", False
        rec.validator_version = self.protocol.validator
        rec.impact = self._impact() if rec.final_label == "hold_for_credit_note" else None
        rec.rule_check = self._rule_check(proposal)
        rec.latency_s = self.clock() - self.started

    def _rule_check(self, proposal: Proposal | None) -> dict[str, Any] | None:
        """Does the raw label contradict the decision tables applied to the same evidence?

        Reported beside validation and never applied: it separates reasoning errors (the
        evidence supported another label) from evidence gaps (the rules would also abstain).
        """
        if proposal is None:
            return None
        rule = decide(
            self.exception.exception_id,
            Observations.from_results(self.toolbox.results),
            self.protocol.rules,
        )
        agrees = proposal.label == rule.label and (
            rule.label != "abstain" or proposal.abstain_reason == rule.abstain_reason
        )
        return {
            "rule_label": rule.label,
            "rule_abstain_reason": rule.abstain_reason,
            "agrees": agrees,
        }

    def _impact(self) -> dict[str, str] | None:
        """§6.1 credit note: the overbilled amount against the PO price, which equals the
        contract price on every credit-note row. Decimal, from the records only."""
        if self.exception.scenario != "price_discrepancy":
            return None
        lines = [self.case.invoice.lines[f["line_index"]] for f in self.exception.evidence["lines"]]
        order = next(
            po
            for po in self.case.world.purchase_orders
            if po.id == self.case.match.purchase_order_id
        )
        po_lines = {ln.item_code: ln for ln in order.lines}
        total = {
            "net_difference": Decimal("0"),
            "tax_difference": Decimal("0"),
            "gross_difference": Decimal("0"),
        }
        if any(line.unit_price <= po_lines[line.item_code].unit_price for line in lines):
            # the records show no overbill: a credit amount would be zero or negative
            self.rec.impact_suppressed = "no_overbill"
            return None
        for line in lines:
            amounts = price_impact(
                line.qty, line.unit_price, po_lines[line.item_code].unit_price, line.tax_rate
            )
            for key, value in amounts.items():
                total[key] += Decimal(value)
        return {key: f"{value:.2f}" for key, value in total.items()}


def investigate_case(
    config: ConfigName,
    case: CaseContext,
    *,
    search: ContractSearch,
    provider: AgentProvider | None,
    limits: Limits,
    clock: Callable[[], float] = time.monotonic,
    journal: Journal | None = None,
    protocol: Protocol = HISTORICAL,
    observe: Callable[[Investigation], None] | None = None,
) -> list[Recommendation]:
    """Every exception of one invoice, in order: a rejected duplicate supersedes quantity.
    ``observe`` sees each finished ``Investigation`` (its toolbox: the evidence ledger and the
    tool results), for a caller that keeps more than the recommendations (the demo, M7.3)."""
    out: list[Recommendation] = []
    rejected = False
    for exception in exceptions_for(case):
        if exception.scenario == "quantity_discrepancy" and rejected:
            out.append(
                Recommendation(
                    exception.exception_id, exception.scenario, config, None, superseded=True
                )
            )
            continue
        investigation = Investigation(
            config,
            case,
            exception,
            search=search,
            provider=provider,
            limits=limits,
            clock=clock,
            journal=journal,
            protocol=protocol,
        )
        rec = investigation.run()
        if observe is not None:
            observe(investigation)
        if exception.scenario == "potential_duplicate" and rec.final_label == "reject_duplicate":
            rejected = True
        out.append(rec)
    return out
