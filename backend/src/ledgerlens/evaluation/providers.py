"""Extraction providers: anything that turns a document's bytes into raw extractor output.

A provider receives **only document bytes**: never a path, a file name, a template id or any
ground truth. The OpenAI multimodal provider (`openai_provider.py`) implements the same interface.
"""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

from ledgerlens.extraction import ocr, rules_baseline, rules_v2
from ledgerlens.extraction.ocr import Tesseract, TesseractInfo, find_executable
from ledgerlens.extraction.rules_baseline import extract_invoice


@dataclass(frozen=True)
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens, self.output_tokens + other.output_tokens
        )


Billing = Literal["not_billed", "billed", "unknown"]


class ProviderError(Exception):
    """A failed provider call, with what is known about whether it was billed.

    ``not_billed``: the request was rejected before any generation (e.g. HTTP 4xx).
    ``billed``: the provider generated and reported usage, but the result is unusable (e.g. the
    output was truncated or refused); ``usage`` holds the reported tokens.
    ``unknown``: the outcome is uncertain (timeout, connection loss, server error). The harness
    charges the pre-call estimate: an uncertain failure is never treated as free.
    """

    def __init__(self, message: str, *, billing: Billing, usage: Usage | None = None) -> None:
        super().__init__(message)
        if billing == "billed" and usage is None:
            raise ValueError("a billed failure must report its usage")
        self.billing: Billing = billing
        self.usage = usage


@dataclass(frozen=True)
class ProviderResponse:
    raw: Any  # untrusted: parsed later by validate_raw
    usage: Usage
    request_sha256: str  # hash of everything the model saw (document + prompt)
    served_model: str | None = None  # the model id a live provider reports having used


class ExtractionProvider(Protocol):
    @property
    def name(self) -> str: ...  # implementation family, e.g. "rules"

    @property
    def model(self) -> str: ...  # exact model id and version; the pricing-table key

    @property
    def prompt_version(self) -> str: ...

    @property
    def deterministic(self) -> bool: ...  # same input always gives the same output

    def estimate(self, document: bytes) -> Usage:
        """Upper-bound usage for one call, used for the budget check *before* calling."""
        ...

    def extract(self, document: bytes) -> ProviderResponse: ...


def request_hash(prompt_version: str, document: bytes) -> str:
    return hashlib.sha256(prompt_version.encode() + b"\0" + document).hexdigest()


@dataclass(frozen=True)
class RulesBaselineProvider:
    """The rule-based text-layer baseline (no model, no cost)."""

    name: str = "rules"
    model: str = "rules-baseline"
    prompt_version: str = "rules-v1"
    deterministic: bool = True

    def estimate(self, document: bytes) -> Usage:
        return Usage()

    def extract(self, document: bytes) -> ProviderResponse:
        return ProviderResponse(
            extract_invoice(document), Usage(), request_hash(self.prompt_version, document)
        )


def rules_v2_sha256() -> str:
    """Fingerprint of the v2 rules, the v1 helpers they import (parse_amount, parse_rate,
    pdf_text) and the OCR code: proves which frozen version produced a run."""
    digest = hashlib.sha256()
    for module in (rules_v2, rules_baseline, ocr):
        source = Path(str(module.__file__)).read_bytes().replace(b"\r\n", b"\n")
        digest.update(module.__name__.encode() + b"\0" + source + b"\0")
    return digest.hexdigest()


@dataclass(frozen=True)
class RulesOcrProvider:
    """The rule-based baseline, version 2: text layer, else Tesseract OCR (no model, no cost).

    Built with ``locate()``, which finds Tesseract and checks its version and language data
    before any document is read, so a run never starts without a working OCR engine.
    """

    tesseract: Tesseract
    info: TesseractInfo
    name: str = "rules"
    model: str = "rules-ocr-baseline"
    prompt_version: str = rules_v2.VERSION
    deterministic: bool = True

    @classmethod
    def locate(cls) -> "RulesOcrProvider":
        tesseract = Tesseract(find_executable())
        return cls(tesseract, tesseract.info())

    def settings(self) -> dict[str, Any]:
        return {
            "text_source": "the PDF text layer if any page has one, otherwise Tesseract OCR",
            "ocr_engine": "tesseract",
            "tesseract_version": self.info.version,
            "traineddata_sha256": self.info.traineddata_sha256,
            **self.tesseract.settings(),
            "rules_sha256": rules_v2_sha256(),
        }

    def estimate(self, document: bytes) -> Usage:
        return Usage()

    def extract(self, document: bytes) -> ProviderResponse:
        return ProviderResponse(
            rules_v2.extract_invoice(document, self.tesseract),
            Usage(),
            request_hash(self.prompt_version, document),
        )


@dataclass(frozen=True)
class ReplayProvider:
    """Deterministic mock: replays recorded responses keyed by the document's SHA-256.

    Used in normal tests and the leakage perturbation check, so no live model is ever called
    there. ``usage_per_call`` lets tests exercise budget control with non-zero token counts.
    """

    responses: Mapping[str, Any]
    model: str = "replay"
    prompt_version: str = "replay-v1"
    usage_per_call: Usage = Usage()
    name: str = "replay"
    deterministic: bool = True

    @classmethod
    def from_file(cls, path: Path, *, model: str, prompt_version: str) -> "ReplayProvider":
        responses = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(responses, dict):
            raise ValueError("a responses file maps document SHA-256 -> raw output")
        return cls(responses, model=model, prompt_version=prompt_version)

    def estimate(self, document: bytes) -> Usage:
        return self.usage_per_call

    def extract(self, document: bytes) -> ProviderResponse:
        key = hashlib.sha256(document).hexdigest()
        if key not in self.responses:
            raise LookupError(f"no recorded response for document {key[:12]}")
        return ProviderResponse(
            self.responses[key], self.usage_per_call, request_hash(self.prompt_version, document)
        )
