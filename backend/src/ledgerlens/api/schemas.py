"""Request and response models of the demo API (M7.1, ADR-0012): the OpenAPI contract.

- **Money, rates and costs are decimal strings** (``"315.00"``, ``"0.18"``, ``"0.0002"``) with a
  pattern, never JSON numbers, so a client can neither send nor receive a float amount. Only
  geometry (PDF boxes, page sizes) uses numbers. A printed amount (``MoneyText``) has the
  extraction schema's limits; a recomputed one (``AmountText``) can be larger (quantity x price
  over many lines), so it has no digit limit.
- Paid-run confirmations are strict booleans: only JSON ``true`` confirms.
- Request models forbid unknown fields. ``InvoiceData`` mirrors the extraction schema
  (``ledgerlens.extraction.schema.Invoice``), which validates it again before anything is stored.
- Extractor output and invoice text are untrusted data: clients display them escaped and never
  interpret them.
"""

from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    JsonValue,
    StrictBool,
    StringConstraints,
    model_validator,
)

from ledgerlens.extraction.schema import (
    MAX_LINES,
    MAX_QTY,
    MONEY_PATTERN,
    NOTES_MAX_LENGTH,
    RATE_PATTERN,
    TEXT_MAX_LENGTH,
)
from ledgerlens.synthetic.scenarios import Label as Label  # the one closed set (PRODUCT-SPEC §7)

MoneyText = Annotated[
    str, Field(pattern=f"^(?:{MONEY_PATTERN})$", examples=["315.00"], description="INR, decimal")
]
AmountText = Annotated[
    str,
    Field(pattern=r"^-?\d+(\.\d+)?$", examples=["19999999999999.98"], description="INR, decimal"),
]
RateText = Annotated[str, Field(pattern=f"^(?:{RATE_PATTERN})$", examples=["0.18"])]
UsdText = Annotated[
    str, Field(pattern=r"^\d+(\.\d+)?$", examples=["0.0002"], description="USD, decimal")
]
DateText = Annotated[str, Field(pattern=r"^\d{4}-\d{2}-\d{2}$", examples=["2026-03-14"])]
Text = Annotated[str, Field(min_length=1, max_length=TEXT_MAX_LENGTH)]
Sha256 = Annotated[str, Field(pattern="^[0-9a-f]{64}$")]

ExtractionMode = Literal["rules", "recorded", "live"]
JobStatus = Literal["queued", "running", "succeeded", "failed", "interrupted"]
ValidationStatus = Literal["valid", "rounding_warning", "invalid"]


class _Request(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- invoices and validation ---------------------------------------------------------------


class InvoiceLineData(_Request):
    item_code: Text
    description: Text
    qty: Annotated[int, Field(strict=True, ge=1, le=MAX_QTY)]
    unit_price: MoneyText
    tax_rate: RateText
    line_net: MoneyText
    line_tax: MoneyText | None = None


class InvoiceData(_Request):
    """An invoice as printed: the extraction schema, with amounts as decimal strings."""

    invoice_number: Text
    invoice_date: DateText
    supplier_name: Text
    supplier_tax_id: Text | None = None
    po_ref: Text
    service_period: Text | None = None
    notes: Annotated[str, Field(max_length=NOTES_MAX_LENGTH)] | None = None
    lines: Annotated[list[InvoiceLineData], Field(min_length=1, max_length=MAX_LINES)]
    subtotal: MoneyText
    tax_total: MoneyText
    total: MoneyText


class ValidationIssue(BaseModel):
    code: str = Field(examples=["line_net_mismatch"])
    message: str = Field(examples=["printed 3150.00, recomputed 3150.50"])
    line_index: int | None = Field(default=None, description="0-based line, if line-level")


class RecomputedLine(BaseModel):
    line_net: AmountText
    line_tax: AmountText


class Recomputed(BaseModel):
    """Exact amounts recomputed from the printed quantities, prices and rates."""

    lines: list[RecomputedLine]
    subtotal: AmountText
    tax_total: AmountText
    total: AmountText


class Validation(BaseModel):
    """PRODUCT-SPEC §5: deterministic arithmetic validation. ``recomputed`` is null only when
    the schema itself failed."""

    status: ValidationStatus
    issues: list[ValidationIssue]
    recomputed: Recomputed | None


class ValidateRequest(_Request):
    invoice: dict[str, JsonValue] = Field(
        description="Untrusted invoice data, e.g. a form being edited: schema problems are "
        "reported as issues, never rejected with an error."
    )


# --- jobs ----------------------------------------------------------------------------------


class JobError(BaseModel):
    code: str = Field(examples=["provider_error"])
    detail: str


class JobOut(BaseModel):
    id: int
    workspace_id: int
    kind: Literal["extraction"]
    target_id: int = Field(description="The document, for an extraction")
    mode: ExtractionMode
    status: JobStatus
    attempt: int
    reserved_usd: UsdText = Field(description="Estimated reservation for live jobs, otherwise 0")
    cost_usd: UsdText = Field(
        description="Live jobs: the reservation while running, then the charged cost (above "
        "the reservation only if the provider reported more usage than estimated); else 0"
    )
    result_id: int | None = Field(description="The extraction, once succeeded")
    error: JobError | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


# --- extractions ---------------------------------------------------------------------------


class Box(BaseModel):
    page: int = Field(ge=1)
    bbox: list[float] = Field(
        min_length=4, max_length=4, description="[x0, y0, x1, y1], PDF points from top-left"
    )


class NormalisationRecord(BaseModel):
    field: str
    original: str
    normalised: str | None
    status: Literal["normalised", "rejected"]
    reason: str | None


class Usage(BaseModel):
    input_tokens: int
    output_tokens: int
    cost_usd: UsdText
    cost_basis: Literal["none", "recorded", "live"] = Field(
        description="none: offline; recorded: the historical cost of the replayed run (not "
        "charged now); live: charged to the live budget"
    )


class ExtractionOut(BaseModel):
    id: int
    workspace_id: int
    document_id: int
    job_id: int
    mode: ExtractionMode
    extractor: str = Field(examples=["rules-v2", "gpt-6-luna"])
    prompt_version: str
    text_source: Literal["text_layer", "ocr"] | None
    request_sha256: Sha256
    raw_output: JsonValue = Field(description="Untrusted extractor output, as returned")
    normalisation: list[NormalisationRecord]
    invoice: InvoiceData | None = Field(description="null when the schema refused the output")
    validation: Validation
    locations: dict[str, list[Box]] = Field(
        description='Where each field is printed, e.g. "total" or "lines[0].unit_price"'
    )
    usage: Usage
    recorded_from: str | None
    accepted_invoice_id: int | None
    edited_fields: list[str]
    created_at: datetime


class ExtractionSummary(BaseModel):
    id: int
    mode: ExtractionMode
    extractor: str
    validation_status: ValidationStatus
    accepted_invoice_id: int | None
    created_at: datetime


class StartExtraction(_Request):
    mode: ExtractionMode = "rules"
    confirm_live: StrictBool = Field(
        default=False, description="Required (JSON true) for a live, paid run"
    )
    repeat_live: StrictBool = Field(
        default=False,
        description="JSON true to pay for another live run of an already extracted document",
    )


class LiveEstimate(BaseModel):
    """Estimated live extraction cost, computed locally from the PDF
    (no paid request). Actual cost may be higher. The budget is rechecked on submission."""

    document_id: int
    model: str
    estimate_usd: UsdText = Field(description="Reserved from the budget when the run starts")
    remaining_usd: UsdText
    fits_budget: bool


class AcceptRequest(_Request):
    invoice: InvoiceData | None = Field(
        default=None, description="The reviewed invoice, if edited; else the extraction's own"
    )


class ExceptionRef(BaseModel):
    id: int
    scenario: Literal[
        "price_discrepancy", "quantity_discrepancy", "potential_duplicate", "missing_authorization"
    ]


class AcceptOut(BaseModel):
    invoice_id: int
    workspace_id: int
    extraction_id: int
    edited_fields: list[str]
    status: Literal[
        "matched", "invalid_arithmetic", "unknown_supplier", "supplier_conflict", "unmatched_po"
    ]
    route: Literal["manual_review", "exceptions", "clear"]
    reasons: list[str]
    unmatched_items: list[str]
    exceptions: list[ExceptionRef]


# --- documents -----------------------------------------------------------------------------


class PageSize(BaseModel):
    width: float
    height: float


class DocumentOut(BaseModel):
    id: int
    workspace_id: int
    sha256: Sha256
    filename: str
    media_type: Literal["application/pdf"]
    size_bytes: int
    pages: int
    page_sizes: list[PageSize]
    origin: Literal["upload", "sample", "rendered"]
    created_at: datetime
    file_url: str
    extraction_modes: list[ExtractionMode] = Field(description="Modes available for this file")
    extractions: list[ExtractionSummary]
    jobs: list[JobOut] = Field(description="Most recent first")


class DocumentSummary(BaseModel):
    id: int
    filename: str
    origin: Literal["upload", "sample", "rendered"]
    created_at: datetime


# --- demo cases and workspaces -------------------------------------------------------------


class DemoCaseOut(BaseModel):
    id: str = Field(examples=["dev-matching-v2/doc-0001"])
    source: Literal["matching", "investigation"]
    dataset: str
    case: str
    title: str
    tag: str
    sample_document: Literal["dataset", "rendered", "none"]
    extraction_modes: list[ExtractionMode] = Field(description="For the sample document")


class CreateWorkspace(_Request):
    demo_case_id: str = Field(examples=["dev-matching-v2/doc-0001"])


class WorkspaceCounts(BaseModel):
    suppliers: int
    purchase_orders: int
    goods_receipts: int
    invoices: int
    documents: int
    contract_versions: int = Field(description="Indexed for retrieval (investigation cases)")


class WorkspaceOut(BaseModel):
    id: int
    demo_case_id: str | None
    title: str
    as_of: date | None
    created_at: datetime
    counts: WorkspaceCounts
    documents: list[DocumentSummary]


# --- meta ----------------------------------------------------------------------------------


class LiveStatus(BaseModel):
    armed: bool
    model: str
    budget_usd: UsdText
    spent_usd: UsdText = Field(
        description="Charged or reserved by live extractions and investigations, including "
        "those of deleted workspaces"
    )
    remaining_usd: UsdText
    exhausted: bool = Field(description="Live spending is blocked by the cap or a prior overrun")


class ExtractionInfo(BaseModel):
    modes: list[ExtractionMode]
    rules_version: str
    recorded_run: str
    ocr_available: bool
    max_upload_bytes: int
    max_pages: int


class InvestigationInfo(BaseModel):
    protocol: str = Field(description="Prompt, rules, validator and scoring versions (m5-v4)")
    prompt_version: str
    rules_version: str
    validator_version: str
    embedder: str = Field(description="Retrieval's embedding model on this server")
    recorded_run: str | None = Field(description="The frozen run B and C replay, if usable")
    recorded_embedder: str | None
    max_tool_calls: int
    token_budget: int
    wall_clock_s: float


class MetaOut(BaseModel):
    version: str
    environment: str
    live_ai: LiveStatus
    extraction: ExtractionInfo
    investigation: InvestigationInfo


# --- invoices, matching and exceptions (M7.2) ----------------------------------------------

Route = Literal["manual_review", "exceptions", "clear"]
MatchStatus = Literal[
    "matched", "invalid_arithmetic", "unknown_supplier", "supplier_conflict", "unmatched_po"
]
Scenario = Literal[
    "price_discrepancy", "quantity_discrepancy", "potential_duplicate", "missing_authorization"
]
Disposition = Literal["approved", "rejected_duplicate", "pending"]
DecimalText = Annotated[
    str,
    Field(
        pattern=r"^\d+(\.\d+)?$",
        examples=["0.4250"],
        description="A calculated value at full precision, decimal",
    ),
]
RecordId = Annotated[str, Field(description="A database id, as stored in the evidence")]


class OutcomeSummary(BaseModel):
    status: MatchStatus
    route: Route


InvoiceOrigin = Literal["case", "accepted", "legacy"]


class InvoiceSummary(BaseModel):
    id: int
    workspace_id: int
    invoice_number: str
    invoice_date: date
    supplier_name: str = Field(description="As printed")
    supplier_id: int | None = Field(description="The resolved supplier, if any")
    po_ref: str
    total: MoneyText = Field(description="As printed")
    disposition: Disposition
    origin: InvoiceOrigin = Field(
        description="case: prior invoice from a demo case; accepted: saved from a document; "
        "legacy: migrated from before workspaces"
    )
    document_id: int | None
    outcome: OutcomeSummary | None = Field(description="null when no match outcome was stored")
    exceptions: list[ExceptionRef]


class InvoicePage(BaseModel):
    items: list[InvoiceSummary]
    next_cursor: int | None = Field(
        description="Pass as cursor for the next page; null on the last page"
    )


class SupplierRef(BaseModel):
    id: int
    name: str
    tax_id: str | None


class PurchaseOrderRef(BaseModel):
    id: int
    po_number: str
    revision: int
    order_date: date
    supplier_id: int
    evidence_id: str = Field(examples=["po:PO-1042"])


class PriceLine(BaseModel):
    line_index: int
    item_code: str
    po_unit_price: AmountText
    invoice_unit_price: AmountText
    difference: AmountText = Field(description="|invoice - PO| unit price")
    limit: DecimalText = Field(description="1% of the PO unit price")


class PriceEvidence(BaseModel):
    purchase_order_id: RecordId
    po_number: str
    revision: int
    lines: list[PriceLine]


class QuantityLine(BaseModel):
    item_code: str
    po_qty: int
    this_invoice_qty: int
    prior_approved_qty: int
    prior_approved_invoices: list[RecordId]
    billed: int
    qty_received: int
    qty_rejected: int
    net_received: int
    goods_receipts: list[RecordId]


class QuantityEvidence(BaseModel):
    purchase_order_id: RecordId
    po_number: str
    revision: int
    lines: list[QuantityLine]


class DuplicateCandidate(BaseModel):
    invoice_id: RecordId
    disposition: Disposition
    invoice_number: str
    same_number: bool
    same_total: bool
    days_apart: int
    same_po: bool
    same_lines: bool
    same_service_period: bool | None = Field(description="null when either period is missing")
    service_periods: list[str | None] = Field(
        min_length=2, max_length=2, description="[earlier invoice, this invoice]"
    )
    totals: list[AmountText] = Field(
        min_length=2, max_length=2, description="Recomputed: [earlier, this]"
    )
    printed_totals: list[AmountText] = Field(
        min_length=2, max_length=2, description="As printed: [earlier, this]"
    )


class DuplicateEvidence(BaseModel):
    candidates: list[DuplicateCandidate]


class AuthorizationRecord(BaseModel):
    authorization_id: RecordId
    approved_amount: AmountText
    approver_limit: AmountText
    approved_at: DateText
    amount_covers_gross: bool
    limit_covers_gross: bool


class AuthorizationEvidence(BaseModel):
    purchase_order_id: RecordId
    po_number: str
    revision: int
    po_gross: AmountText
    authorizations: list[AuthorizationRecord] = Field(
        description="Visible records of the current revision; none qualifies"
    )


class PriceException(BaseModel):
    id: int
    scenario: Literal["price_discrepancy"]
    evidence: PriceEvidence


class QuantityException(BaseModel):
    id: int
    scenario: Literal["quantity_discrepancy"]
    evidence: QuantityEvidence


class DuplicateException(BaseModel):
    id: int
    scenario: Literal["potential_duplicate"]
    evidence: DuplicateEvidence


class AuthorizationException(BaseModel):
    id: int
    scenario: Literal["missing_authorization"]
    evidence: AuthorizationEvidence


ExceptionOut = Annotated[
    PriceException | QuantityException | DuplicateException | AuthorizationException,
    Field(discriminator="scenario"),
]


class MatchOutcomeOut(BaseModel):
    status: MatchStatus
    route: Route
    reasons: list[str] = Field(description="Why manual review is needed; empty otherwise")
    unmatched_items: list[str] = Field(description="Invoice item codes absent from the PO")
    purchase_order: PurchaseOrderRef | None = Field(description="The matched PO revision")
    supplier_candidate: SupplierRef | None = Field(
        description="supplier_conflict only: the name match whose tax id differs"
    )


class InvoiceLineOut(BaseModel):
    item_code: str
    description: str
    qty: int
    unit_price: MoneyText
    tax_rate: RateText
    line_net: MoneyText
    line_tax: MoneyText | None


class InvoiceSource(BaseModel):
    document_id: int
    filename: str
    file_url: str
    extraction_id: int
    extraction_mode: ExtractionMode
    extractor: str
    edited_fields: list[str]


class InvoiceDetail(BaseModel):
    """An invoice as stored (as printed, or as the reviewer corrected it), with its §5
    validation and its deterministic match outcome. Notes are untrusted text."""

    id: int
    workspace_id: int
    as_of: date | None = Field(description="The workspace's matching date")
    invoice_number: str
    invoice_date: date
    supplier_name: str
    supplier_tax_id: str | None
    po_ref: str
    service_period: str | None
    notes: str | None
    lines: list[InvoiceLineOut]
    subtotal: MoneyText
    tax_total: MoneyText
    total: MoneyText
    disposition: Disposition
    ingest_seq: int
    origin: InvoiceOrigin
    supplier: SupplierRef | None = Field(description="The resolved supplier, if any")
    validation: Validation
    outcome: MatchOutcomeOut | None
    exceptions: list[ExceptionOut]
    source: InvoiceSource | None


class ComparisonInvoiceSide(BaseModel):
    qty: int
    unit_price: MoneyText
    tax_rate: RateText
    line_net: MoneyText


class ComparisonPoSide(BaseModel):
    evidence_id: str = Field(examples=["po:PO-1042#line:1"])
    line_number: int = Field(description="1-based, in the PO revision")
    item_code: str
    description: str
    qty: int
    unit_price: MoneyText
    tax_rate: RateText


class PriceCheck(BaseModel):
    difference: AmountText = Field(description="Invoice minus PO unit price (signed)")
    limit: DecimalText = Field(description="1% of the PO unit price")
    exceeds: bool = Field(description="|difference| > limit")


class ReceiptLine(BaseModel):
    goods_receipt_id: int
    evidence_id: str = Field(examples=["grn:12"])
    grn_number: str
    received_date: date
    qty_received: int
    qty_rejected: int


class ReceivedSide(BaseModel):
    qty_received: int
    qty_rejected: int
    net_received: int
    receipts: list[ReceiptLine] = Field(description="Receipts visible on the matching date")


class ComparisonRow(BaseModel):
    line_index: int = Field(description="0-based invoice line")
    item_code: str
    description: str
    invoice: ComparisonInvoiceSide
    po: ComparisonPoSide | None = Field(description="null: the item is not on the PO")
    price: PriceCheck | None
    received: ReceivedSide | None = Field(
        description="null without a matched order or a known matching date"
    )
    quantity: QuantityLine | None = Field(
        description="The quantity exception's evidence for this item, when flagged"
    )
    flags: list[Scenario] = Field(description="Line-level exceptions, from the stored outcome")


class Comparison(BaseModel):
    """The three-way comparison of an accepted invoice. Flags come from the stored match
    outcome; the amounts beside them are recomputed exactly for display."""

    invoice_id: int
    as_of: date | None
    status: MatchStatus
    route: Route
    purchase_order: PurchaseOrderRef | None
    rows: list[ComparisonRow]
    po_lines_not_invoiced: list[ComparisonPoSide]
    exceptions: list[ExceptionOut]


# --- investigations (M7.3) -----------------------------------------------------------------

Config = Literal["A", "B", "C"]
InvestigationMode = Literal["rules", "recorded", "live"]
Cause = Literal["model", "validator", "budget", "schema", "provider"]
AbstainReason = Literal["conflicting_evidence", "missing_evidence", "other"]


class StartInvestigation(_Request):
    config: Config
    mode: InvestigationMode = Field(description="A: rules. B and C: recorded or live")
    confirm_live: StrictBool = Field(
        default=False, description="Required (JSON true) for a live, paid run"
    )
    repeat_live: StrictBool = Field(
        default=False, description="JSON true to pay for another live run of this configuration"
    )


class ModeOptionOut(BaseModel):
    mode: InvestigationMode
    available: bool
    reason: str | None


class ConfigOptions(BaseModel):
    config: Config
    modes: list[ModeOptionOut]


class InvestigatedException(BaseModel):
    id: int
    scenario: Scenario


class RecordingInfo(BaseModel):
    source: str = Field(description="The frozen run, repo-relative")
    date: DateText
    model: str
    embedder: str


class RunLabel(BaseModel):
    exception_id: int
    scenario: Scenario
    final_label: Label | None = Field(description="null when superseded (§6.2)")
    superseded: bool


class RunSummary(BaseModel):
    id: int
    workspace_id: int
    invoice_id: int
    config: Config
    mode: InvestigationMode
    status: JobStatus
    attempt: int
    protocol: str
    model: str | None
    embedder: str
    recorded_from: str | None
    reserved_usd: UsdText
    cost_usd: UsdText = Field(description="Live: the charged cost; rules and recorded: 0")
    error: JobError | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    labels: list[RunLabel] = Field(description="Per exception, once succeeded")


class InvestigationOverview(BaseModel):
    invoice_id: int
    investigable: bool
    reason: str | None = Field(description="Why not, when it cannot be investigated")
    exceptions: list[InvestigatedException] = Field(description="In investigation order (§6.2)")
    options: list[ConfigOptions]
    recording: RecordingInfo | None
    runs: list[RunSummary] = Field(description="Newest first")


class ClaimCheckOut(BaseModel):
    index: int
    field: str
    item_code: str | None
    value: str = Field(description="As the model wrote it (untrusted)")
    evidence_id: str
    exists: bool = Field(description="The cited record was returned to this investigation")
    structural: bool = Field(description="The field may be cited from that kind of record")
    failures: list[str]


class Impact(BaseModel):
    net_difference: MoneyText
    tax_difference: MoneyText
    gross_difference: MoneyText


class RuleCheck(BaseModel):
    rule_label: Label
    rule_abstain_reason: AbstainReason | None
    agrees: bool


class TraceStep(BaseModel):
    step: int
    actor: Literal["workflow", "model"]
    tool: str
    arguments: dict[str, Any]
    status: Literal["ok", "out_of_scope", "invalid_arguments", "unknown_tool"]
    evidence_ids: list[str]
    elapsed_s: float
    result: dict[str, Any] | None = Field(description="What the tool returned (untrusted text)")


class EvidenceRecord(BaseModel):
    evidence_id: str
    kind: str
    fields: dict[str, str] = Field(description="Normalised values a claim is checked against")
    item_code: str | None
    text: str | None = Field(description="A contract clause: untrusted text")
    contract_id: str | None
    version: str | None


class RecommendationUsage(BaseModel):
    model_calls: int
    input_tokens: int
    output_tokens: int
    schema_failures: int
    disclosures: int = Field(description="Out-of-scope records shown to the model: always 0")
    latency_s: float


class RecordedAnswer(BaseModel):
    date: DateText
    model: str
    final_label: Label | None
    raw_label: Label | None
    cause: Cause | None
    model_calls: int
    input_tokens: int
    output_tokens: int
    cost_usd: UsdText = Field(description="What the recorded calls cost then")


# --- reviews (M7.4) ------------------------------------------------------------------------

ReviewDecision = Literal["accept", "override"]
OverrideLabel = Literal[  # the closed set without abstain: a reviewer decides
    "approve",
    "hold_for_credit_note",
    "hold_pending_receipt",
    "reject_duplicate",
    "escalate_missing_authorization",
    "request_po_amendment",
]
ReviewState = Literal["pending", "reviewed", "all"]
ReviewerName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200, pattern=r"^[^\x00]*$"),
]
ReviewReason = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=r"^[^\x00]*$")
]


class RecordReview(_Request):
    decision: ReviewDecision
    override_label: OverrideLabel | None = Field(
        default=None, description="Required with override, and must differ from the label"
    )
    reason: ReviewReason | None = Field(default=None, description="Required with override")
    reviewer_name: ReviewerName = Field(description="Free text: there is no login (ADR-0004)")

    @model_validator(mode="after")
    def _consistent(self) -> "RecordReview":
        if self.reason == "":
            self.reason = None
        if self.decision == "override":
            if self.override_label is None or self.reason is None:
                raise ValueError("an override needs a label and a reason")
        elif self.override_label is not None:
            raise ValueError("accepting keeps the recommended label: send no override_label")
        return self


class ReviewOut(BaseModel):
    id: int
    recommendation_id: int
    reviewed_label: Label = Field(description="The recommendation's final label when reviewed")
    decision: ReviewDecision
    override_label: OverrideLabel | None
    reason: str | None
    reviewer_name: str
    created_at: datetime


class ReviewHistory(BaseModel):
    recommendation_id: int
    final_label: Label | None
    reviewable: bool
    reason: str | None = Field(description="Why not, when it cannot be reviewed")
    allowed_overrides: list[OverrideLabel]
    reviews: list[ReviewOut] = Field(description="Newest first: the first is the current one")


class QueueItem(BaseModel):
    recommendation_id: int
    run_id: int
    config: Config
    mode: InvestigationMode
    model: str | None
    invoice_id: int
    invoice_number: str
    supplier_name: str
    exception_id: int
    scenario: Scenario
    final_label: Label
    raw_label: Label | None
    abstained: bool
    finished_at: datetime | None
    review: ReviewOut | None = Field(description="The latest review; null while pending")
    review_count: int


class ReviewQueue(BaseModel):
    workspace_id: int
    state: ReviewState
    pending: int
    reviewed: int
    items: list[QueueItem] = Field(description="Pending first, then the latest reviewed first")


class RecommendationOut(BaseModel):
    id: int
    exception_id: int
    exception_key: str = Field(description="The investigation's own id: EX-<doc>-<kind>")
    scenario: Scenario
    position: int
    superseded: bool
    final_label: Label | None = Field(description="Decided by code, never by the model")
    raw_label: Label | None = Field(description="What the model (or the rules) proposed")
    abstained: bool
    cause: Cause | None
    abstain_reason: AbstainReason | None
    override: bool = Field(description="§6.4: a missing authorization is always escalated")
    rationale: str | None = Field(description="Model-written: untrusted, shown as text")
    confidence: Literal["low", "medium", "high"] | None
    claims: list[ClaimCheckOut]
    validator_version: str
    validator_failures: list[str]
    abstain_support: dict[str, Any] | None
    impact: Impact | None = Field(description="Deterministic Decimal amounts (§6.1 credit note)")
    impact_suppressed: str | None
    rule_check: RuleCheck | None = Field(description="Diagnostic only: never decides the label")
    trace: list[TraceStep]
    evidence: list[EvidenceRecord]
    usage: RecommendationUsage
    raw_output: str | None = Field(description="The model's final output, verbatim (untrusted)")
    recorded: RecordedAnswer | None = Field(description="The frozen run's answer, for comparison")
    review: ReviewOut | None = Field(description="The latest human review: simulated, no effect")
    review_count: int


class RunDetail(RunSummary):
    recommendations: list[RecommendationOut]
