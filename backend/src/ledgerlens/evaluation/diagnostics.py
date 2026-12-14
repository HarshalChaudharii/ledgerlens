"""Secondary extraction diagnostics, reported separately from the primary metrics.

The primary metrics (``extraction_metrics``, EVALUATION section 5) are unchanged. These
diagnostics answer two further questions, using the primary scorer's line alignment (plus a
full-transcription tie-break that only resolves financially equivalent pairings) and its
normalisation:

1. **Unsupported optional-field predictions:** an optional field (``supplier_tax_id``,
   ``service_period``, ``notes``, or a line's ``line_tax``) that the prediction fills although
   the document does not print it. The strict line metric deliberately ignores a predicted
   ``line_tax`` that gold lacks, so these are invisible there.

   *Rate denominator (opportunities):* the optional slots where gold is absent, i.e. for each
   scored document, the optional header fields gold lacks plus the aligned line pairs whose gold
   line has no ``line_tax``. Schema failures contribute neither count nor opportunities.

2. **Full transcription exact match:** a document matches only if every printed field equals
   the prediction (header fields incl. ``service_period`` and ``notes``; every line field incl.
   ``description`` and ``line_tax``), every line is aligned on both sides, and there is no
   unsupported value. Stricter than the primary document exact match, which covers only the
   scored header fields and strict line fields.

Every difference is listed with its kind, so field-level reports can say *what* went wrong.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from ledgerlens.evaluation.extraction_metrics import (
    HEADER_FIELDS,
    LINE_FIELDS,
    align_lines,
    normalise_text,
)
from ledgerlens.extraction.schema import Invoice, InvoiceLine

OPTIONAL_HEADER_FIELDS = ("supplier_tax_id", "service_period", "notes")
TRANSCRIBED_HEADER_FIELDS = (*HEADER_FIELDS, "service_period", "notes")
_NORMALISED_TEXT = frozenset(
    {"invoice_number", "supplier_name", "supplier_tax_id", "po_ref", "service_period", "notes"}
)

Kind = Literal[
    "substitution",  # both present, different after normalisation
    "omission",  # gold prints it, the prediction lacks it
    "unsupported",  # the prediction has it, gold (the document) does not print it
    "missing_line",  # a gold line with no aligned predicted line
    "extra_line",  # a predicted line with no aligned gold line
    "schema_failure",  # the prediction failed the schema: nothing to compare
]


@dataclass(frozen=True)
class Difference:
    field: str  # "total", or "lines[<gold index>].<field>" (gold-anchored, stable across runs)
    kind: Kind
    gold: str | None
    predicted: str | None


@dataclass(frozen=True)
class DocumentDiagnostics:
    doc_id: str
    differences: tuple[Difference, ...]
    unsupported_optional: int
    unsupported_opportunities: int

    @property
    def full_transcription_match(self) -> bool:
        return not self.differences


def _value(obj: Invoice | InvoiceLine, name: str, *, text: bool) -> object:
    value: object = getattr(obj, name)
    if isinstance(value, str) and text:
        return normalise_text(value)
    return value


def _shown(value: object) -> str | None:
    return None if value is None else str(value)


def _compare(field: str, gold: object, predicted: object) -> Difference | None:
    if gold == predicted:
        return None
    if gold is None:
        kind: Kind = "unsupported"
    elif predicted is None:
        kind = "omission"
    else:
        kind = "substitution"
    return Difference(field, kind, _shown(gold), _shown(predicted))


def diagnose(doc_id: str, gold: Invoice, predicted: Invoice | None) -> DocumentDiagnostics:
    if predicted is None:
        failure = Difference("document", "schema_failure", None, None)
        return DocumentDiagnostics(doc_id, (failure,), 0, 0)

    differences: list[Difference] = []
    opportunities = 0
    for name in TRANSCRIBED_HEADER_FIELDS:
        text = name in _NORMALISED_TEXT
        g, p = _value(gold, name, text=text), _value(predicted, name, text=text)
        opportunities += name in OPTIONAL_HEADER_FIELDS and g is None
        if (diff := _compare(name, g, p)) is not None:
            differences.append(diff)

    # The primary alignment, with one extra tie-break: among financially equivalent pairings,
    # prefer fully transcribed pairs before order of appearance.
    pairs = align_lines(gold.lines, predicted.lines, prefer_full_transcription=True)
    for pair in pairs:
        gl, pl = gold.lines[pair.gold], predicted.lines[pair.predicted]
        opportunities += gl.line_tax is None
        for name in LINE_FIELDS:
            text = name == "description"
            field = f"lines[{pair.gold}].{name}"
            if diff := _compare(field, _value(gl, name, text=text), _value(pl, name, text=text)):
                differences.append(diff)
    aligned_gold = {pair.gold for pair in pairs}
    aligned_predicted = {pair.predicted for pair in pairs}
    differences += [
        Difference(f"lines[{i}]", "missing_line", gold.lines[i].item_code, None)
        for i in range(len(gold.lines))
        if i not in aligned_gold
    ]
    differences += [
        Difference(f"predicted_lines[{j}]", "extra_line", None, predicted.lines[j].item_code)
        for j in range(len(predicted.lines))
        if j not in aligned_predicted
    ]
    unsupported = sum(d.kind == "unsupported" for d in differences)
    return DocumentDiagnostics(doc_id, tuple(differences), unsupported, opportunities)


@dataclass(frozen=True)
class DiagnosticsReport:
    documents: int
    scored_documents: int  # excludes schema failures
    unsupported_optional_predictions: int
    unsupported_optional_opportunities: int
    full_transcription_matches: int

    @property
    def unsupported_optional_rate(self) -> float | None:
        if not self.unsupported_optional_opportunities:
            return None
        return self.unsupported_optional_predictions / self.unsupported_optional_opportunities

    @property
    def full_transcription_match_rate(self) -> float:
        return self.full_transcription_matches / self.documents


def aggregate_diagnostics(documents: Sequence[DocumentDiagnostics]) -> DiagnosticsReport:
    if not documents:
        raise ValueError("no documents to aggregate")
    return DiagnosticsReport(
        documents=len(documents),
        scored_documents=sum(
            not any(d.kind == "schema_failure" for d in doc.differences) for doc in documents
        ),
        unsupported_optional_predictions=sum(d.unsupported_optional for d in documents),
        unsupported_optional_opportunities=sum(d.unsupported_opportunities for d in documents),
        full_transcription_matches=sum(d.full_transcription_match for d in documents),
    )


def report_to_dict(report: DiagnosticsReport) -> dict[str, object]:
    return {
        "documents": report.documents,
        "scored_documents": report.scored_documents,
        "unsupported_optional_predictions": report.unsupported_optional_predictions,
        "unsupported_optional_opportunities": report.unsupported_optional_opportunities,
        "unsupported_optional_rate": report.unsupported_optional_rate,
        "full_transcription_matches": report.full_transcription_matches,
        "full_transcription_match_rate": report.full_transcription_match_rate,
        "definition": (
            "Secondary diagnostics; primary metrics unchanged. Opportunities = optional slots "
            "gold lacks (optional header fields + aligned lines without gold line_tax), "
            "schema failures excluded. Full transcription match = no difference of any kind on "
            "all printed fields, all lines aligned, no unsupported value."
        ),
    }
