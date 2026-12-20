"""The three extraction modes of the demo (M7.1, ADR-0012), over the existing M2 extractors.

- **rules**: ``rules_v2`` (the M2 baseline): the PDF text layer, or Tesseract OCR when there is
  none. Offline and free.
- **recorded**: the gpt-6-luna output recorded by the M2 development run
  (``RECORDED_RUN``), replayed. It is used only when this exact document was in that run, and
  this is proved, not assumed: the run's manifest must name the ``dev-extraction-v1``
  fingerprint and today's prompt and schema hashes, and the request hash recomputed from the
  stored bytes must equal the recorded one. Anything else is refused; nothing is substituted.
- **live**: ``OpenAIProvider`` with the recorded run's exact settings. Paid: the API gates it
  (armed server, per-request confirmation, budget), and tests use mocked providers only.

Every mode's output is untrusted. It goes through the same normalisation (raw amounts) and the
strict schema and §5 validation (``validate_raw``) before anything is shown or accepted.
"""

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from functools import cached_property
from pathlib import Path
from typing import Any, cast

import openai
import pypdfium2 as pdfium

from ledgerlens.demo.catalogue import EVALUATIONS_DIR, Catalogue
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.pdfium_lock import PDFIUM
from ledgerlens.evaluation import openai_provider
from ledgerlens.evaluation.harness import normalise_output
from ledgerlens.evaluation.openai_provider import AmountMode, OpenAIProvider
from ledgerlens.evaluation.providers import (
    ExtractionProvider,
    ProviderResponse,
    Usage,
    request_hash,
)
from ledgerlens.extraction import rules_v2
from ledgerlens.extraction.amounts import NormalisationRecord
from ledgerlens.extraction.ocr import Tesseract
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import Issue, ValidationResult, validate_raw
from ledgerlens.synthetic.formatting import (
    format_date_dmy,
    format_date_long,
    format_date_month_first,
    format_date_slash,
    format_indian,
    format_ungrouped,
    format_western,
)

RECORDED_RUN = Path("results/2026-12-15-m2-08-luna-vs-rules-dev/luna-run")
LIVE_MODEL = "gpt-6-luna"
LIVE_PROMPT_VERSION = openai_provider.RAW_PROMPT_VERSION  # as the recorded M2 run
LIVE_SETTINGS = {"max_output_tokens": 4000, "reasoning_effort": "none", "detail": "high"}
# The recorded predictions exactly as committed (sha256 of the file with LF line endings): a
# changed output is never replayed, even under an unchanged request hash.
RECORDED_PREDICTIONS_SHA256 = "62d090453940d35306315c119312c4701b0027f9123997494f01c17ec755d04a"
LIVE_TIMEOUT_S = 60.0  # M7-PLAN §7; the evaluation harness keeps its own 120 s
MAX_LOCATIONS = 3  # a value printed more often than this is not highlighted


class ExtractionUnavailable(DemoError):
    """The mode cannot run for this document."""


@dataclass(frozen=True)
class Outcome:
    extractor: str
    prompt_version: str
    request_sha256: str
    raw: Any  # untrusted, as returned
    amount_mode: AmountMode = "normalised"
    text_source: str | None = None
    usage: Usage = field(default_factory=Usage)
    cost_usd: Decimal = Decimal("0")
    recorded_from: str | None = None

    def normalised(self) -> tuple[Any, tuple[NormalisationRecord, ...]]:
        return normalise_output(self.raw, self.amount_mode)

    def parsed(self) -> tuple[Invoice | None, ValidationResult]:
        """Normalise (raw amounts), then the strict schema and §5. A rejected amount is a schema
        failure, as in the evaluation harness (``harness.parse_output``)."""
        data, records = self.normalised()
        rejected = [r for r in records if r.status == "rejected"]
        if rejected:
            issues = tuple(
                Issue("schema", f"{r.field}: the amount could not be normalised ({r.reason})")
                for r in rejected
            )
            return None, ValidationResult("invalid", issues, None)
        return validate_raw(data)


# --- rules ---------------------------------------------------------------------------------


def run_rules(pdf: bytes, tesseract: Callable[[], Tesseract]) -> Outcome:
    with PDFIUM:  # the text layer, or the OCR page rendering (Tesseract runs under it too)
        if rules_v2.has_text_layer(pdf):
            text, source = rules_v2.document_text(pdf, None)
        else:
            try:
                engine = tesseract()
            except Exception:
                raise ExtractionUnavailable(
                    "ocr_unavailable",
                    "the PDF has no text layer and Tesseract OCR is not installed or configured",
                ) from None
            text, source = rules_v2.document_text(pdf, engine)
    raw = rules_v2.extract_fields(text, ocr=source == "ocr")
    return Outcome(
        extractor=rules_v2.VERSION,
        prompt_version=rules_v2.VERSION,
        request_sha256=request_hash(rules_v2.VERSION, pdf),
        raw=raw,
        text_source=source,
    )


# --- recorded ------------------------------------------------------------------------------


def _recorder() -> OpenAIProvider:
    """The recorded run's provider, used only to recompute request hashes: no client, no call."""
    return OpenAIProvider(
        cast(openai.OpenAI, None),
        LIVE_MODEL,
        LIVE_PROMPT_VERSION,
        max_output_tokens=cast(int, LIVE_SETTINGS["max_output_tokens"]),
        reasoning_effort=cast(str, LIVE_SETTINGS["reasoning_effort"]),
        detail="high",
    )


class Recordings:
    """The recorded M2 gpt-6-luna development run, verified once and indexed by PDF sha256."""

    def __init__(self, catalogue: Catalogue, evaluations_dir: Path = EVALUATIONS_DIR) -> None:
        self.catalogue = catalogue
        self.run_dir = evaluations_dir / RECORDED_RUN

    @property
    def source(self) -> str:
        return f"evaluations/{RECORDED_RUN.as_posix()}"

    @cached_property
    def _index(self) -> dict[str, dict[str, Any]]:
        manifest = json.loads((self.run_dir / "manifest.json").read_text(encoding="utf-8"))
        settings = manifest["provider_settings"]
        expected = {
            "status": "completed",
            "dataset sha256": self.catalogue.extraction_dataset_sha256,
            "prompt_version": LIVE_PROMPT_VERSION,
            "model": LIVE_MODEL,
            "prompt_sha256": openai_provider.prompt_sha256(LIVE_PROMPT_VERSION),
            "schema_sha256": openai_provider.schema_sha256(LIVE_PROMPT_VERSION),
            **LIVE_SETTINGS,
        }
        actual = {
            "status": manifest["status"],
            "dataset sha256": manifest["dataset"]["sha256"],
            "prompt_version": manifest["prompt_version"],
            "model": manifest["model"]["model"],
            "prompt_sha256": settings["prompt_sha256"],
            "schema_sha256": settings["schema_sha256"],
            **{key: settings[key] for key in LIVE_SETTINGS},
        }
        if actual != expected:
            return {}  # the recording no longer describes today's extractor: never replayed
        predictions = (self.run_dir / "predictions.jsonl").read_bytes().replace(b"\r\n", b"\n")
        if hashlib.sha256(predictions).hexdigest() != RECORDED_PREDICTIONS_SHA256:
            return {}  # not the committed recording: never replayed
        documents = self.catalogue.extraction_documents
        index = {}
        for line in predictions.decode("utf-8").splitlines():
            row = json.loads(line)
            if row["error"] is None and row["doc_id"] in documents:
                index[documents[row["doc_id"]]] = row
        return index

    def available(self, sha256: str) -> bool:
        return sha256 in self._index

    def replay(self, pdf: bytes, sha256: str) -> Outcome:
        row = self._index.get(sha256)
        if row is None:
            raise ExtractionUnavailable(
                "recording_unavailable",
                "no recorded extraction exists for this exact document; use rules or live",
            )
        if _recorder().request_sha256(pdf) != row["request_sha256"]:
            raise ExtractionUnavailable(
                "recording_mismatch",
                "the recorded request does not match this document under today's prompt",
            )
        usage = Usage(row["usage"]["input_tokens"], row["usage"]["output_tokens"])
        return Outcome(
            extractor=LIVE_MODEL,
            prompt_version=LIVE_PROMPT_VERSION,
            request_sha256=row["request_sha256"],
            raw=row["raw"],
            amount_mode="raw",
            usage=usage,
            cost_usd=Decimal(row["cost_usd"]),
            recorded_from=self.source,
        )


# --- live ----------------------------------------------------------------------------------


def live_provider() -> ExtractionProvider:
    """The live provider, with the recorded run's settings. Needs OPENAI_API_KEY (backend/.env);
    the key is read by ``make_client`` and never logged or returned."""
    return OpenAIProvider(
        openai_provider.make_client(timeout=LIVE_TIMEOUT_S),
        LIVE_MODEL,
        LIVE_PROMPT_VERSION,
        max_output_tokens=cast(int, LIVE_SETTINGS["max_output_tokens"]),
        reasoning_effort=cast(str, LIVE_SETTINGS["reasoning_effort"]),
        detail="high",
    )


def outcome_from_live(
    provider: ExtractionProvider, response: ProviderResponse, cost: Decimal
) -> Outcome:
    return Outcome(
        extractor=provider.model,
        prompt_version=provider.prompt_version,
        request_sha256=response.request_sha256,
        raw=response.raw,
        amount_mode=openai_provider.amount_mode(provider.prompt_version),
        usage=response.usage,
        cost_usd=cost,
    )


# --- field locations -----------------------------------------------------------------------


def _money(value: Decimal) -> list[str]:
    return list(
        dict.fromkeys([format_western(value), format_indian(value), format_ungrouped(value)])
    )


def _dates(value: date) -> list[str]:
    formats = (format_date_dmy, format_date_slash, format_date_long, format_date_month_first)
    return list(dict.fromkeys([value.isoformat(), *(f(value) for f in formats)]))


def _candidates(invoice: Invoice) -> dict[str, list[str]]:
    """The printed forms of each field worth highlighting (quantities and rates are not: short
    numbers match too much)."""
    fields: dict[str, list[str]] = {}
    for name in ("invoice_number", "supplier_name", "supplier_tax_id", "po_ref", "service_period"):
        value = getattr(invoice, name)
        if value:
            fields[name] = [value]
    fields["invoice_date"] = _dates(invoice.invoice_date)
    for name in ("subtotal", "tax_total", "total"):
        fields[name] = _money(getattr(invoice, name))
    for index, line in enumerate(invoice.lines):
        fields[f"lines[{index}].item_code"] = [line.item_code]
        fields[f"lines[{index}].description"] = [line.description]
        for name in ("unit_price", "line_net", "line_tax"):
            value = getattr(line, name)
            if value is not None:
                fields[f"lines[{index}].{name}"] = _money(value)
    return fields


def locate_fields(pdf: bytes, invoice: Invoice) -> dict[str, list[dict[str, Any]]]:
    """Where each value is printed, from the PDF text layer: exact whole-word text matches only.

    Boxes are ``[x0, y0, x1, y1]`` in PDF points from the page's top-left corner. A value that is
    not found, or found more than ``MAX_LOCATIONS`` times, is left out: never guessed. A scanned
    PDF (no text layer) gets no locations.
    """
    with PDFIUM:
        return _locate(pdf, invoice)


def _locate(pdf: bytes, invoice: Invoice) -> dict[str, list[dict[str, Any]]]:
    if not rules_v2.has_text_layer(pdf):
        return {}
    document = pdfium.PdfDocument(pdf)
    try:
        pages = []
        for index in range(len(document)):
            page = document[index]
            pages.append((page, page.get_textpage(), page.get_size()[1]))
        located: dict[str, list[dict[str, Any]]] = {}
        for name, texts in _candidates(invoice).items():
            boxes: list[dict[str, Any]] = []
            for number, (_, textpage, height) in enumerate(pages, start=1):
                for text in texts:
                    searcher = textpage.search(text, match_case=True, match_whole_word=True)
                    try:
                        while (found := searcher.get_next()) is not None:
                            start, count = found
                            rects = [
                                textpage.get_rect(i)
                                for i in range(textpage.count_rects(start, count))
                            ]
                            left = min(r[0] for r in rects)
                            right = max(r[2] for r in rects)
                            top = max(r[3] for r in rects)
                            bottom = min(r[1] for r in rects)
                            box = [left, height - top, right, height - bottom]
                            boxes.append(
                                {"page": number, "bbox": [round(float(v), 2) for v in box]}
                            )
                    finally:
                        searcher.close()
            if 0 < len(boxes) <= MAX_LOCATIONS:
                located[name] = boxes
        return located
    finally:
        for page, textpage, _ in pages:
            textpage.close()
            page.close()
        document.close()
