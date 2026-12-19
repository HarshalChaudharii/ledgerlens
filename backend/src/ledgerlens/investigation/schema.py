"""The recommendation schema (PRODUCT-SPEC §7) and the record of one investigation.

A model's output is **untrusted**: it is parsed into ``Proposal`` (strict, closed label set) and
kept verbatim as the raw proposal before any validation or override. The final label is decided
by deterministic code from it (validator, budgets, the §6.4 override).
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ledgerlens.matching.match import Scenario
from ledgerlens.synthetic.scenarios import Label

LABELS: tuple[Label, ...] = (
    "approve",
    "hold_for_credit_note",
    "hold_pending_receipt",
    "reject_duplicate",
    "escalate_missing_authorization",
    "request_po_amendment",
    "abstain",
)
AbstainReason = Literal["conflicting_evidence", "missing_evidence", "other"]
Cause = Literal["model", "validator", "budget", "schema", "provider"]
Confidence = Literal["low", "medium", "high"]
ClaimField = Literal[
    "invoice_unit_price",
    "po_unit_price",
    "contract_unit_price",
    "po_order_date",
    "invoice_qty",
    "prior_billed_qty",
    "po_qty",
    "net_received",
    "qty_rejected",
    "invoice_number",
    "total",
    "service_period",
    "po_gross_total",
    "authorization",
    "same_po",  # investigate-v4: from a find_similar_invoices comparison record
    "same_lines",
]
CLAIM_FIELDS: tuple[str, ...] = ClaimField.__args__  # type: ignore[attr-defined]
# The fields each prompt's output schema offers: investigate-v3.1 requests stay byte-identical.
CLAIM_FIELDS_V3: tuple[str, ...] = CLAIM_FIELDS[:-2]
TEXT_MAX = 2000
MAX_CLAIMS = 40


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Claim(_Strict):
    field: ClaimField
    item_code: str | None = Field(default=None, max_length=64)
    value: str = Field(max_length=200)
    evidence_id: str = Field(max_length=200)


class Proposal(_Strict):
    exception_id: str = Field(max_length=100)
    label: Label
    rationale: str = Field(max_length=TEXT_MAX)
    claims: tuple[Claim, ...] = Field(max_length=MAX_CLAIMS)
    confidence: Confidence
    abstained: bool
    abstain_reason: AbstainReason | None = None

    @model_validator(mode="after")
    def _abstain_consistent(self) -> "Proposal":
        if self.abstained != (self.label == "abstain"):
            raise ValueError("abstained must be true exactly when the label is abstain")
        if self.abstained != (self.abstain_reason is not None):
            raise ValueError("an abstain_reason is required exactly when abstaining")
        return self


def proposal_json_schema(claim_fields: tuple[str, ...] = CLAIM_FIELDS_V3) -> dict[str, Any]:
    """A strict JSON schema for providers (every key required; optional ones nullable)."""
    claim = {
        "type": "object",
        "additionalProperties": False,
        "required": ["field", "item_code", "value", "evidence_id"],
        "properties": {
            "field": {"type": "string", "enum": list(claim_fields)},
            "item_code": {"type": ["string", "null"], "maxLength": 64},
            "value": {"type": "string", "maxLength": 200},
            "evidence_id": {"type": "string", "maxLength": 200},
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": [
            "exception_id",
            "label",
            "rationale",
            "claims",
            "confidence",
            "abstained",
            "abstain_reason",
        ],
        "properties": {
            "exception_id": {"type": "string", "maxLength": 100},
            "label": {"type": "string", "enum": list(LABELS)},
            "rationale": {"type": "string", "maxLength": TEXT_MAX},
            "claims": {"type": "array", "items": claim, "maxItems": MAX_CLAIMS},
            "confidence": {"type": "string", "enum": ["low", "medium", "high"]},
            "abstained": {"type": "boolean"},
            "abstain_reason": {
                "type": ["string", "null"],
                "enum": ["conflicting_evidence", "missing_evidence", "other", None],
            },
        },
    }


@dataclass(frozen=True)
class ExceptionCase:
    """One runtime exception to investigate: what the deterministic core computed."""

    exception_id: str
    scenario: Scenario
    document_id: str
    supplier_id: str
    po_number: str | None
    evidence: dict[str, Any]  # the M3 finding evidence (JSON-safe)
    # price exceptions on contracted lines: item -> contract id and the applicable versions
    contracts: dict[str, dict[str, Any]] = field(default_factory=dict)


@dataclass
class TraceEntry:
    step: int
    actor: Literal["workflow", "model"]
    tool: str
    arguments: dict[str, Any]
    status: Literal["ok", "out_of_scope", "invalid_arguments", "unknown_tool"]
    evidence_ids: list[str]
    elapsed_s: float = 0.0


@dataclass
class Recommendation:
    exception_id: str
    scenario: Scenario
    config: str
    final_label: Label | None  # None only when superseded
    raw_output: str | None = None  # the model's last final output, verbatim
    raw_proposal: dict[str, Any] | None = None  # parsed, before validation and override
    raw_label: Label | None = None
    abstained: bool = False
    cause: Cause | None = None
    abstain_reason: AbstainReason | None = None
    validator_failures: list[str] = field(default_factory=list)
    claim_checks: list[dict[str, Any]] = field(default_factory=list)
    override: bool = False  # §6.4: the final label was forced
    superseded: bool = False  # §6.2: closed because the duplicate was rejected
    impact: dict[str, str] | None = None  # deterministic Decimal amounts, as strings
    # Diagnostic only, never used for the final label: the decision tables re-applied to the
    # evidence this investigation's tools returned, compared with the raw (model) label.
    rule_check: dict[str, Any] | None = None
    # abstentions: does the raw proposal cite the conflict or the gap? (validator-v2)
    abstain_support: dict[str, Any] | None = None
    impact_suppressed: str | None = None  # a credit note without an actual overbill
    validator_version: str = ""
    trace: list[TraceEntry] = field(default_factory=list)
    request_hashes: list[str] = field(default_factory=list)
    # one entry per model call: request hash and bytes, reported usage (for per-request cost)
    requests: list[dict[str, Any]] = field(default_factory=list)
    input_tokens: int = 0
    output_tokens: int = 0
    reserved_input_tokens: int = 0
    reserved_output_tokens: int = 0
    model_calls: int = 0
    schema_failures: int = 0
    disclosures: int = 0  # out-of-scope records that reached the model (must be 0)
    latency_s: float = 0.0
