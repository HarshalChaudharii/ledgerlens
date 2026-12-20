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
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue, StrictBool

from ledgerlens.extraction.schema import (
    MAX_LINES,
    MAX_QTY,
    MONEY_PATTERN,
    NOTES_MAX_LENGTH,
    RATE_PATTERN,
    TEXT_MAX_LENGTH,
)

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
    reserved_usd: UsdText = Field(
        description="Live jobs: the upper-bound reservation made before the call; else 0"
    )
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
    """The most a live extraction of this document may cost, computed locally from the PDF
    (no paid request). The budget is checked again when the run is submitted."""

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
        description="Charged or reserved by live jobs, including jobs of deleted workspaces"
    )
    remaining_usd: UsdText
    exhausted: bool = Field(description="Nothing remains: every live request is refused")


class ExtractionInfo(BaseModel):
    modes: list[ExtractionMode]
    rules_version: str
    recorded_run: str
    ocr_available: bool
    max_upload_bytes: int
    max_pages: int


class MetaOut(BaseModel):
    version: str
    environment: str
    live_ai: LiveStatus
    extraction: ExtractionInfo
