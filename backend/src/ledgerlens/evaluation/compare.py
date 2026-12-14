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
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import asdict, dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from ledgerlens.evaluation.diagnostics import (
    Difference,
    DocumentDiagnostics,
    aggregate_diagnostics,
    diagnose,
)
from ledgerlens.evaluation.diagnostics import report_to_dict as diagnostics_to_dict
from ledgerlens.evaluation.harness import load_dataset, load_verified_gold, parse_output
from ledgerlens.evaluation.openai_provider import amount_mode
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
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]
    return {row["doc_id"]: row for row in rows}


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


def load_verified_dataset_gold(dataset: Path, runs: tuple[Run, ...]) -> dict[str, Invoice]:
    """Verify the dataset's files and fingerprint, and that every run used this dataset."""
    loaded = load_dataset(dataset)
    for run in runs:
        recorded = run.manifest["dataset"]["sha256"]
        if recorded != loaded.sha256:
            raise ValueError(
                f"{run.label} was run on dataset {recorded[:12]}, not on {loaded.sha256[:12]}"
            )
    return load_verified_gold(loaded, verify_documents=True)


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


def compare(a: Run, b: Run, gold: dict[str, Invoice]) -> dict[str, Any]:
    """``gold`` must come from ``load_verified_dataset_gold`` for these two runs."""
    if a.label == b.label:
        raise ValueError(f"both runs are labelled {a.label!r}: pass distinct labels")
    diag_a, diag_b = diagnose_run(a, gold), diagnose_run(b, gold)
    return {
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.compare")
    parser.add_argument("run_a", type=Path)
    parser.add_argument("run_b", type=Path)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", nargs=2, metavar=("A", "B"), help="default: the model ids")
    args = parser.parse_args(argv)
    labels = args.labels or (None, None)
    a, b = load_run(args.run_a, labels[0]), load_run(args.run_b, labels[1])
    result = compare(a, b, load_verified_dataset_gold(args.dataset, (a, b)))
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "comparison.json").write_bytes(
        (json.dumps(result, indent=2, sort_keys=True, default=str) + "\n").encode()
    )
    (args.out / "comparison.md").write_bytes(to_markdown(result).encode())
    print(f"wrote {args.out / 'comparison.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
