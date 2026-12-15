"""Side-by-side comparison of two completed extraction runs on the same dataset.

    uv run python -m ledgerlens.evaluation.compare RUN_A RUN_B --dataset DATASET --out DIR

Inputs are the runs' saved outputs (manifest, metrics, predictions, scores) and the dataset.
Before comparing, the dataset is verified: every document and ground-truth file must match its
manifest hash, the hashes must reproduce the dataset fingerprint, and that fingerprint must equal
the one recorded in **both** run manifests. Runs that are not ``completed`` are refused.

Field differences use the primary scorer's line alignment and normalisation (via
``diagnostics.diagnose``), so they agree with the metrics; lines are identified by their gold
index. A run whose prompt returned amounts as printed (Pipeline B) is parsed through the same
deterministic normalisation as in the harness, so a rejected amount is a schema failure here too.
The report also lists which experimental configuration variables differ between the runs.
Writes ``comparison.json`` and ``comparison.md``.

With only RUN_A, writes a single-run report instead (``report.json`` and ``report.md``): the same
metrics, breakdowns and integrity checks, without the paired comparison, and every document that
is not an exact match with all its differences from gold.

The extraction comparison (M2 step 8) adds, from the same saved outputs:

- **monetary accuracy** (primary, end to end): every money value the gold prints (subtotal,
  tax_total, total, and each gold line's unit_price, line_net and line_tax) counts once; it is
  correct only if the prediction has the equal value, on the line the primary scorer aligned to
  it. A schema failure gets none right. A secondary diagnostic restricts the same count to
  schema-valid predictions (conditional monetary accuracy); it never replaces the end-to-end
  figure;
- **paired comparison** of the two runs on the same documents: concordant and discordant
  counts for document exact match and total match, each with an exact two-sided McNemar
  (binomial) p-value, and the same counts for money values *without* a p-value: the values of
  one invoice are correlated (one OCR failure loses all of them), so a test that treats them as
  independent observations would overstate the evidence;
- **validation**: the predicted arithmetic outcome against the generator's expected outcome, and
  *silent corruption*: documents with a wrong money value whose prediction still validates;
- **secondary diagnostics** (never replacing a primary metric), per run and group: *full
  transcription matches* (diagnostics.diagnose: every printed field, every line, nothing
  unsupported) over all documents; *silent primary exact-match errors*: schema-valid documents
  that are not a primary exact match yet validate as ``valid`` (no warning), with every
  schema-valid non-exact document counted by its validation outcome; *validated documents with any
  transcription difference*: documents validating ``valid`` that are not a full transcription
  match, over the documents validating ``valid``; *unsupported line_tax*: aligned lines with a
  predicted line_tax where the gold prints none, over the aligned lines whose gold prints none
  (schema failures have no aligned lines);
- **breakdowns** by the dataset manifest's per-document ``template``, ``quality`` and
  ``amount_format`` (scorer-side metadata, when present), and by ``medium``: digital or scanned,
  derived from the quality. They are descriptive: the groups hold different invoices.

Integrity, checked before anything is written:
- each run's predictions and scores hold every dataset document exactly once: a duplicate,
  missing or unexpected document id is refused;
- every document is re-scored with the primary scorer from the saved prediction; the result must
  equal both its saved ``scores.jsonl`` row and, aggregated, the run's ``metrics.json``;
- the grouping metadata is taken from the hash-verified ground truth; a dataset manifest entry
  that disagrees with it is refused.
"""

import argparse
import json
import math
import sys
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from decimal import Decimal
from functools import partial
from pathlib import Path
from typing import Any, cast

from ledgerlens.evaluation.diagnostics import (
    Difference,
    DocumentDiagnostics,
    aggregate_diagnostics,
    diagnose,
)
from ledgerlens.evaluation.diagnostics import report_to_dict as diagnostics_to_dict
from ledgerlens.evaluation.extraction_metrics import (
    DocumentScore,
    aggregate,
    align_lines,
    score_document,
)
from ledgerlens.evaluation.harness import (
    Dataset,
    load_dataset,
    load_verified_gold,
    parse_output,
    percentile,
    read_verified,
    report_to_dict,
    score_row,
)
from ledgerlens.evaluation.openai_provider import (
    OpenAIProvider,
    amount_mode,
    prompt_sha256,
    schema_sha256,
)
from ledgerlens.evaluation.providers import request_hash
from ledgerlens.extraction.schema import Invoice

# Manifest entries that define an experiment's configuration (dotted paths).
CONFIG_KEYS = (
    "git_commit",
    "git_dirty",
    "dataset.sha256",
    "dataset.split",
    "model.provider",
    "model.model",
    "model.served_models",
    "model.temperature",
    "prompt_version",
    "amount_mode",
    "provider_settings.prompt_sha256",
    "provider_settings.schema_sha256",
    "provider_settings.max_output_tokens",
    "provider_settings.reasoning_effort",
    "provider_settings.detail",
    "pricing_table",
    "budget_usd",
)


@dataclass(frozen=True)
class Run:
    label: str
    manifest: dict[str, Any]
    metrics: dict[str, Any]
    predictions: dict[str, dict[str, Any]]
    scores: dict[str, dict[str, Any]]


def _jsonl(path: Path) -> dict[str, dict[str, Any]]:
    """Rows keyed by document id. A duplicate id is refused, never silently overwritten."""
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    keyed: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["doc_id"] in keyed:
            raise ValueError(f"{path.name}: duplicate document id {row['doc_id']!r}")
        keyed[row["doc_id"]] = row
    return keyed


def check_documents(run: Run, expected: set[str]) -> None:
    """The run's predictions and scores cover exactly the dataset's documents."""
    for name, rows in (("predictions", run.predictions), ("scores", run.scores)):
        missing, unexpected = expected - set(rows), set(rows) - expected
        if missing or unexpected:
            raise ValueError(
                f"{run.label} {name}: missing {sorted(missing)}, unexpected {sorted(unexpected)}"
            )


def load_run(directory: Path, label: str | None = None) -> Run:
    """Load a completed run; its label defaults to the model id."""
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if manifest["status"] != "completed":
        raise ValueError(f"{directory.name}: only completed runs can be compared")
    return Run(
        label=label or manifest["model"]["model"],
        manifest=manifest,
        metrics=json.loads((directory / "metrics.json").read_text(encoding="utf-8")),
        predictions=_jsonl(directory / "predictions.jsonl"),
        scores=_jsonl(directory / "scores.jsonl"),
    )


def _verify_run_records(dataset: Dataset, run: Run) -> None:
    """Check recorded inputs and reconcile totals. No credentials, OCR or network."""
    manifest = run.manifest
    rows = run.predictions

    def require(ok: bool, field: str) -> None:
        if not ok:
            raise ValueError(f"{run.label}: inconsistent {field}")

    require(manifest["documents_attempted"] == len(rows), "document count")
    if "document_order" in manifest:  # absent from the earliest prototype runs
        require(list(rows) == manifest["document_order"], "document order")
    require(
        sum(bool(row["error"]) for row in rows.values()) == manifest["provider_errors"],
        "provider error count",
    )
    for name in ("input", "output"):
        tokens = [row["usage"][f"{name}_tokens"] for row in rows.values()]
        require(all(type(n) is int and n >= 0 for n in tokens), f"{name} usage")
        require(sum(tokens) == manifest["tokens"][name], f"{name} token total")
    costs = [Decimal(row["cost_usd"]) for row in rows.values()]
    require(all(x.is_finite() and x >= 0 for x in costs), "request cost")
    require(sum(costs, Decimal(0)) == Decimal(manifest["cost_usd"]), "cost total")
    reserved = sum(
        (
            Decimal(row["cost_usd"])
            for row in rows.values()
            if row["cost_basis"] == "estimated_upper_bound"
        ),
        Decimal(0),
    )
    require(reserved == Decimal(manifest["cost_unconfirmed_usd"]), "unconfirmed cost")

    version = manifest["prompt_version"]
    provider = manifest["model"]["provider"]
    digest: Callable[[bytes], str]
    if provider == "openai":
        settings = manifest["provider_settings"]
        require(settings["prompt_sha256"] == prompt_sha256(version), "prompt fingerprint")
        require(settings["schema_sha256"] == schema_sha256(version), "schema fingerprint")
        # Only use the pure serializer. No SDK client may be constructed for replay.
        digest = OpenAIProvider(
            client=cast(Any, None),
            model=manifest["model"]["model"],
            prompt_version=version,
            max_output_tokens=settings["max_output_tokens"],
            reasoning_effort=settings["reasoning_effort"],
            detail=settings["detail"],
        ).request_sha256
    elif provider in {"rules", "replay"}:
        digest = partial(request_hash, version)
    else:
        raise ValueError(f"unknown provider: {provider}")
    for doc in dataset.documents:
        row = rows[doc.doc_id]
        if row["error"] is None:
            require(
                row["request_sha256"] == digest(read_verified(doc.path, doc.sha256)),
                f"request hash for {doc.doc_id}",
            )


def load_verified_dataset_gold(dataset: Path, runs: tuple[Run, ...]) -> dict[str, Invoice]:
    """Verify the dataset's files and fingerprint, that every run used this dataset, and that
    each run's records are consistent (request hashes, counts, order, tokens and cost)."""
    loaded = load_dataset(dataset)
    for run in runs:
        recorded = run.manifest["dataset"]["sha256"]
        if recorded != loaded.sha256:
            raise ValueError(
                f"{run.label} was run on dataset {recorded[:12]}, not on {loaded.sha256[:12]}"
            )
    gold = load_verified_gold(loaded, verify_documents=True)
    for run in runs:
        check_documents(run, set(gold))
        _verify_run_records(loaded, run)
    return gold


def _lookup(manifest: dict[str, Any], dotted: str) -> Any:
    value: Any = manifest
    for part in dotted.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def configuration(a: Run, b: Run) -> dict[str, Any]:
    values = {key: [_lookup(a.manifest, key), _lookup(b.manifest, key)] for key in CONFIG_KEYS}
    return {
        "differs": {k: v for k, v in values.items() if v[0] != v[1]},
        "identical": {k: v[0] for k, v in values.items() if v[0] == v[1]},
    }


def parsed(run: Run, doc_id: str) -> Invoice | None:
    """A saved prediction parsed exactly as the harness parsed it for scoring."""
    prediction = run.predictions[doc_id]
    mode = amount_mode(run.manifest["prompt_version"])
    return parse_output(prediction["raw"], prediction.get("error"), mode)


def diagnose_run(run: Run, gold: dict[str, Invoice]) -> list[DocumentDiagnostics]:
    return [diagnose(d, gold[d], parsed(run, d)) for d in sorted(gold)]


def _by_field(documents: list[DocumentDiagnostics]) -> dict[tuple[str, str], Difference]:
    return {(doc.doc_id, diff.field): diff for doc in documents for diff in doc.differences}


def between_runs(
    a: list[DocumentDiagnostics], b: list[DocumentDiagnostics]
) -> list[tuple[str, str, Difference | None, Difference | None]]:
    """Fields where the two predictions differ: one is wrong and the other right, or both are
    wrong in different ways. Keyed by gold-anchored field, so line order does not matter."""
    da, db = _by_field(a), _by_field(b)
    rows = []
    for key in sorted(set(da) | set(db)):
        x, y = da.get(key), db.get(key)
        if x is not None and y is not None and (x.kind, x.predicted) == (y.kind, y.predicted):
            continue  # both wrong in the same way
        rows.append((key[0], key[1], x, y))
    return rows


def _usd_per(cost: Decimal, count: int) -> str | None:
    return str((cost / count).quantize(Decimal("0.000001"))) if count else None


def summary(run: Run, diagnostics: list[DocumentDiagnostics]) -> dict[str, Any]:
    m, manifest = run.metrics, run.manifest
    documents = m["documents"]
    exact = sum(1 for s in run.scores.values() if s["exact_match"])
    cost = Decimal(manifest["cost_usd"])
    kinds = Counter(d.kind for doc in diagnostics for d in doc.differences)
    return {
        "model": manifest["model"]["model"],
        "served_models": manifest["model"]["served_models"],
        "header": {k: m["header"][k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")},
        "lines": {k: m["lines"][k] for k in ("tp", "fp", "fn", "precision", "recall", "f1")},
        "header_by_field_f1": {k: v["f1"] for k, v in m["header_by_field"].items()},
        "line_field_accuracy": {
            k: {"correct": v["correct"], "total": v["total"]}
            for k, v in m["line_field_accuracy"].items()
        },
        "documents": documents,
        "document_exact_match_rate": m["document_exact_match_rate"],
        "documents_exact": exact,
        "total_exact_match_rate": m["total_exact_match_rate"],
        "schema_failure_rate": m["schema_failure_rate"],
        "validation_outcomes": m["validation_outcomes"],
        "secondary_diagnostics": diagnostics_to_dict(aggregate_diagnostics(diagnostics)),
        "differences_by_kind": dict(sorted(kinds.items())),
        "tokens": manifest["tokens"],
        "estimated_tokens": manifest["estimated_tokens"],
        "cost_usd": manifest["cost_usd"],
        "cost_unconfirmed_usd": manifest["cost_unconfirmed_usd"],
        "cost_per_invoice_usd": _usd_per(cost, documents),
        "cost_per_exact_document_usd": _usd_per(cost, exact),
        "latency_s": manifest["latency_s"],
        "provider_errors": manifest["provider_errors"],
    }


# --- extraction comparison (M2 step 8) ------------------------------------------------------

GROUPINGS = ("template", "quality", "amount_format")
# derived from the verified quality: "digital" or "scanned" (clean and degraded scans together)
BREAKDOWNS = (*GROUPINGS, "medium")
MONEY_HEADER = ("subtotal", "tax_total", "total")
MONEY_LINE = ("unit_price", "line_net", "line_tax")


@dataclass(frozen=True)
class DocumentMeta:
    groups: dict[str, str]  # grouping -> value, from the dataset manifest (scorer side)
    expected_validation: str | None  # the generator's expected arithmetic outcome


def load_metadata(dataset: Path) -> dict[str, DocumentMeta]:
    """Per-document scorer-side metadata, from the hash-verified ground truth.

    The manifest's own copies of template/quality/format are not covered by the dataset hash, so
    they are only cross-checked: any disagreement with the ground truth is refused.
    """
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    result = {}
    for entry in manifest["documents"]:
        truth = json.loads(
            read_verified(dataset / entry["ground_truth"], entry["ground_truth_sha256"])
        )
        expected = truth.get("expected", {}).get("validation_outcome")
        groups = {k: str(truth[k]) for k in GROUPINGS if k in truth}
        for key, value in groups.items():
            if key in entry and str(entry[key]) != value:
                raise ValueError(
                    f"{entry['id']}: manifest {key} {entry[key]!r} disagrees with the "
                    f"verified ground truth {value!r}"
                )
        if "quality" in groups:
            groups["medium"] = "digital" if groups["quality"] == "digital" else "scanned"
        result[entry["id"]] = DocumentMeta(groups, expected)
    return result


def money_values(gold: Invoice, predicted: Invoice | None) -> dict[str, bool]:
    """Every printed gold money value -> whether the prediction has it right (gold-anchored)."""
    keys = [name for name in MONEY_HEADER if getattr(gold, name) is not None]
    keys += [
        f"lines[{i}].{name}"
        for i, line in enumerate(gold.lines)
        for name in MONEY_LINE
        if getattr(line, name) is not None
    ]
    correct = dict.fromkeys(keys, False)
    if predicted is None:
        return correct
    for name in MONEY_HEADER:
        if name in correct:
            correct[name] = getattr(gold, name) == getattr(predicted, name)
    for pair in align_lines(gold.lines, predicted.lines):
        g, p = gold.lines[pair.gold], predicted.lines[pair.predicted]
        for name in MONEY_LINE:
            key = f"lines[{pair.gold}].{name}"
            if key in correct:
                correct[key] = getattr(g, name) == getattr(p, name)
    return correct


def line_tax_opportunities(gold: Invoice, predicted: Invoice | None) -> int:
    """Aligned lines (the diagnostics' alignment) whose gold prints no line_tax."""
    if predicted is None:
        return 0
    pairs = align_lines(gold.lines, predicted.lines, prefer_full_transcription=True)
    return sum(gold.lines[pair.gold].line_tax is None for pair in pairs)


@dataclass(frozen=True)
class Scored:
    """One run re-scored from its saved predictions with the primary scorer."""

    scores: dict[str, DocumentScore]
    money: dict[str, dict[str, bool]]
    # secondary diagnostics (diagnostics.diagnose): full transcription, unsupported values
    diagnostics: dict[str, DocumentDiagnostics]
    # aligned lines whose gold prints no line_tax: where an unsupported line_tax is possible
    line_tax_opportunities: dict[str, int]


def rescore(run: Run, gold: dict[str, Invoice]) -> Scored:
    """Re-score; each document must reproduce its saved score row, and the whole the run's own
    ``metrics.json``, exactly."""
    check_documents(run, set(gold))
    scores, money, diagnostics, line_tax_slots = {}, {}, {}, {}
    for doc_id in sorted(gold):
        predicted = parsed(run, doc_id)
        scores[doc_id] = score_document(doc_id, gold[doc_id], predicted)
        money[doc_id] = money_values(gold[doc_id], predicted)
        diagnostics[doc_id] = diagnose(doc_id, gold[doc_id], predicted)
        line_tax_slots[doc_id] = line_tax_opportunities(gold[doc_id], predicted)
        if score_row(scores[doc_id]) != run.scores[doc_id]:
            raise ValueError(f"{run.label}: {doc_id} does not reproduce its saved score")
    recomputed = report_to_dict(aggregate(list(scores.values())))
    if recomputed != run.metrics:
        raise ValueError(f"{run.label}: re-scoring does not reproduce its metrics.json")
    return Scored(scores, money, diagnostics, line_tax_slots)


def _rate(numerator: int, denominator: int) -> float | None:
    return numerator / denominator if denominator else None


def mcnemar_p(only_a: int, only_b: int) -> float | None:
    """Exact two-sided McNemar test (binomial on the discordant pairs); None without any."""
    n = only_a + only_b
    if n == 0:
        return None
    tail = sum(math.comb(n, k) for k in range(min(only_a, only_b) + 1)) / (1 << n)
    return min(1.0, 2 * tail)


def _paired(a: Sequence[bool], b: Sequence[bool], *, test: bool) -> dict[str, Any]:
    """Concordant and discordant counts; the exact McNemar p-value only when ``test`` (that is,
    when the paired observations are independent units: documents, not values within them)."""
    pairs = list(zip(a, b, strict=True))
    only_a = sum(x and not y for x, y in pairs)
    only_b = sum(y and not x for x, y in pairs)
    counts: dict[str, Any] = {
        "n": len(pairs),
        "both_correct": sum(x and y for x, y in pairs),
        "only_a": only_a,
        "only_b": only_b,
        "neither": sum(not x and not y for x, y in pairs),
    }
    if test:
        counts["mcnemar_exact_p"] = mcnemar_p(only_a, only_b)
    return counts


def paired(a: Scored, b: Scored, doc_ids: Sequence[str]) -> dict[str, Any]:
    keys = [(d, k) for d in doc_ids for k in a.money[d]]
    return {
        "document_exact_match": _paired(
            [a.scores[d].exact_match for d in doc_ids],
            [b.scores[d].exact_match for d in doc_ids],
            test=True,
        ),
        "total_match": _paired(
            [a.scores[d].total_match for d in doc_ids],
            [b.scores[d].total_match for d in doc_ids],
            test=True,
        ),
        # values within one invoice are correlated: counts only, no test
        "money_values": _paired(
            [a.money[d][k] for d, k in keys], [b.money[d][k] for d, k in keys], test=False
        ),
    }


def group_summary(
    run: Run, scored: Scored, doc_ids: Sequence[str], meta: dict[str, DocumentMeta]
) -> dict[str, Any]:
    """The primary metrics, monetary accuracy, validation and latency over ``doc_ids``."""
    report = report_to_dict(aggregate([scored.scores[d] for d in doc_ids]))
    money = [v for d in doc_ids for v in scored.money[d].values()]
    # secondary: the same values, restricted to schema-valid predictions (conditional accuracy)
    valid_money = [
        v for d in doc_ids if not scored.scores[d].schema_failure for v in scored.money[d].values()
    ]
    money_wrong = [d for d in doc_ids if not all(scored.money[d].values())]
    silent = [
        d
        for d in money_wrong
        if not scored.scores[d].schema_failure and scored.scores[d].validation_outcome == "valid"
    ]
    with_expected = [d for d in doc_ids if meta.get(d) and meta[d].expected_validation]
    agree = [
        d
        for d in with_expected
        if scored.scores[d].validation_outcome == meta[d].expected_validation
    ]
    latencies = [float(run.predictions[d]["latency_s"]) for d in doc_ids]
    # secondary diagnostics; primary metrics above are unchanged
    valid_docs = [d for d in doc_ids if not scored.scores[d].schema_failure]
    non_exact = [d for d in valid_docs if not scored.scores[d].exact_match]
    silent_exact = [d for d in non_exact if scored.scores[d].validation_outcome == "valid"]
    validated = [d for d in valid_docs if scored.scores[d].validation_outcome == "valid"]
    validated_diff = [d for d in validated if not scored.diagnostics[d].full_transcription_match]
    unsupported_tax = [
        (d, x.field)
        for d in doc_ids
        for x in scored.diagnostics[d].differences
        if x.kind == "unsupported" and x.field.endswith(".line_tax")
    ]
    exact = sum(scored.scores[d].exact_match for d in doc_ids)
    return {
        "documents": len(doc_ids),
        "documents_exact": exact,
        "document_exact_match_rate": report["document_exact_match_rate"],
        "documents_total_match": sum(scored.scores[d].total_match for d in doc_ids),
        "schema_failures": sum(scored.scores[d].schema_failure for d in doc_ids),
        "provider_errors": sum(1 for d in doc_ids if run.predictions[d].get("error")),
        "header_f1": report["header"]["f1"],
        "line_f1": report["lines"]["f1"],
        "money_correct": sum(money),
        "money_total": len(money),
        "money_accuracy": _rate(sum(money), len(money)),
        "money_correct_schema_valid": sum(valid_money),
        "money_total_schema_valid": len(valid_money),
        "money_accuracy_schema_valid": _rate(sum(valid_money), len(valid_money)),
        "validation_outcomes": report["validation_outcomes"],
        "validation_matches_expected": len(agree),
        "validation_expected_known": len(with_expected),
        "documents_with_money_error": len(money_wrong),
        "silent_corruption": len(silent),
        "silent_corruption_documents": silent,
        "latency_s": {"p50": percentile(latencies, 50), "p95": percentile(latencies, 95)},
        "full_transcription_matches": sum(
            scored.diagnostics[d].full_transcription_match for d in doc_ids
        ),
        "non_exact_schema_valid_by_validation": dict(
            sorted(Counter(scored.scores[d].validation_outcome for d in non_exact).items())
        ),
        "silent_exact_errors": len(silent_exact),
        "silent_exact_error_documents": silent_exact,
        "validated_documents": len(validated),
        "validated_with_transcription_difference": len(validated_diff),
        "validated_with_transcription_difference_documents": validated_diff,
        "unsupported_line_tax": len(unsupported_tax),
        "unsupported_line_tax_opportunities": sum(
            scored.line_tax_opportunities[d] for d in doc_ids
        ),
        "unsupported_line_tax_fields": [f"{d} {f}" for d, f in unsupported_tax],
    }


def group_documents(
    doc_ids: Sequence[str], meta: dict[str, DocumentMeta]
) -> dict[str, dict[str, list[str]]]:
    """grouping -> value -> the documents with that value, for every grouping in ``meta``."""
    result = {}
    for grouping in BREAKDOWNS:
        values = sorted({m.groups[grouping] for m in meta.values() if grouping in m.groups})
        result[grouping] = {
            value: [d for d in doc_ids if meta[d].groups.get(grouping) == value] for value in values
        }
    return result


def extraction_comparison(
    a: Run,
    b: Run,
    scored: dict[str, Scored],
    gold: dict[str, Invoice],
    meta: dict[str, DocumentMeta],
) -> dict[str, Any]:
    doc_ids = sorted(gold)
    breakdowns: dict[str, Any] = {
        grouping: {
            value: {
                "documents": ids,
                "runs": {
                    run.label: group_summary(run, scored[run.label], ids, meta) for run in (a, b)
                },
                "paired": paired(scored[a.label], scored[b.label], ids),
            }
            for value, ids in cells.items()
        }
        for grouping, cells in group_documents(doc_ids, meta).items()
    }
    return {
        "overall": {
            run.label: group_summary(run, scored[run.label], doc_ids, meta) for run in (a, b)
        },
        "paired": paired(scored[a.label], scored[b.label], doc_ids),
        "breakdowns": breakdowns,
        "a": a.label,
        "b": b.label,
    }


def compare(
    a: Run, b: Run, gold: dict[str, Invoice], meta: dict[str, DocumentMeta] | None = None
) -> dict[str, Any]:
    """``gold`` must come from ``load_verified_dataset_gold`` for these two runs; ``meta``
    (from ``load_metadata``) adds the extraction comparison."""
    if a.label == b.label:
        raise ValueError(f"both runs are labelled {a.label!r}: pass distinct labels")
    scored = {a.label: rescore(a, gold), b.label: rescore(b, gold)}  # integrity, always
    diag_a, diag_b = diagnose_run(a, gold), diagnose_run(b, gold)
    extra = {} if meta is None else {"extraction": extraction_comparison(a, b, scored, gold, meta)}
    return extra | {
        "dataset": a.manifest["dataset"],
        "configuration": configuration(a, b),
        "runs": {a.label: summary(a, diag_a), b.label: summary(b, diag_b)},
        "per_document": {
            doc_id: {
                run.label: {
                    k: run.scores[doc_id][k]
                    for k in ("exact_match", "total_match", "schema_failure", "validation_outcome")
                }
                | {"lines": run.scores[doc_id]["lines"]}
                for run in (a, b)
            }
            for doc_id in sorted(gold)
        },
        "differences_vs_gold": {
            run.label: [
                {"doc_id": doc.doc_id, **asdict(d)} for doc in diag for d in doc.differences
            ]
            for run, diag in ((a, diag_a), (b, diag_b))
        },
        "differences_between_runs": [
            {
                "doc_id": doc_id,
                "field": field,
                a.label: asdict(x) if x else None,
                b.label: asdict(y) if y else None,
            }
            for doc_id, field, x, y in between_runs(diag_a, diag_b)
        ],
    }


# --- single-run report ----------------------------------------------------------------------

PROVENANCE_KEYS = (*CONFIG_KEYS, "status", "experiment", "config_file", "seed", "started_at")


def report(run: Run, gold: dict[str, Invoice], meta: dict[str, DocumentMeta]) -> dict[str, Any]:
    """Every metric of the extraction comparison for one run, without a second run to pair with.

    ``gold`` must come from ``load_verified_dataset_gold`` for this run. The same integrity checks
    apply: the run is re-scored from its saved predictions and must reproduce every saved score
    row and its ``metrics.json``.
    """
    scored = rescore(run, gold)
    diagnostics = diagnose_run(run, gold)
    doc_ids = sorted(gold)
    differences: dict[str, list[dict[str, Any]]] = {d.doc_id: [] for d in diagnostics}
    for doc in diagnostics:
        differences[doc.doc_id] = [asdict(x) for x in doc.differences]
    return {
        "label": run.label,
        "dataset": run.manifest["dataset"],
        "provenance": {key: _lookup(run.manifest, key) for key in PROVENANCE_KEYS}
        | {
            "provider_settings": run.manifest.get("provider_settings"),
            "leakage_checks": run.manifest["leakage_checks"],
        },
        "reproducibility": {
            "saved_score_rows_reproduced": len(doc_ids),
            "metrics_json_reproduced": True,
        },
        "run": summary(run, diagnostics),
        "overall": group_summary(run, scored, doc_ids, meta),
        "breakdowns": {
            grouping: {
                value: {"documents": ids, "run": group_summary(run, scored, ids, meta)}
                for value, ids in cells.items()
            }
            for grouping, cells in group_documents(doc_ids, meta).items()
        },
        "per_document": {
            d: {
                "groups": meta[d].groups if d in meta else {},
                "expected_validation": meta[d].expected_validation if d in meta else None,
                **{
                    k: run.scores[d][k]
                    for k in ("exact_match", "total_match", "schema_failure", "validation_outcome")
                },
                "lines": run.scores[d]["lines"],
                "money_correct": sum(scored.money[d].values()),
                "money_total": len(scored.money[d]),
                "latency_s": run.predictions[d]["latency_s"],
                "error": run.predictions[d].get("error"),
                "differences": differences[d],
            }
            for d in doc_ids
        },
    }


def _fmt(value: Any) -> str:
    if isinstance(value, float):
        return f"{value:.3f}"
    return "—" if value is None else str(value)


def _prf(counts: dict[str, Any]) -> str:
    return (
        f"{_fmt(counts['precision'])} / {_fmt(counts['recall'])} / {_fmt(counts['f1'])} "
        f"(TP {counts['tp']}, FP {counts['fp']}, FN {counts['fn']})"
    )


Row = tuple[str, Callable[[dict[str, Any]], Any]]

PRIMARY_ROWS: list[Row] = [
    ("Served model", lambda r: ", ".join(r["served_models"])),
    ("Header P / R / F1", lambda r: _prf(r["header"])),
    ("Strict line P / R / F1", lambda r: _prf(r["lines"])),
    (
        "Document exact match",
        lambda r: (
            f"{_fmt(r['document_exact_match_rate'])} ({r['documents_exact']}/{r['documents']})"
        ),
    ),
    ("Total exact match", lambda r: r["total_exact_match_rate"]),
    ("Schema failure rate", lambda r: r["schema_failure_rate"]),
    ("Validation outcomes", lambda r: r["validation_outcomes"]),
    ("Tokens in / out", lambda r: f"{r['tokens']['input']} / {r['tokens']['output']}"),
    (
        "Estimated tokens in / out",
        lambda r: f"{r['estimated_tokens']['input']} / {r['estimated_tokens']['output']}",
    ),
    ("Cost (USD)", lambda r: r["cost_usd"]),
    ("Cost per invoice (USD)", lambda r: r["cost_per_invoice_usd"]),
    ("Cost per exact document (USD)", lambda r: r["cost_per_exact_document_usd"]),
    (
        "Latency P50 / P95 (s)",
        lambda r: f"{r['latency_s']['p50']:.2f} / {r['latency_s']['p95']:.2f}",
    ),
    ("Provider errors", lambda r: r["provider_errors"]),
]


def _unsupported(r: dict[str, Any]) -> str:
    d = r["secondary_diagnostics"]
    return (
        f"{d['unsupported_optional_predictions']} of {d['unsupported_optional_opportunities']} "
        f"opportunities (rate {_fmt(d['unsupported_optional_rate'])})"
    )


def _full_match(r: dict[str, Any]) -> str:
    d = r["secondary_diagnostics"]
    rate = _fmt(d["full_transcription_match_rate"])
    return f"{rate} ({d['full_transcription_matches']}/{r['documents']})"


SECONDARY_ROWS: list[Row] = [
    ("Unsupported optional-field predictions", _unsupported),
    ("Full transcription exact match", _full_match),
    ("Differences vs gold, by kind", lambda r: r["differences_by_kind"] or "none"),
]


def to_markdown(result: dict[str, Any]) -> str:
    (la, a), (lb, b) = result["runs"].items()

    def table(title: str, rows: list[Row]) -> list[str]:
        out = [f"| {title} | {la} | {lb} |", "|---|---|---|"]
        return out + [f"| {name} | {_fmt(f(a))} | {_fmt(f(b))} |" for name, f in rows]

    config = result["configuration"]
    out = ["## Configuration", ""]
    out += [f"- **Differs:** `{k}`: {v[0]} vs {v[1]}" for k, v in config["differs"].items()]
    out += [f"- Identical: {', '.join(f'`{k}`' for k in config['identical'])}", ""]
    out += ["## Primary metrics (EVALUATION §5)", "", *table("Metric", PRIMARY_ROWS), ""]
    out += ["## Secondary diagnostics (reported separately)", ""]
    out += table("Diagnostic", SECONDARY_ROWS)
    out += ["", "## Per-field results", "", f"| Header field F1 | {la} | {lb} |", "|---|---|---|"]
    out += [
        f"| {k} | {_fmt(v)} | {_fmt(b['header_by_field_f1'][k])} |"
        for k, v in a["header_by_field_f1"].items()
    ]
    out += ["", f"| Line field accuracy | {la} | {lb} |", "|---|---|---|"]
    out += [
        f"| {k} | {v['correct']}/{v['total']} | "
        f"{b['line_field_accuracy'][k]['correct']}/{b['line_field_accuracy'][k]['total']} |"
        for k, v in a["line_field_accuracy"].items()
    ]
    if "extraction" in result:
        out += extraction_markdown(result["extraction"], result["differences_vs_gold"])
    out += ["", "## Differences between the runs (scorer-aligned, by gold line index)", ""]
    out += [f"| Document | Field | Gold | {la} | {lb} |", "|---|---|---|---|---|"]
    for row in result["differences_between_runs"]:
        x, y = row[la], row[lb]
        gold = (x or y or {}).get("gold")
        cells = [
            "correct" if d is None else f"{_fmt(d['predicted'])} ({d['kind']})" for d in (x, y)
        ]
        out.append(f"| {row['doc_id']} | {row['field']} | {_fmt(gold)} | {cells[0]} | {cells[1]} |")
    return "\n".join(out) + "\n"


def _pct(numerator: int, denominator: int) -> str:
    return f"{numerator}/{denominator}" + (
        f" ({100 * numerator / denominator:.1f}%)" if denominator else ""
    )


def _paired_line(name: str, p: dict[str, Any], la: str, lb: str) -> str:
    return (
        f"| {name} | {p['n']} | {p['both_correct']} | {p['only_a']} | {p['only_b']} | "
        f"{p['neither']} | {_fmt(p['mcnemar_exact_p']) if 'mcnemar_exact_p' in p else 'n/a'} |"
    )


GROUP_ROWS: list[Row] = [
    ("Documents exact", lambda g: _pct(g["documents_exact"], g["documents"])),
    ("Total correct", lambda g: _pct(g["documents_total_match"], g["documents"])),
    ("Money values correct", lambda g: _pct(g["money_correct"], g["money_total"])),
    (
        "Money correct, schema-valid only (secondary)",
        lambda g: _pct(g["money_correct_schema_valid"], g["money_total_schema_valid"]),
    ),
    ("Header F1 / line F1", lambda g: f"{_fmt(g['header_f1'])} / {_fmt(g['line_f1'])}"),
    ("Schema failures", lambda g: _pct(g["schema_failures"], g["documents"])),
    ("Provider errors", lambda g: g["provider_errors"]),
    (
        "Validation = expected",
        lambda g: _pct(g["validation_matches_expected"], g["validation_expected_known"]),
    ),
    (
        "Silent corruption",
        lambda g: (
            _pct(g["silent_corruption"], g["documents_with_money_error"])
            + " of documents with a money error"
        ),
    ),
    (
        "Latency P50 / P95 (s)",
        lambda g: f"{_fmt(g['latency_s']['p50'])} / {_fmt(g['latency_s']['p95'])}",
    ),
    (
        "Full transcription match (secondary)",
        lambda g: _pct(g["full_transcription_matches"], g["documents"]),
    ),
    (
        "Silent primary exact-match errors (secondary)",
        lambda g: (
            f"{g['silent_exact_errors']} of {g['documents']} documents; schema-valid "
            f"non-exact by validation: {g['non_exact_schema_valid_by_validation'] or 'none'}"
        ),
    ),
    (
        "Validated with any transcription difference (secondary)",
        lambda g: (
            _pct(g["validated_with_transcription_difference"], g["validated_documents"])
            + " of documents validating `valid`"
        ),
    ),
    (
        "Unsupported line_tax (secondary)",
        lambda g: (
            f"{g['unsupported_line_tax']} of {g['unsupported_line_tax_opportunities']} "
            "aligned lines without a printed line tax"
        ),
    ),
]


def extraction_markdown(
    x: dict[str, Any], differences: dict[str, list[dict[str, Any]]]
) -> list[str]:
    la, lb = x["a"], x["b"]
    out = ["", "## Extraction comparison (M2 step 8)", ""]
    out += [f"| Overall | {la} | {lb} |", "|---|---|---|"]
    out += [
        f"| {name} | {_fmt(f(x['overall'][la]))} | {_fmt(f(x['overall'][lb]))} |"
        for name, f in GROUP_ROWS
    ]
    header = f"| Paired ({la} = A, {lb} = B) | n | both | only A | only B | neither | exact p |"
    out += ["", header, "|---|---|---|---|---|---|---|"]
    out += [_paired_line(k, v, la, lb) for k, v in x["paired"].items()]
    out += [
        "",
        "Money values are counted without a test: values within one invoice are correlated.",
    ]
    out += [
        "",
        "Breakdowns are descriptive: each group holds different invoices, so a difference "
        "between groups is not the isolated effect of the grouping variable.",
    ]
    for grouping, cells in x["breakdowns"].items():
        out += ["", f"### By {grouping}", ""]
        names = list(cells)
        out += [
            f"| {grouping} | " + " | ".join(f"{n}: {la} | {n}: {lb}" for n in names) + " |",
            "|---|" + "---|" * (2 * len(names)),
        ]
        for name, f in GROUP_ROWS:
            row = [
                f"{_fmt(f(cells[n]['runs'][la]))} | {_fmt(f(cells[n]['runs'][lb]))}" for n in names
            ]
            out.append(f"| {name} | " + " | ".join(row) + " |")
        out += [
            "",
            "| Paired document exact match | n | both | only A | only B | neither | exact p |",
        ]
        out += ["|---|---|---|---|---|---|---|"]
        out += [_paired_line(n, cells[n]["paired"]["document_exact_match"], la, lb) for n in names]
    out += ["", "### Representative errors (first 5 per run and quality)", ""]
    quality = x["breakdowns"].get("quality", {})
    for label in (la, lb):
        for value, cell in quality.items():
            ids = set(cell["documents"])
            rows = [d for d in differences[label] if d["doc_id"] in ids][:5]
            for d in rows:
                out.append(
                    f"- {label}, {value}: {d['doc_id']} `{d['field']}` gold {_fmt(d['gold'])}, "
                    f"predicted {_fmt(d['predicted'])} ({d['kind']})"
                )
    return out


def report_markdown(r: dict[str, Any]) -> str:
    """The single-run report: provenance, primary metrics, breakdowns, and every failure."""
    run, label = r["run"], r["label"]
    out = [f"# Extraction report: {label}", "", "## Provenance", ""]
    out += [f"- `{k}`: {_fmt(v)}" for k, v in r["provenance"].items() if k != "provider_settings"]
    settings = r["provenance"]["provider_settings"] or {}
    out += [f"- `provider_settings.{k}`: {_fmt(v)}" for k, v in settings.items()]
    rep = r["reproducibility"]
    out += [
        "",
        f"Re-scored from the saved predictions: {rep['saved_score_rows_reproduced']} saved score "
        "rows and `metrics.json` reproduced exactly.",
        "",
        "## Primary metrics (EVALUATION §5)",
        "",
        f"| Metric | {label} |",
        "|---|---|",
    ]
    out += [f"| {name} | {_fmt(f(run))} |" for name, f in PRIMARY_ROWS]
    out += ["", f"| Diagnostic | {label} |", "|---|---|"]
    out += [f"| {name} | {_fmt(f(run))} |" for name, f in SECONDARY_ROWS]
    out += ["", f"| Extraction metric | {label} |", "|---|---|"]
    out += [f"| {name} | {_fmt(f(r['overall']))} |" for name, f in GROUP_ROWS]
    silent = r["overall"]["silent_corruption_documents"]
    out += ["", f"Silently corrupted documents: {', '.join(silent) if silent else 'none'}."]
    out += ["", "| Header field F1 | value |", "|---|---|"]
    out += [f"| {k} | {_fmt(v)} |" for k, v in run["header_by_field_f1"].items()]
    out += ["", "| Line field accuracy | correct / total |", "|---|---|"]
    out += [f"| {k} | {v['correct']}/{v['total']} |" for k, v in run["line_field_accuracy"].items()]
    out += [
        "",
        "## Breakdowns",
        "",
        "Descriptive: each group holds different invoices, so a difference between groups is "
        "not the isolated effect of the grouping variable.",
    ]
    for grouping, cells in r["breakdowns"].items():
        names = list(cells)
        out += ["", f"### By {grouping}", "", f"| {grouping} | " + " | ".join(names) + " |"]
        out.append("|---|" + "---|" * len(names))
        out += [
            f"| {name} | " + " | ".join(_fmt(f(cells[n]["run"])) for n in names) + " |"
            for name, f in GROUP_ROWS
        ]
    failing = {d: x for d, x in r["per_document"].items() if not x["exact_match"]}
    out += ["", f"## Documents that are not an exact match ({len(failing)})", ""]
    out += [
        "| Document | Template | Quality | Format | Schema failure | Validation (expected) "
        "| Money correct | Lines TP/FP/FN |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for d, x in failing.items():
        g, lines = x["groups"], x["lines"]
        out.append(
            f"| {d} | {_fmt(g.get('template'))} | {_fmt(g.get('quality'))} | "
            f"{_fmt(g.get('amount_format'))} | {x['schema_failure']} | "
            f"{_fmt(x['validation_outcome'])} ({_fmt(x['expected_validation'])}) | "
            f"{x['money_correct']}/{x['money_total']} | "
            f"{lines['tp']}/{lines['fp']}/{lines['fn']} |"
        )
    out += ["", "## Every difference from gold (scorer-aligned, by gold line index)", ""]
    out += ["| Document | Field | Gold | Predicted | Kind |", "|---|---|---|---|---|"]
    for d, x in r["per_document"].items():
        out += [
            f"| {d} | {e['field']} | {_fmt(e['gold'])} | {_fmt(e['predicted'])} | {e['kind']} |"
            for e in x["differences"]
        ]
    return "\n".join(out) + "\n"


def _write(out: Path, stem: str, result: dict[str, Any], markdown: str) -> None:
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{stem}.json").write_bytes(
        (json.dumps(result, indent=2, sort_keys=True, default=str) + "\n").encode()
    )
    (out / f"{stem}.md").write_bytes(markdown.encode())
    print(f"wrote {out / f'{stem}.md'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.compare")
    parser.add_argument("run_a", type=Path)
    parser.add_argument(
        "run_b", type=Path, nargs="?", help="omit for a single-run report (report.json/.md)"
    )
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--labels", nargs="+", metavar="LABEL", help="one per run; default: the model ids"
    )
    parser.add_argument(
        "--extraction",
        action="store_true",
        help="add the extraction comparison: monetary accuracy, paired tests, breakdowns",
    )
    args = parser.parse_args(argv)
    runs = [args.run_a] if args.run_b is None else [args.run_a, args.run_b]
    labels = args.labels or [None] * len(runs)
    if len(labels) != len(runs):
        parser.error(f"--labels needs {len(runs)} value(s), one per run")
    loaded = [load_run(path, label) for path, label in zip(runs, labels, strict=True)]
    gold = load_verified_dataset_gold(args.dataset, tuple(loaded))
    if len(loaded) == 1:  # the single-run report always includes the extraction metrics
        result = report(loaded[0], gold, load_metadata(args.dataset))
        _write(args.out, "report", result, report_markdown(result))
        return 0
    meta = load_metadata(args.dataset) if args.extraction else None
    result = compare(loaded[0], loaded[1], gold, meta)
    _write(args.out, "comparison", result, to_markdown(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
