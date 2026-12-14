"""Extraction metrics (EVALUATION section 5, "Extraction (M2)").

Gold is what the document **prints** (the ``invoice`` part of the ground truth), never the
financially recomputed values: an extractor that "corrects" a supplier's printed tax total is
wrong. The scorer receives only a gold ``Invoice`` and a predicted ``Invoice`` (or ``None`` for a
schema failure), so it is independent of the extraction provider.

Normalisation: amounts are ``Decimal`` and compare by value (1250.0 == 1250.00); dates compare as
dates; text is case-folded with whitespace collapsed; item codes must match exactly.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from fractions import Fraction
from typing import Literal

from ledgerlens.evaluation.assignment import min_cost_assignment
from ledgerlens.extraction.schema import Invoice, InvoiceLine
from ledgerlens.extraction.validation import Outcome, validate_invoice

HEADER_FIELDS = (
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "supplier_tax_id",
    "po_ref",
    "subtotal",
    "tax_total",
    "total",
)
_TEXT_HEADER_FIELDS = frozenset({"invoice_number", "supplier_name", "supplier_tax_id", "po_ref"})

STRICT_LINE_FIELDS = ("item_code", "qty", "unit_price", "tax_rate", "line_net")
"""``line_tax`` is also strict, but only when the gold line has it."""
LINE_FIELDS = (*STRICT_LINE_FIELDS, "description", "line_tax")
_COMPARED_FIELDS = ("qty", "unit_price", "tax_rate", "line_net")
_MAX_EQUAL = len(_COMPARED_FIELDS) + 1  # + line_tax

DESCRIPTION_THRESHOLD = Fraction(4, 5)
_SIMILARITY_SCALE = 10**6


def normalise_text(text: str) -> str:
    return " ".join(text.casefold().split())


@dataclass(frozen=True)
class Counts:
    tp: int = 0
    fp: int = 0
    fn: int = 0

    def __add__(self, other: "Counts") -> "Counts":
        return Counts(self.tp + other.tp, self.fp + other.fp, self.fn + other.fn)

    # A ratio with an empty denominator is reported as 0.0 (nothing predicted, nothing found).
    @property
    def precision(self) -> float:
        return self.tp / (self.tp + self.fp) if self.tp + self.fp else 0.0

    @property
    def recall(self) -> float:
        return self.tp / (self.tp + self.fn) if self.tp + self.fn else 0.0

    @property
    def f1(self) -> float:
        p, r = self.precision, self.recall
        return 2 * p * r / (p + r) if p + r else 0.0


@dataclass(frozen=True)
class Tally:
    correct: int = 0
    total: int = 0

    def __add__(self, other: "Tally") -> "Tally":
        return Tally(self.correct + other.correct, self.total + other.total)

    @property
    def accuracy(self) -> float | None:
        return self.correct / self.total if self.total else None


@dataclass(frozen=True)
class LinePair:
    gold: int  # index into the gold lines
    predicted: int  # index into the predicted lines
    method: Literal["item_code", "description"]


@dataclass(frozen=True)
class DocumentScore:
    doc_id: str
    schema_failure: bool
    header_by_field: dict[str, Counts]
    lines: Counts
    line_fields: dict[str, Tally]
    alignment: tuple[LinePair, ...]
    total_match: bool
    exact_match: bool  # every header tuple and every strict line correct, nothing spurious
    validation_outcome: Outcome  # of the prediction; a schema failure is "invalid"

    @property
    def header(self) -> Counts:
        return sum(self.header_by_field.values(), Counts())


# --- header ---------------------------------------------------------------------------------


def _header_value(invoice: Invoice, name: str) -> object:
    value: object = getattr(invoice, name)
    if isinstance(value, str) and name in _TEXT_HEADER_FIELDS:
        return normalise_text(value)
    return value


def _score_header_field(gold: object, predicted: object) -> Counts:
    """One field = at most one (document, field, value) tuple on each side."""
    if gold is None and predicted is None:
        return Counts()
    if predicted is None:
        return Counts(fn=1)  # omission
    if gold is None:
        return Counts(fp=1)  # spurious (hallucinated) value
    return Counts(tp=1) if gold == predicted else Counts(fp=1, fn=1)  # correct / substitution


# --- line alignment -------------------------------------------------------------------------


def _equal_strict_values(gold: InvoiceLine, predicted: InvoiceLine) -> int:
    """Equal strict values besides the shared code; line_tax counts only when gold prints it."""
    equal = sum(bool(getattr(gold, name) == getattr(predicted, name)) for name in _COMPARED_FIELDS)
    if gold.line_tax is not None:
        equal += gold.line_tax == predicted.line_tax
    return equal


def _same_code_score(gold: InvoiceLine, predicted: InvoiceLine, strict_weight: int) -> int:
    """Lexicographic: a fully correct pair outweighs any total of equal values."""
    return int(_strictly_equal(gold, predicted)) * strict_weight + _equal_strict_values(
        gold, predicted
    )


def _fully_transcribed(gold: InvoiceLine, predicted: InvoiceLine) -> bool:
    """Every line field equal, including description (normalised) and line_tax (even absent)."""
    return (
        all(getattr(gold, name) == getattr(predicted, name) for name in STRICT_LINE_FIELDS)
        and gold.line_tax == predicted.line_tax
        and normalise_text(gold.description) == normalise_text(predicted.description)
    )


def _similarity(gold: str, predicted: str) -> Fraction:
    a, b = normalise_text(gold), normalise_text(predicted)
    total = len(a) + len(b)
    if total == 0:
        return Fraction(1)
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    matched = sum(block.size for block in matcher.get_matching_blocks())
    return Fraction(2 * matched, total)  # SequenceMatcher.ratio(), kept exact


def _assign(
    gold: Sequence[int], predicted: Sequence[int], score: list[list[int]]
) -> list[tuple[int, int]]:
    """Maximise ``score``; among equal scores prefer pairs close in order of appearance."""
    weight = len(gold) * len(predicted) + 1  # exceeds any total positional displacement
    cost = [
        [-score[a][b] * weight + abs(a - b) for b in range(len(predicted))]
        for a in range(len(gold))
    ]
    return [(gold[a], predicted[b]) for a, b in min_cost_assignment(cost)]


def align_lines(
    gold: Sequence[InvoiceLine],
    predicted: Sequence[InvoiceLine],
    *,
    prefer_full_transcription: bool = False,
) -> list[LinePair]:
    """Alignment happens before scoring (EVALUATION section 5).

    1. Lines with the same ``item_code`` pair one-to-one, by assignment maximising, in order:
       the number of strictly correct pairs; then the number of equal strict values (qty,
       unit_price, tax_rate, line_net, and line_tax when gold prints it); then closeness in
       order of appearance.

       With ``prefer_full_transcription`` (secondary diagnostics only), pairings that tie on
       both financial criteria are further ranked by the number of fully transcribed pairs
       (description and line_tax included) *before* order of appearance. This tier can only
       break financial ties: it never overrides a better strict or equal-values pairing, and
       the primary metrics never use it.
    2. Every line still unpaired (its code is absent on the other side, or surplus within a code)
       is paired by assignment on normalised description similarity. Only pairs with similarity
       >= 0.8 count; the others stay unaligned.
    """
    pairs: list[LinePair] = []
    codes = dict.fromkeys(line.item_code for line in gold)  # ordered, unique
    for code in codes:
        g = [i for i, line in enumerate(gold) if line.item_code == code]
        p = [j for j, line in enumerate(predicted) if line.item_code == code]
        # Exceeds the largest possible total of equal values over all pairs of this code.
        strict_weight = _MAX_EQUAL * min(len(g), len(p)) + 1
        score = [[_same_code_score(gold[i], predicted[j], strict_weight) for j in p] for i in g]
        if prefer_full_transcription:
            # Exceeds the largest possible number of fully transcribed pairs of this code.
            tier = min(len(g), len(p)) + 1
            score = [
                [
                    score[a][b] * tier + _fully_transcribed(gold[i], predicted[j])
                    for b, j in enumerate(p)
                ]
                for a, i in enumerate(g)
            ]
        pairs += [LinePair(i, j, "item_code") for i, j in _assign(g, p, score)]

    paired_gold = {pair.gold for pair in pairs}
    paired_predicted = {pair.predicted for pair in pairs}
    g = [i for i in range(len(gold)) if i not in paired_gold]
    p = [j for j in range(len(predicted)) if j not in paired_predicted]
    similarity = [
        [_similarity(gold[i].description, predicted[j].description) for j in p] for i in g
    ]
    # Pairs below the threshold score 0, so they never displace an acceptable pair.
    score = [
        [int(s * _SIMILARITY_SCALE) if s >= DESCRIPTION_THRESHOLD else 0 for s in row]
        for row in similarity
    ]
    for i, j in _assign(g, p, score):
        if similarity[g.index(i)][p.index(j)] >= DESCRIPTION_THRESHOLD:
            pairs.append(LinePair(i, j, "description"))
    return sorted(pairs, key=lambda pair: pair.gold)


# --- line scoring ---------------------------------------------------------------------------


def _strictly_equal(gold: InvoiceLine, predicted: InvoiceLine) -> bool:
    if any(getattr(gold, name) != getattr(predicted, name) for name in STRICT_LINE_FIELDS):
        return False
    # line_tax is strict only when gold has it; a predicted value gold lacks is ignored here.
    return gold.line_tax is None or gold.line_tax == predicted.line_tax


def _field_correct(name: str, gold: InvoiceLine, predicted: InvoiceLine) -> bool | None:
    """None means the field is not counted for this pair."""
    if name == "description":
        return normalise_text(gold.description) == normalise_text(predicted.description)
    if name == "line_tax" and gold.line_tax is None and predicted.line_tax is None:
        return None
    return bool(getattr(gold, name) == getattr(predicted, name))


def _score_lines(
    gold: Sequence[InvoiceLine], predicted: Sequence[InvoiceLine], pairs: Sequence[LinePair]
) -> tuple[Counts, dict[str, Tally]]:
    counts = Counts(
        fp=len(predicted) - len(pairs),  # predicted lines left unaligned
        fn=len(gold) - len(pairs),  # gold lines left unaligned
    )
    tallies = {name: Tally() for name in LINE_FIELDS}
    for pair in pairs:
        g, p = gold[pair.gold], predicted[pair.predicted]
        counts += Counts(tp=1) if _strictly_equal(g, p) else Counts(fp=1, fn=1)
        for name in LINE_FIELDS:
            correct = _field_correct(name, g, p)
            if correct is not None:
                tallies[name] += Tally(int(correct), 1)
    return counts, tallies


# --- documents and reports ------------------------------------------------------------------


def score_document(doc_id: str, gold: Invoice, predicted: Invoice | None) -> DocumentScore:
    """Score one document. ``predicted`` is ``None`` when the output failed the schema."""
    if predicted is None:
        return DocumentScore(
            doc_id=doc_id,
            schema_failure=True,
            header_by_field={
                name: Counts(fn=int(getattr(gold, name) is not None)) for name in HEADER_FIELDS
            },
            lines=Counts(fn=len(gold.lines)),
            line_fields={name: Tally() for name in LINE_FIELDS},
            alignment=(),
            total_match=False,
            exact_match=False,
            validation_outcome="invalid",
        )

    header = {
        name: _score_header_field(_header_value(gold, name), _header_value(predicted, name))
        for name in HEADER_FIELDS
    }
    pairs = align_lines(gold.lines, predicted.lines)
    lines, tallies = _score_lines(gold.lines, predicted.lines, pairs)
    header_total = sum(header.values(), Counts())
    return DocumentScore(
        doc_id=doc_id,
        schema_failure=False,
        header_by_field=header,
        lines=lines,
        line_fields=tallies,
        alignment=tuple(pairs),
        total_match=gold.total == predicted.total,
        exact_match=header_total.fp == header_total.fn == lines.fp == lines.fn == 0,
        validation_outcome=validate_invoice(predicted).outcome,
    )


@dataclass(frozen=True)
class ExtractionReport:
    documents: int
    header: Counts  # micro over all (document, field, value) tuples
    header_by_field: dict[str, Counts]
    lines: Counts  # strict line-item counts, micro over all documents
    line_fields: dict[str, Tally]  # per-field accuracy over aligned lines
    total_exact_match_rate: float
    document_exact_match_rate: float
    schema_failure_rate: float
    validation_outcomes: dict[str, int] = field(default_factory=dict)


def _sum_counts(values: Iterable[Counts]) -> Counts:
    return sum(values, Counts())


def aggregate(scores: Sequence[DocumentScore]) -> ExtractionReport:
    if not scores:
        raise ValueError("no documents to aggregate")
    n = len(scores)
    outcomes: dict[str, int] = {"valid": 0, "rounding_warning": 0, "invalid": 0}
    for score in scores:
        outcomes[score.validation_outcome] += 1
    return ExtractionReport(
        documents=n,
        header=_sum_counts(s.header for s in scores),
        header_by_field={
            name: _sum_counts(s.header_by_field[name] for s in scores) for name in HEADER_FIELDS
        },
        lines=_sum_counts(s.lines for s in scores),
        line_fields={
            name: sum((s.line_fields[name] for s in scores), Tally()) for name in LINE_FIELDS
        },
        total_exact_match_rate=sum(s.total_match for s in scores) / n,
        document_exact_match_rate=sum(s.exact_match for s in scores) / n,
        schema_failure_rate=sum(s.schema_failure for s in scores) / n,
        validation_outcomes=outcomes,
    )
