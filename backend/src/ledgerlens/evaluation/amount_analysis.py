"""Offline analysis of the amount-formatting series (M2 step 7). Makes no model call.

    uv run python -m ledgerlens.evaluation.amount_analysis --series SERIES_DIR \
        --dataset DATASET_ROOT --out OUT_DIR

Reads each finished run of the series (``runs.jsonl`` -> ``runs/<run_id>/``) and the dataset's
three variants, verifies every variant's documents, ground truth and fingerprint and that each
run used the variant it claims, then writes ``comparison.json``, ``comparison.md``,
``paired-results.csv`` and ``monetary-errors.csv``.

**Unit of analysis: one printed money value** of one base invoice, identified by the invoice id
and a gold-anchored field id (``subtotal`` or ``lines[2:WIRE-11].unit_price``: the gold line's
index and item code), never by a predicted position. Predicted lines are matched to gold lines
by the primary scorer's alignment. For every run, every printed money value gets exactly one
status, so the end-to-end denominator never shrinks:

- ``correct`` / ``incorrect``: a usable prediction with the right / a wrong value;
- ``missing``: a usable prediction without this value (line unaligned, or no line_tax);
- ``rejected``: Pipeline B only, Python rejected this value's printed form (the document is then
  a schema failure, so its other values are ``unavailable``);
- ``unavailable``: no usable prediction (provider error, schema failure, or not attempted).

A value the document does not print but the prediction supplies (a line tax on T2, or any
amount on an unaligned predicted line) is counted separately as *unsupported*.

**Only completed runs are measured.** A run that stopped early (``aborted_budget``, or never
started because its estimate exceeded its cap) has no complete evidence of model performance:
it is excluded from every accuracy, paired, consistency and cost-quality figure and reported
separately (status, calls made, spending, reason). Inside a completed run, provider errors,
schema failures and normalisation rejections still count against the run.

Normalisation statistics (Pipeline B) come from *every* normalisation record, independent of
line alignment, so a rejected amount on an extra or misidentified line is still counted.

Raw transcription (Pipeline B only): the model's string against the printed string, exactly
(``exact``), or after removing an INR prefix on either side (``number_exact``).

Statistics are descriptive. Twelve base invoices are the independent units; repeated runs and
the several values of one invoice are not independent, so no significance is claimed.
"""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from ledgerlens.evaluation.diagnostics import diagnose
from ledgerlens.evaluation.extraction_metrics import aggregate, score_document
from ledgerlens.evaluation.harness import (
    load_dataset,
    load_verified_gold,
    normalise_output,
    parse_output,
    percentile,
    read_verified,
    report_to_dict,
)
from ledgerlens.evaluation.openai_provider import amount_mode
from ledgerlens.extraction.schema import Invoice, InvoiceLine
from ledgerlens.extraction.validation import validate_raw
from ledgerlens.synthetic.amount_variants import amount_range, field_type

STATUSES = ("correct", "incorrect", "missing", "rejected", "unavailable")
RAW_STATUSES = ("exact", "number_exact", "mismatch", "missing", "unavailable")
_INR_PREFIX = re.compile(r"^(?:₹|Rs\.?|INR) ?")


# --- gold -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class GoldAmount:
    doc_id: str
    field_id: str  # gold-anchored, e.g. "lines[2:WIRE-11].unit_price"
    path: str  # printed path, e.g. "lines[2].unit_price"
    field_type: str
    value: Decimal
    range: str
    template: str
    printed: dict[str, tuple[str, str]]  # amount format -> (number, text)


@dataclass(frozen=True)
class Variant:
    name: str
    sha256: str
    golds: dict[str, Invoice]


def _field_id(path: str, gold: Invoice) -> str:
    if not path.startswith("lines["):
        return path
    index = int(path[len("lines[") : path.index("]")])
    return f"lines[{index}:{gold.lines[index].item_code}]{path[path.index(']') + 1 :]}"


def load_gold(root: Path) -> tuple[dict[str, Variant], list[GoldAmount]]:
    """Verify every variant and return its gold, plus the printed money values (one per base
    invoice and field, with each variant's printed strings)."""
    top = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    variants: dict[str, Variant] = {}
    printed: dict[tuple[str, str], dict[str, tuple[str, str]]] = defaultdict(dict)
    meta: dict[tuple[str, str], tuple[Decimal, str]] = {}
    for name, sha in top["variants"].items():
        dataset = load_dataset(root / name)
        if dataset.sha256 != sha:
            raise ValueError(f"variant {name}: fingerprint differs from the top manifest")
        golds = load_verified_gold(dataset, verify_documents=True)
        variants[name] = Variant(name, sha, golds)
        for doc_id, truth_path, expected in dataset.ground_truth:
            truth = json.loads(read_verified(truth_path, expected))
            for amount in truth["printed_amounts"]:
                key = (doc_id, amount["field"])
                printed[key][name] = (amount["number"], amount["text"])
                meta[key] = (Decimal(amount["value"]), truth["template"])
    first = next(iter(variants.values())).golds
    amounts = []
    for (doc_id, path), strings in sorted(printed.items()):
        if set(strings) != set(variants):
            raise ValueError(f"{doc_id} {path}: not printed in every variant")
        value, template = meta[(doc_id, path)]
        amounts.append(
            GoldAmount(
                doc_id,
                _field_id(path, first[doc_id]),
                path,
                field_type(path),
                value,
                amount_range(value),
                template,
                dict(strings),
            )
        )
    return variants, amounts


# --- runs -----------------------------------------------------------------------------------


@dataclass(frozen=True)
class RunData:
    run_id: str
    manifest: dict[str, Any]
    predictions: dict[str, dict[str, Any]]

    @property
    def series(self) -> dict[str, Any]:
        info: dict[str, Any] = self.manifest["series"]
        return info


class ArtifactError(ValueError):
    """A run's saved records are inconsistent with each other or with the plan."""


IDENTITY = ("run_id", "phase", "round", "model_label", "model", "pipeline", "amount_format")
IDENTITY_MORE = ("condition", "prompt_version", "run_cap_usd", "position")


def check_run(
    run_id: str, manifest: dict[str, Any], rows: list[dict[str, Any]], planned: dict[str, Any]
) -> None:
    """Refuse a run whose records disagree: every prediction once, in the recorded order, the
    count the manifest gives, and the identity the plan gives. A completed run must hold
    exactly the planned invoices; an incomplete one a prefix of them."""
    where = f"{run_id}: "
    ids = [r["doc_id"] for r in rows]
    duplicates = sorted({d for d in ids if ids.count(d) > 1})
    if duplicates:
        raise ArtifactError(where + f"duplicate predictions for {', '.join(duplicates)}")
    if len(rows) != manifest["documents_attempted"]:
        raise ArtifactError(
            where + f"{len(rows)} predictions, but the manifest records "
            f"{manifest['documents_attempted']}"
        )
    if ids != manifest["document_order"]:
        raise ArtifactError(where + "prediction order differs from the manifest's document order")
    expected = planned["document_order"]
    if manifest["status"] == "completed":
        if ids != expected:
            missing = sorted(set(expected) - set(ids))
            unexpected = sorted(set(ids) - set(expected))
            raise ArtifactError(
                where + f"invoices differ from the plan (missing {missing or 'none'}, "
                f"unexpected {unexpected or 'none'}, or out of order)"
            )
    elif ids != expected[: len(ids)]:
        raise ArtifactError(where + "invoices are not a prefix of the planned order")
    series = manifest.get("series") or {}
    for key in (*IDENTITY, *IDENTITY_MORE):
        if series.get(key) != planned.get(key):
            raise ArtifactError(
                where + f"{key} is {series.get(key)!r}, but the plan says {planned.get(key)!r}"
            )
    if (manifest["model"]["model"], manifest["prompt_version"]) != (
        planned["model"],
        planned["prompt_version"],
    ):
        raise ArtifactError(where + "model or prompt version differs from the plan")


def load_runs(series_dir: Path) -> tuple[list[RunData], list[str], list[dict[str, Any]]]:
    """Runs with an end event and a run directory; planned runs never started; and runs that
    ended without a run directory (refused before any call). Every loaded run passes
    ``check_run``: inconsistent records are refused, never silently resolved."""
    plan = json.loads((series_dir / "plan.json").read_text(encoding="utf-8"))
    events_file = series_dir / "runs.jsonl"
    events = (
        [json.loads(line) for line in events_file.read_text(encoding="utf-8").splitlines() if line]
        if events_file.exists()
        else []
    )
    ended = {e["run_id"]: e for e in events if e["event"] == "end" and e.get("run_dir")}
    runs = []
    for planned in plan:
        event = ended.get(planned["run_id"])
        if event is None:
            continue
        directory = series_dir / event["run_dir"]
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
        if manifest["status"] == "invalid_leakage":
            raise ValueError(f"{planned['run_id']}: invalid_leakage runs cannot be analysed")
        rows = [
            json.loads(line)
            for line in (directory / "predictions.jsonl").read_text(encoding="utf-8").splitlines()
            if line
        ]
        check_run(planned["run_id"], manifest, rows, planned)
        runs.append(RunData(planned["run_id"], manifest, {r["doc_id"]: r for r in rows}))
    not_run = [e for e in events if e["event"] == "end" and not e.get("run_dir")]
    finished = set(ended) | {e["run_id"] for e in not_run}
    missing = [p["run_id"] for p in plan if p["run_id"] not in finished]
    return runs, missing, not_run


# --- per-run outcomes -----------------------------------------------------------------------


@dataclass(frozen=True)
class Outcome:
    run_id: str
    model: str  # the series model label
    pipeline: str
    amount_format: str
    round: int
    condition: str
    doc_id: str
    field_id: str
    field_type: str
    range: str
    template: str
    gold: str
    printed: str
    status: str
    predicted: str | None
    raw: str | None
    raw_status: str | None  # Pipeline B only
    reason: str | None  # rejection reason


@dataclass(frozen=True)
class Unsupported:
    run_id: str
    doc_id: str
    field: str  # predicted path
    value: str


@dataclass(frozen=True)
class NormalisationRow:
    """One normalisation record of a Pipeline B prediction, whatever its line alignment."""

    run_id: str
    doc_id: str
    field: str  # path in the raw output
    gold_field_id: str | None  # the gold value it maps to, or None (extra/unmatched line)
    original: Any
    status: str
    reason: str | None


@dataclass(frozen=True)
class Document:
    run_id: str
    doc_id: str
    attempted: bool
    provider_error: bool
    schema_failure: bool  # includes normalisation rejections
    normalisation_failure: bool
    amounts_normalised: int  # Pipeline B: money values the normaliser saw (accepted or not)
    exact_match: bool
    full_transcription: bool
    latency_s: float | None


def _raw_value(raw: Any, path: str) -> Any:
    if not isinstance(raw, dict):
        return None
    if not path.startswith("lines["):
        return raw.get(path)
    index, name = int(path[6 : path.index("]")]), path.rsplit(".", 1)[1]
    lines = raw.get("lines")
    if not isinstance(lines, list) or index >= len(lines) or not isinstance(lines[index], dict):
        return None
    return lines[index].get(name)


def _raw_status(value: Any, number: str, text: str) -> str:
    if not isinstance(value, str):
        return "missing"
    stripped = value.strip(" \t\u00a0")
    if stripped == text:
        return "exact"
    if _INR_PREFIX.sub("", stripped) == number:
        return "number_exact"
    return "mismatch"


def _code_match(gold: Invoice, raw: Any) -> dict[int, int]:
    """Gold line -> raw line by a unique, exactly equal item code (for unparsable output)."""
    lines = raw.get("lines") if isinstance(raw, dict) else None
    if not isinstance(lines, list):
        return {}
    codes = [line.get("item_code") if isinstance(line, dict) else None for line in lines]
    result = {}
    for i, line in enumerate(gold.lines):
        matches = [j for j, code in enumerate(codes) if code == line.item_code]
        if len(matches) == 1:
            result[i] = matches[0]
    return result


def analyse_run(
    run: RunData, variant: Variant, amounts: Sequence[GoldAmount]
) -> tuple[list[Outcome], list[Unsupported], list[Document], list[NormalisationRow]]:
    info = run.series
    mode = amount_mode(run.manifest["prompt_version"])
    fmt = info["amount_format"]
    outcomes, unsupported, documents = [], [], []
    normalisation: list[NormalisationRow] = []
    by_doc: dict[str, list[GoldAmount]] = defaultdict(list)
    for amount in amounts:
        by_doc[amount.doc_id].append(amount)

    for doc_id, gold in sorted(variant.golds.items()):
        prediction = run.predictions.get(doc_id)
        raw = prediction["raw"] if prediction else None
        error = prediction is None or bool(prediction.get("error"))
        records = normalise_output(raw, mode)[1] if not error else ()
        rejected = {r.field: r.reason for r in records if r.status == "rejected"}
        parsed = None
        normalised = None
        if not error and not rejected:
            normalised = normalise_output(raw, mode)[0]
            parsed = validate_raw(normalised)[0]
        score = score_document(doc_id, gold, parsed)
        mapping = (
            {pair.gold: pair.predicted for pair in score.alignment}
            if parsed is not None
            else _code_match(gold, raw)
        )
        gold_ids = {a.path: a.field_id for a in by_doc[doc_id]}
        predicted_to_gold = {p: g for g, p in mapping.items()}
        for record in records:
            target = record.field
            if target.startswith("lines["):
                raw_index = int(target[6 : target.index("]")])
                i = predicted_to_gold.get(raw_index)
                target = "" if i is None else f"lines[{i}]{target[target.index(']') + 1 :]}"
            normalisation.append(
                NormalisationRow(
                    run.run_id,
                    doc_id,
                    record.field,
                    gold_ids.get(target),
                    record.original,
                    record.status,
                    record.reason,
                )
            )
        documents.append(
            Document(
                run.run_id,
                doc_id,
                prediction is not None,
                prediction is not None and bool(prediction.get("error")),
                prediction is not None and not error and parsed is None,
                bool(rejected),
                len(records),
                score.exact_match,
                diagnose(doc_id, gold, parsed).full_transcription_match,
                prediction["latency_s"] if prediction else None,
            )
        )

        for amount in by_doc[doc_id]:
            j: int | None = None
            if amount.path.startswith("lines["):
                j = mapping.get(int(amount.path[6 : amount.path.index("]")]))
                path = None if j is None else f"lines[{j}].{amount.field_type}"
            else:
                path = amount.path
            predicted: Decimal | None = None
            if error:
                status = "unavailable"
            elif rejected:
                status = "rejected" if path in rejected else "unavailable"
            elif parsed is None:
                status = "unavailable"
            elif path is None:
                status = "missing"
            else:
                source: Invoice | InvoiceLine = (
                    parsed if j is None else parsed.lines[j]  # j is set for line fields
                )
                predicted = getattr(source, amount.field_type)
                if predicted is None:
                    status = "missing"
                else:
                    status = "correct" if predicted == amount.value else "incorrect"
            raw_value = None if error or path is None else _raw_value(raw, path)
            number, text = amount.printed[fmt]
            raw_status = None
            if mode == "raw":
                raw_status = (
                    "unavailable"
                    if error
                    else "missing"
                    if path is None
                    else _raw_status(raw_value, number, text)
                )
            outcomes.append(
                Outcome(
                    run.run_id,
                    info["model_label"],
                    info["pipeline"],
                    fmt,
                    info["round"],
                    info["condition"],
                    doc_id,
                    amount.field_id,
                    amount.field_type,
                    amount.range,
                    amount.template,
                    str(amount.value),
                    text,
                    status,
                    None if predicted is None else str(predicted),
                    raw_value if isinstance(raw_value, str) else None,
                    raw_status,
                    rejected.get(path or ""),
                )
            )

        if parsed is not None:
            paired = {pair.predicted: pair.gold for pair in score.alignment}
            for j, line in enumerate(parsed.lines):
                names: tuple[str, ...] = ("unit_price", "line_net", "line_tax")  # unaligned line
                if j in paired:  # an aligned line: only a tax the gold line lacks
                    names = ("line_tax",) if gold.lines[paired[j]].line_tax is None else ()
                for name in names:
                    value = getattr(line, name)
                    if value is not None:
                        unsupported.append(
                            Unsupported(run.run_id, doc_id, f"lines[{j}].{name}", str(value))
                        )
    return outcomes, unsupported, documents, normalisation


# --- aggregation ----------------------------------------------------------------------------


def tally(outcomes: Iterable[Outcome]) -> dict[str, Any]:
    counts = Counter(o.status for o in outcomes)
    total = sum(counts.values())
    result: dict[str, Any] = {"total": total, **{s: counts.get(s, 0) for s in STATUSES}}
    result["accuracy"] = counts.get("correct", 0) / total if total else None
    return result


def raw_tally(outcomes: Iterable[Outcome]) -> dict[str, Any]:
    counts = Counter(o.raw_status for o in outcomes if o.raw_status is not None)
    total = sum(counts.values())
    result: dict[str, Any] = {"total": total, **{s: counts.get(s, 0) for s in RAW_STATUSES}}
    result["exact_rate"] = counts.get("exact", 0) / total if total else None
    result["number_exact_or_better_rate"] = (
        (counts.get("exact", 0) + counts.get("number_exact", 0)) / total if total else None
    )
    return result


def _group(outcomes: Sequence[Outcome], *keys: str) -> dict[tuple[Any, ...], list[Outcome]]:
    groups: dict[tuple[Any, ...], list[Outcome]] = defaultdict(list)
    for o in outcomes:
        groups[tuple(getattr(o, k) for k in keys)].append(o)
    return dict(sorted(groups.items()))


def _key(values: tuple[Any, ...]) -> str:
    return "|".join(str(v) for v in values)


def breakdown(outcomes: Sequence[Outcome], by: str) -> dict[str, dict[str, Any]]:
    """Accuracy per model x condition x ``by`` (pooled over rounds)."""
    return {
        _key(k): tally(v)
        for k, v in _group(outcomes, "model", "pipeline", "amount_format", by).items()
    }


# --- paired comparisons ---------------------------------------------------------------------

PAIR_CATEGORIES = (
    "both_correct",
    "both_wrong",
    "first_wrong_second_right",
    "first_right_second_wrong",
    "missing",
)


def pair_category(first: str, second: str) -> str:
    valued = ("correct", "incorrect")
    if first not in valued or second not in valued:
        return "missing"
    if first == second:
        return "both_correct" if first == "correct" else "both_wrong"
    return "first_wrong_second_right" if second == "correct" else "first_right_second_wrong"


@dataclass(frozen=True)
class Comparison:
    name: str
    key: str  # the outcome attribute that differs: "amount_format" or "pipeline"
    first: str
    second: str
    within: str  # the attribute held fixed besides model and round
    differing_only: bool  # restrict to values whose printed numbers differ


def comparisons(formats: Sequence[str]) -> list[Comparison]:
    result = []
    for pipeline in ("A", "B"):
        result += [
            Comparison(
                f"{pipeline}: indian vs ungrouped",
                "amount_format",
                "indian",
                "ungrouped",
                pipeline,
                False,
            ),
            Comparison(
                f"{pipeline}: western vs ungrouped",
                "amount_format",
                "western",
                "ungrouped",
                pipeline,
                False,
            ),
            Comparison(
                f"{pipeline}: indian vs western (strings differ)",
                "amount_format",
                "indian",
                "western",
                pipeline,
                True,
            ),
        ]
    result += [Comparison(f"{fmt}: A vs B", "pipeline", "A", "B", fmt, False) for fmt in formats]
    return [c for c in result if c.key == "pipeline" or {c.first, c.second} <= set(formats)]


def paired_rows(
    outcomes: Sequence[Outcome], amounts: Sequence[GoldAmount], comparison: Comparison
) -> list[dict[str, Any]]:
    printed = {(a.doc_id, a.field_id): a.printed for a in amounts}
    fixed = "pipeline" if comparison.key == "amount_format" else "amount_format"
    index: dict[tuple[Any, ...], Outcome] = {}
    for o in outcomes:
        if getattr(o, fixed) == comparison.within:
            index[(o.model, o.round, getattr(o, comparison.key), o.doc_id, o.field_id)] = o
    rows = []
    for (model, round_, side, doc_id, field_id), first in sorted(index.items()):
        if side != comparison.first:
            continue
        second = index.get((model, round_, comparison.second, doc_id, field_id))
        if second is None:
            continue  # the other run has not been executed
        strings = printed[(doc_id, field_id)]
        if (
            comparison.differing_only
            and strings[comparison.first][0] == strings[comparison.second][0]
        ):
            continue
        rows.append(
            {
                "comparison": comparison.name,
                "model": model,
                "round": round_,
                "doc_id": doc_id,
                "field_id": field_id,
                "field_type": first.field_type,
                "range": first.range,
                "template": first.template,
                "first": f"{first.condition}",
                "second": f"{second.condition}",
                "first_status": first.status,
                "second_status": second.status,
                "category": pair_category(first.status, second.status),
            }
        )
    return rows


def summarise_pairs(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    """Category counts, percentage-point difference (second - first) and per-invoice signs."""
    n = len(rows)
    counts = Counter(r["category"] for r in rows)
    first_correct = sum(r["first_status"] == "correct" for r in rows)
    second_correct = sum(r["second_status"] == "correct" for r in rows)
    per_invoice: dict[str, list[int]] = defaultdict(lambda: [0, 0])
    for r in rows:
        per_invoice[r["doc_id"]][0] += r["first_status"] == "correct"
        per_invoice[r["doc_id"]][1] += r["second_status"] == "correct"
    signs = Counter(
        "second_better" if b > a else "first_better" if a > b else "equal"
        for a, b in per_invoice.values()
    )
    return {
        "pairs": n,
        **{c: counts.get(c, 0) for c in PAIR_CATEGORIES},
        "first_accuracy": first_correct / n if n else None,
        "second_accuracy": second_correct / n if n else None,
        "pp_difference": (second_correct - first_correct) * 100 / n if n else None,
        "invoices": {s: signs.get(s, 0) for s in ("second_better", "first_better", "equal")},
    }


# --- consistency (repeated rounds) ----------------------------------------------------------


def amount(value: str | None) -> Decimal | None:
    """A predicted money string as a number, for *numerical* comparison (``7.0`` == ``7.00``).
    Lexical comparison (the exact string) is kept separately where it is reported."""
    if value is None:
        return None
    try:
        number = Decimal(value)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def _category(values: Sequence[Outcome], same: Callable[[Outcome], object]) -> str:
    if len({same(v) for v in values}) != 1:
        return "varies"
    return "identical_correct" if values[0].status == "correct" else "identical_wrong"


def consistency(outcomes: Sequence[Outcome]) -> dict[str, dict[str, Any]]:
    """Per model x condition with more than one round: how each value behaves across rounds.

    *Identical* means numerically equal (``7.0`` and ``7.00`` are the same amount). The same
    categories by exact string are reported under ``lexical``.
    """
    result = {}
    for key, group in _group(outcomes, "model", "pipeline", "amount_format").items():
        rounds = sorted({o.round for o in group})
        if len(rounds) < 2:
            continue
        by_field: dict[tuple[str, str], dict[int, Outcome]] = defaultdict(dict)
        for o in group:
            by_field[(o.doc_id, o.field_id)][o.round] = o
        categories: Counter[str] = Counter()
        lexical: Counter[str] = Counter()
        wrong_rounds: Counter[int] = Counter()  # values with every round scored: rounds wrong
        for per_round in by_field.values():
            values = [per_round.get(r) for r in rounds]
            scored = [v for v in values if v is not None and v.status in ("correct", "incorrect")]
            if len(scored) != len(rounds):
                categories["missing"] += 1
                lexical["missing"] += 1
                continue
            wrong_rounds[sum(v.status == "incorrect" for v in scored)] += 1
            categories[_category(scored, lambda v: amount(v.predicted))] += 1
            lexical[_category(scored, lambda v: v.predicted)] += 1
        accuracies = [tally(o for o in group if o.round == r)["accuracy"] for r in rounds]
        valid = [a for a in accuracies if a is not None]
        result[_key(key)] = {
            "rounds": rounds,
            "values": len(by_field),
            **{
                c: categories.get(c, 0)
                for c in ("identical_correct", "identical_wrong", "varies", "missing")
            },
            "lexical": {
                c: lexical.get(c, 0)
                for c in ("identical_correct", "identical_wrong", "varies", "missing")
            },
            "wrong_in_rounds": {str(k): wrong_rounds.get(k, 0) for k in range(len(rounds) + 1)},
            "accuracy_per_round": accuracies,
            "accuracy_mean": sum(valid) / len(valid) if valid else None,
            "accuracy_min": min(valid) if valid else None,
            "accuracy_max": max(valid) if valid else None,
        }
    return result


# --- identically printed values, repeated predictions ---------------------------------------

IDENTICAL_PAIR = ("indian", "western")


def identical_print(
    outcomes: Sequence[Outcome], amounts: Sequence[GoldAmount]
) -> dict[str, dict[str, Any]]:
    """Accuracy on the values printed with the *same string* in the Indian and Western
    variants, per model x pipeline x round: only the rest of the document differs.

    ``indian_only``/``western_only`` count values right in one variant and wrong in the other.
    """
    first, second = IDENTICAL_PAIR
    same = {
        (a.doc_id, a.field_id)
        for a in amounts
        if first in a.printed and second in a.printed and a.printed[first] == a.printed[second]
    }
    mine = [
        o for o in outcomes if o.amount_format in IDENTICAL_PAIR and (o.doc_id, o.field_id) in same
    ]
    result = {}
    for key, group in _group(mine, "model", "pipeline", "round").items():
        status = {(o.amount_format, o.doc_id, o.field_id): o.status for o in group}
        result[_key(key)] = {
            "values": len(same),
            first: tally(o for o in group if o.amount_format == first),
            second: tally(o for o in group if o.amount_format == second),
            f"{first}_only": sum(
                status.get((first, *k)) == "correct" and status.get((second, *k)) == "incorrect"
                for k in same
            ),
            f"{second}_only": sum(
                status.get((second, *k)) == "correct" and status.get((first, *k)) == "incorrect"
                for k in same
            ),
        }
    return result


REPEATED_VALUE_MIN = 5  # one wrong value in at least this many money fields of one invoice


def repeated_values(outcomes: Sequence[Outcome]) -> list[dict[str, Any]]:
    """Invoices where one wrong amount fills several money fields (e.g. every line price
    returned as ``1.5``): a degenerate output rather than independent misreadings. Amounts are
    compared numerically; ``forms`` lists the strings that were returned for it."""
    rows = []
    for (run_id, doc_id), group in sorted(_group(outcomes, "run_id", "doc_id").items()):
        forms: dict[Decimal, Counter[str]] = defaultdict(Counter)
        for o in group:
            number = amount(o.predicted)
            if o.status == "incorrect" and number is not None and o.predicted is not None:
                forms[number][o.predicted] += 1
        for _number, strings in sorted(forms.items(), key=lambda i: (-i[1].total(), i[0])):
            count = strings.total()
            if count >= REPEATED_VALUE_MIN:
                first = group[0]
                value = strings.most_common(1)[0][0]
                rows.append(
                    {
                        "run_id": run_id,
                        "model": first.model,
                        "condition": first.condition,
                        "amount_format": first.amount_format,
                        "round": first.round,
                        "doc_id": doc_id,
                        "value": value,
                        "forms": sorted(strings),
                        "fields": count,
                    }
                )
    return rows


# --- cost, latency, failures ----------------------------------------------------------------


def _usd_per(cost: Decimal, count: int) -> str | None:
    return str((cost / count).quantize(Decimal("0.000001"))) if count else None


def cost_quality(
    runs: Sequence[RunData], documents: Sequence[Document], keys: Callable[[RunData], str]
) -> dict[str, dict[str, Any]]:
    groups: dict[str, list[RunData]] = defaultdict(list)
    for run in runs:
        groups[keys(run)].append(run)
    result = {}
    for name, members in sorted(groups.items()):
        ids = {r.run_id for r in members}
        docs = [d for d in documents if d.run_id in ids]
        predictions = [p for r in members for p in r.predictions.values()]
        confirmed = sum(
            (
                Decimal(p["cost_usd"])
                for p in predictions
                if p["cost_basis"] != "estimated_upper_bound"
            ),
            Decimal("0"),
        )
        unconfirmed = sum(
            (
                Decimal(p["cost_usd"])
                for p in predictions
                if p["cost_basis"] == "estimated_upper_bound"
            ),
            Decimal("0"),
        )
        cost = confirmed + unconfirmed
        latencies = [p["latency_s"] for p in predictions]
        attempted = sum(d.attempted for d in docs)
        result[name] = {
            "runs": len(members),
            "invoices": len(docs),
            "attempted": attempted,
            "input_tokens": sum(p["usage"]["input_tokens"] for p in predictions),
            "output_tokens": sum(p["usage"]["output_tokens"] for p in predictions),
            "cost_confirmed_usd": str(confirmed),
            "cost_unconfirmed_usd": str(unconfirmed),
            "cost_per_invoice_usd": _usd_per(cost, attempted),
            "primary_exact_documents": sum(d.exact_match for d in docs),
            "cost_per_primary_exact_document_usd": _usd_per(cost, sum(d.exact_match for d in docs)),
            "fully_transcribed_documents": sum(d.full_transcription for d in docs),
            "cost_per_fully_transcribed_document_usd": _usd_per(
                cost, sum(d.full_transcription for d in docs)
            ),
            "latency_p50_s": percentile(latencies, 50),
            "latency_p95_s": percentile(latencies, 95),
            "provider_errors": sum(d.provider_error for d in docs),
            "schema_failures": sum(d.schema_failure for d in docs),
            "normalisation_failures": sum(d.normalisation_failure for d in docs),
        }
    return result


# --- the whole analysis ---------------------------------------------------------------------


def recompute_primary(run: RunData, variant: Variant) -> dict[str, Any]:
    """The run's primary metrics, recomputed from its saved predictions as the harness would."""
    mode = amount_mode(run.manifest["prompt_version"])
    scores = [
        score_document(doc_id, variant.golds[doc_id], parse_output(p["raw"], p["error"], mode))
        for doc_id, p in run.predictions.items()
    ]
    recomputed: dict[str, Any] = json.loads(json.dumps(report_to_dict(aggregate(scores))))
    return recomputed


def _condition(run: RunData) -> str:
    s = run.series
    return f"{s['model_label']}|{s['pipeline']}|{s['amount_format']}"


def analyse(series_dir: Path, dataset_root: Path) -> dict[str, Any]:
    variants, amounts = load_gold(dataset_root)
    loaded, not_started, refused = load_runs(series_dir)
    plan_rows = json.loads((series_dir / "plan.json").read_text(encoding="utf-8"))
    replaced = sorted(r["replaces"] for r in plan_rows if r.get("replaces"))
    not_started = [r for r in not_started if r not in replaced]
    runs = [r for r in loaded if r.manifest["status"] == "completed"]
    incomplete = [
        {
            "run_id": r.run_id,
            "position": r.series["position"],
            "status": r.manifest["status"],
            "condition": r.series["condition"],
            "model": r.manifest["model"]["model"],
            "round": r.series["round"],
            "calls": len(r.predictions),
            "provider_errors": r.manifest["provider_errors"],
            "cost_usd": r.manifest["cost_usd"],
            "cost_unconfirmed_usd": r.manifest["cost_unconfirmed_usd"],
            "budget_message": r.manifest["budget_message"],
            "series_limit_reached": r.manifest.get("series_limit_reached"),
        }
        for r in loaded
        if r.manifest["status"] != "completed"
    ] + [
        {"run_id": e["run_id"], "status": e["status"], "calls": 0, "cost_usd": "0"} for e in refused
    ]
    outcomes: list[Outcome] = []
    unsupported: list[Unsupported] = []
    documents: list[Document] = []
    normalisation: list[NormalisationRow] = []
    run_rows = []
    for run in runs:
        variant = variants[run.series["amount_format"]]
        if run.manifest["dataset"]["sha256"] != variant.sha256:
            raise ValueError(f"{run.run_id} did not run on the {variant.name} variant")
        o, u, d, n = analyse_run(run, variant, amounts)
        outcomes += o
        unsupported += u
        documents += d
        normalisation += n
        # Primary metrics: the harness's own metrics.json (written only for a completed run),
        # checked against a recomputation from the saved predictions.
        metrics_file = series_dir / "runs" / run.run_id / "metrics.json"
        if not metrics_file.exists():
            raise ArtifactError(f"{run.run_id}: a completed run has no metrics.json")
        primary = json.loads(metrics_file.read_text(encoding="utf-8"))
        if primary != recompute_primary(run, variant):
            raise ArtifactError(
                f"{run.run_id}: metrics.json differs from a recomputation from its predictions"
            )
        run_rows.append(
            {
                "run_id": run.run_id,
                "position": run.series["position"],
                "status": run.manifest["status"],
                "model": run.manifest["model"]["model"],
                "served_models": run.manifest["model"]["served_models"],
                "condition": run.series["condition"],
                "round": run.series["round"],
                "started_at": run.manifest["started_at"],
                "documents_attempted": run.manifest["documents_attempted"],
                "cost_usd": run.manifest["cost_usd"],
                "monetary": tally(o),
                "raw_transcription": raw_tally(o) if run.series["pipeline"] == "B" else None,
                "unsupported_values": len(u),
                "primary": {
                    "header_f1": primary["header"]["f1"],
                    "line_f1": primary["lines"]["f1"],
                    "document_exact_match_rate": primary["document_exact_match_rate"],
                    "schema_failure_rate": primary["schema_failure_rate"],
                },
            }
        )

    raw_outcomes = [o for o in outcomes if o.raw_status is not None]
    rejections = [n for n in normalisation if n.status == "rejected"]
    b_runs = {r.run_id for r in runs if r.series["pipeline"] == "B"}
    b_documents = [d for d in documents if d.run_id in b_runs]
    formats = list(variants)
    paired: dict[str, Any] = {}
    paired_csv: list[dict[str, Any]] = []
    for comparison in comparisons(formats):
        rows = paired_rows(outcomes, amounts, comparison)
        paired_csv += rows
        by_model: dict[str, Any] = {}
        for model in sorted({r["model"] for r in rows}):
            mine = [r for r in rows if r["model"] == model]
            by_model[model] = {
                "pooled_over_rounds": summarise_pairs(mine),
                "per_round": {
                    str(rnd): summarise_pairs([r for r in mine if r["round"] == rnd])
                    for rnd in sorted({r["round"] for r in mine})
                },
            }
        paired[comparison.name] = by_model

    return {
        "series_dir": series_dir.name,
        "dataset": {
            "root": dataset_root.name,
            "variants": {v.name: v.sha256 for v in variants.values()},
            "base_invoices": len(next(iter(variants.values())).golds),
            "printed_money_values": len(amounts),
        },
        "runs_analysed": len(runs),
        "runs_incomplete": incomplete,  # excluded from every performance figure
        "runs_not_run": not_started,
        "runs_interrupted_and_replaced": replaced,  # no results; see "<id>-rerun"
        "runs": run_rows,
        "monetary_accuracy": {
            _key(k): tally(v)
            for k, v in _group(outcomes, "model", "pipeline", "amount_format").items()
        },
        "monetary_accuracy_per_round": {
            _key(k): tally(v)
            for k, v in _group(outcomes, "model", "pipeline", "amount_format", "round").items()
        },
        "by_range": breakdown(outcomes, "range"),
        "by_field_type": breakdown(outcomes, "field_type"),
        "by_template": breakdown(outcomes, "template"),
        "by_invoice": breakdown(outcomes, "doc_id"),
        "raw_transcription": {
            _key(k): raw_tally(v) for k, v in _group(raw_outcomes, "model", "amount_format").items()
        },
        "normalisation": {  # from every record, independent of line alignment
            "amounts_normalised": len(normalisation),
            "rejected": len(rejections),
            "rejection_rate": len(rejections) / len(normalisation) if normalisation else None,
            "rejected_without_gold_field": sum(n.gold_field_id is None for n in rejections),
            "reasons": dict(sorted(Counter(n.reason or "" for n in rejections).items())),
            "documents": sorted({f"{n.run_id}/{n.doc_id}" for n in rejections}),
            "rejected_documents": sum(d.normalisation_failure for d in b_documents),
            "b_documents": len(b_documents),
        },
        "unsupported_values": {
            _key(k): len(v)
            for k, v in sorted(
                _group_unsupported(unsupported, {r.run_id: _condition(r) for r in runs}).items()
            )
        },
        "paired": paired,
        "consistency": consistency(outcomes),
        "identical_print": identical_print(outcomes, amounts),
        "repeated_values": repeated_values(outcomes),
        "cost_quality": cost_quality(runs, documents, _condition),
        "cost_quality_per_run": cost_quality(runs, documents, lambda r: r.run_id),
        "_outcomes": outcomes,
        "_unsupported": unsupported,
        "_paired_rows": paired_csv,
        "_normalisation": normalisation,
    }


def _group_unsupported(
    rows: Sequence[Unsupported], condition: dict[str, str]
) -> dict[tuple[str], list[Unsupported]]:
    groups: dict[tuple[str], list[Unsupported]] = defaultdict(list)
    for row in rows:
        groups[(condition[row.run_id],)].append(row)
    return groups


# --- outputs --------------------------------------------------------------------------------


def _csv(rows: Sequence[dict[str, Any]], columns: Sequence[str]) -> bytes:
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(columns), lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({c: row.get(c) for c in columns})
    return buffer.getvalue().encode()


ERROR_COLUMNS = (
    "run_id",
    "model",
    "pipeline",
    "amount_format",
    "round",
    "condition",
    "doc_id",
    "template",
    "field_id",
    "field_type",
    "range",
    "gold",
    "printed",
    "status",
    "predicted",
    "raw",
    "raw_status",
    "reason",
)
PAIRED_COLUMNS = (
    "comparison",
    "model",
    "round",
    "doc_id",
    "field_id",
    "field_type",
    "range",
    "template",
    "first",
    "second",
    "first_status",
    "second_status",
    "category",
)


def monetary_error_rows(result: dict[str, Any]) -> list[dict[str, Any]]:
    """Every printed value not extracted correctly, every raw transcription that is not exact,
    and every unsupported value."""
    rows = [
        asdict(o)
        for o in result["_outcomes"]
        if o.status != "correct" or o.raw_status not in (None, "exact")
    ]
    by_run = {r["run_id"]: r for r in result["runs"]}
    for n in result["_normalisation"]:
        if n.status == "rejected" and n.gold_field_id is None:
            rows.append(
                {
                    "run_id": n.run_id,
                    "condition": by_run[n.run_id]["condition"],
                    "round": by_run[n.run_id]["round"],
                    "doc_id": n.doc_id,
                    "field_id": n.field,
                    "field_type": n.field.rsplit(".", 1)[-1],
                    "status": "rejected_unaligned",
                    "raw": n.original if isinstance(n.original, str) else repr(n.original),
                    "reason": n.reason,
                }
            )
    for u in result["_unsupported"]:
        rows.append(
            {
                "run_id": u.run_id,
                "condition": by_run[u.run_id]["condition"],
                "round": by_run[u.run_id]["round"],
                "doc_id": u.doc_id,
                "field_id": u.field,
                "field_type": u.field.rsplit(".", 1)[-1],
                "status": "unsupported",
                "predicted": u.value,
            }
        )
    return rows


def _num(value: float | None) -> str:
    return "-" if value is None else f"{value:.3f}"


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value * 100:.1f}%"


def to_markdown(result: dict[str, Any]) -> str:
    out = [
        "# M2 step 7: amount-formatting experiment (generated)",
        "",
        "Generated by `ledgerlens.evaluation.amount_analysis`; exploratory and descriptive "
        "only (12 base invoices; no significance claims). See `README.md` for interpretation.",
        "",
        f"- Dataset: `{result['dataset']['root']}`, {result['dataset']['base_invoices']} base "
        f"invoices, {result['dataset']['printed_money_values']} printed money values per run.",
        f"- Runs analysed: {result['runs_analysed']}; planned but not run: "
        f"{', '.join(result['runs_not_run']) or 'none'}.",
        "- Interrupted mid-run and replaced by `<id>-rerun`: "
        f"{', '.join(result['runs_interrupted_and_replaced']) or 'none'}.",
        "- Incomplete runs (stopped early; excluded from every performance figure): "
        + (
            "; ".join(
                f"{r['run_id']} ({r['status']}, {r['calls']} calls, {r['cost_usd']} USD)"
                for r in result["runs_incomplete"]
            )
            or "none"
        )
        + ".",
        "",
        "## Monetary accuracy (end to end; pooled over rounds)",
        "",
        "| Model | Pipeline | Format | Correct | Incorrect | Missing | Rejected | Unavailable "
        "| Total | Accuracy |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, t in result["monetary_accuracy"].items():
        model, pipeline, fmt = key.split("|")
        out.append(
            f"| {model} | {pipeline} | {fmt} | {t['correct']} | {t['incorrect']} | "
            f"{t['missing']} | {t['rejected']} | {t['unavailable']} | {t['total']} | "
            f"{_pct(t['accuracy'])} |"
        )
    out += [
        "",
        "## Accuracy by amount range",
        "",
        "| Model | Pipeline | Format | Range | Correct / total | Accuracy |",
        "|---|---|---|---|---|---|",
    ]
    for key, t in result["by_range"].items():
        model, pipeline, fmt, rng = key.split("|")
        out.append(
            f"| {model} | {pipeline} | {fmt} | {rng} | {t['correct']} / {t['total']} | "
            f"{_pct(t['accuracy'])} |"
        )
    out += [
        "",
        "## Paired comparisons (pooled over rounds; second minus first)",
        "",
        "| Comparison | Model | Pairs | Both correct | Both wrong | First wrong, second right "
        "| First right, second wrong | Missing | pp difference | Invoices better / worse / equal |",
        "|---|---|---|---|---|---|---|---|---|---|",
    ]
    for name, by_model in result["paired"].items():
        for model, data in by_model.items():
            s = data["pooled_over_rounds"]
            pp = "-" if s["pp_difference"] is None else f"{s['pp_difference']:+.1f}"
            inv = s["invoices"]
            out.append(
                f"| {name} | {model} | {s['pairs']} | {s['both_correct']} | {s['both_wrong']} | "
                f"{s['first_wrong_second_right']} | {s['first_right_second_wrong']} | "
                f"{s['missing']} | {pp} | {inv['second_better']} / {inv['first_better']} / "
                f"{inv['equal']} |"
            )
    out += [
        "",
        "## Raw transcription (Pipeline B only)",
        "",
        "| Model | Format | Exact | Number exact (prefix differs) | Mismatch | Missing "
        "| Unavailable | Exact rate |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for key, t in result["raw_transcription"].items():
        model, fmt = key.split("|")
        out.append(
            f"| {model} | {fmt} | {t['exact']} | {t['number_exact']} | {t['mismatch']} | "
            f"{t['missing']} | {t['unavailable']} | {_pct(t['exact_rate'])} |"
        )
    n = result["normalisation"]
    out += [
        "",
        "## Normalisation (Pipeline B)",
        "",
        f"- Rejected values: {n['rejected']} of {n['amounts_normalised']} normalised "
        f"({n['rejected_without_gold_field']} on lines not matched to a gold line); "
        "documents with a rejection: "
        f"{n['rejected_documents']}.",
        f"- Reasons: {n['reasons'] or 'none'}.",
        f"- Affected documents: {', '.join(n['documents']) or 'none'}.",
    ]
    out += [
        "",
        "## Consistency across rounds",
        "",
        "Identical = numerically equal across rounds (`7.0` = `7.00`); the two *by string* "
        "columns count exact strings instead.",
        "",
        "| Model | Pipeline | Format | Values | Identical correct | Identical wrong | Varies "
        "| Missing | Identical wrong, by string | Varies, by string | Accuracy per round | Mean "
        "| Min | Max |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, c in result["consistency"].items():
        model, pipeline, fmt = key.split("|")
        rounds = ", ".join(_pct(a) for a in c["accuracy_per_round"])
        out.append(
            f"| {model} | {pipeline} | {fmt} | {c['values']} | {c['identical_correct']} | "
            f"{c['identical_wrong']} | {c['varies']} | {c['missing']} | "
            f"{c['lexical']['identical_wrong']} | {c['lexical']['varies']} | {rounds} | "
            f"{_pct(c['accuracy_mean'])} | {_pct(c['accuracy_min'])} | {_pct(c['accuracy_max'])} |"
        )
    if result["consistency"]:
        counts = list(next(iter(result["consistency"].values()))["wrong_in_rounds"])
        out += [
            "",
            "Rounds in which each value was wrong (values scored in every round):",
            "",
            "| Model | Pipeline | Format | " + " | ".join(f"Wrong in {k}" for k in counts) + " |",
            "|---|---|---|" + "---|" * len(counts),
        ]
        for key, c in result["consistency"].items():
            model, pipeline, fmt = key.split("|")
            cells = " | ".join(str(v) for v in c["wrong_in_rounds"].values())
            out.append(f"| {model} | {pipeline} | {fmt} | {cells} |")
    first, second = IDENTICAL_PAIR
    out += [
        "",
        f"## Values printed identically in the {first} and {second} variants",
        "",
        f"| Model | Pipeline | Round | Values | Correct in {first} | Correct in {second} "
        f"| Right only in {first} | Right only in {second} |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for key, s in result["identical_print"].items():
        model, pipeline, rnd = key.split("|")
        out.append(
            f"| {model} | {pipeline} | {rnd} | {s['values']} | {s[first]['correct']} "
            f"({_pct(s[first]['accuracy'])}) | {s[second]['correct']} "
            f"({_pct(s[second]['accuracy'])}) | {s[f'{first}_only']} | {s[f'{second}_only']} |"
        )
    out += [
        "",
        f"## One wrong value repeated in {REPEATED_VALUE_MIN}+ money fields of an invoice",
        "",
        "| Run | Condition | Round | Invoice | Value | Strings returned | Fields |",
        "|---|---|---|---|---|---|---|",
    ]
    out += [
        f"| {r['run_id']} | {r['model']} {r['condition']} ({r['amount_format']}) | {r['round']} "
        f"| {r['doc_id']} | `{r['value']}` | {', '.join(f'`{f}`' for f in r['forms'])} "
        f"| {r['fields']} |"
        for r in result["repeated_values"]
    ] or ["| none | | | | | | |"]
    out += [
        "",
        "## Cost, latency and failures (per model x condition)",
        "",
        "| Condition | Runs | Invoices | Tokens in / out | Cost confirmed / unconfirmed USD "
        "| Per invoice | Per primary-exact doc | Per fully transcribed doc | P50 / P95 s "
        "| Provider errors | Schema failures | Normalisation failures |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for key, c in result["cost_quality"].items():
        p50 = "-" if c["latency_p50_s"] is None else f"{c['latency_p50_s']:.2f}"
        p95 = "-" if c["latency_p95_s"] is None else f"{c['latency_p95_s']:.2f}"
        out.append(
            f"| {key} | {c['runs']} | {c['attempted']} | {c['input_tokens']} / "
            f"{c['output_tokens']} | {c['cost_confirmed_usd']} / {c['cost_unconfirmed_usd']} | "
            f"{c['cost_per_invoice_usd'] or 'undefined'} | "
            f"{c['cost_per_primary_exact_document_usd'] or 'undefined'} | "
            f"{c['cost_per_fully_transcribed_document_usd'] or 'undefined'} | {p50} / {p95} | "
            f"{c['provider_errors']} | {c['schema_failures']} | {c['normalisation_failures']} |"
        )
    out += [
        "",
        "## Runs",
        "",
        "| # | Run | Status | Served model | Condition | Round | Cost USD | Monetary accuracy "
        "| Unsupported | Header F1 | Line F1 | Doc exact |",
        "|---|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in sorted(result["runs"], key=lambda r: r["position"]):
        p = r["primary"] or {}
        out.append(
            f"| {r['position']} | {r['run_id']} | {r['status']} | "
            f"{', '.join(r['served_models']) or '-'} | {r['condition']} | {r['round']} | "
            f"{r['cost_usd']} | {_pct(r['monetary']['accuracy'])} | {r['unsupported_values']} | "
            f"{_num(p.get('header_f1'))} | {_num(p.get('line_f1'))} | "
            f"{_num(p.get('document_exact_match_rate'))} |"
        )
    out.append("")
    return "\n".join(out)


def write_outputs(result: dict[str, Any], out_dir: Path) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    public = {k: v for k, v in result.items() if not k.startswith("_")}
    (out_dir / "comparison.json").write_bytes(
        (json.dumps(public, indent=2, sort_keys=True) + "\n").encode()
    )
    (out_dir / "comparison.md").write_bytes(to_markdown(result).encode())
    (out_dir / "paired-results.csv").write_bytes(_csv(result["_paired_rows"], PAIRED_COLUMNS))
    (out_dir / "monetary-errors.csv").write_bytes(_csv(monetary_error_rows(result), ERROR_COLUMNS))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.amount_analysis")
    parser.add_argument("--series", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    result = analyse(args.series, args.dataset)
    write_outputs(result, args.out)
    print(f"analysed {result['runs_analysed']} runs; wrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
