"""Side-by-side comparison of two completed extraction runs on the same dataset.

    uv run python -m ledgerlens.evaluation.compare RUN_A RUN_B --dataset DATASET --out DIR

Reads only the runs' own outputs (manifest, metrics, predictions, scores) plus the dataset's
ground truth, and writes ``comparison.json`` and ``comparison.md``. It refuses runs that are not
``completed`` or that were made on different datasets. Money is compared as Decimal, so "0" and
"0.00" are the same value (as in the scorer).
"""

import argparse
import json
import sys
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

HEADER_AMOUNTS = ("subtotal", "tax_total", "total")
HEADER_TEXT = ("invoice_number", "invoice_date", "supplier_name", "supplier_tax_id", "po_ref")
LINE_FIELDS = ("item_code", "description", "qty", "unit_price", "tax_rate", "line_net", "line_tax")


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


def _same(a: Any, b: Any) -> bool:
    """Equal as values: Decimal for numbers and amounts, exact otherwise; None only equals None."""
    if a is None or b is None:
        return a is b
    try:
        return Decimal(str(a)) == Decimal(str(b))
    except InvalidOperation:
        return bool(a == b)


def _fields(invoice: dict[str, Any] | None) -> dict[str, Any]:
    """Flatten an invoice to field paths; lines are compared by printed position."""
    if not isinstance(invoice, dict):
        return {}
    flat = {name: invoice.get(name) for name in (*HEADER_TEXT, *HEADER_AMOUNTS)}
    for index, line in enumerate(invoice.get("lines") or []):
        for name in LINE_FIELDS:
            flat[f"lines[{index}].{name}"] = line.get(name) if isinstance(line, dict) else None
    return flat


def field_differences(gold: dict[str, dict[str, Any]], a: Run, b: Run) -> list[dict[str, Any]]:
    """Every field where gold, A and B are not all equal (by printed line position)."""
    rows = []
    for doc_id in sorted(gold):
        g = _fields(gold[doc_id])
        pa = _fields(a.predictions[doc_id]["raw"])
        pb = _fields(b.predictions[doc_id]["raw"])
        for path in sorted(set(g) | set(pa) | set(pb), key=lambda p: (p.count("["), p)):
            values = (g.get(path), pa.get(path), pb.get(path))
            if not (_same(values[0], values[1]) and _same(values[0], values[2])):
                rows.append(
                    {
                        "doc_id": doc_id,
                        "field": path,
                        "gold": values[0],
                        a.label: values[1],
                        b.label: values[2],
                        f"{a.label}_correct": _same(values[0], values[1]),
                        f"{b.label}_correct": _same(values[0], values[2]),
                    }
                )
    return rows


def _usd_per(cost: Decimal, count: int) -> str | None:
    return str((cost / count).quantize(Decimal("0.000001"))) if count else None


def summary(run: Run) -> dict[str, Any]:
    m, manifest = run.metrics, run.manifest
    documents = m["documents"]
    exact = sum(1 for s in run.scores.values() if s["exact_match"])
    cost = Decimal(manifest["cost_usd"])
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
        "document_exact_match_rate": m["document_exact_match_rate"],
        "documents": documents,
        "documents_exact": exact,
        "total_exact_match_rate": m["total_exact_match_rate"],
        "schema_failure_rate": m["schema_failure_rate"],
        "validation_outcomes": m["validation_outcomes"],
        "tokens": manifest["tokens"],
        "estimated_tokens": manifest["estimated_tokens"],
        "cost_usd": manifest["cost_usd"],
        "cost_unconfirmed_usd": manifest["cost_unconfirmed_usd"],
        "cost_per_invoice_usd": _usd_per(cost, documents),
        "cost_per_exact_document_usd": _usd_per(cost, exact),
        "latency_s": manifest["latency_s"],
        "provider_errors": manifest["provider_errors"],
    }


def compare(a: Run, b: Run, gold: dict[str, dict[str, Any]]) -> dict[str, Any]:
    if a.label == b.label:
        raise ValueError(f"both runs are labelled {a.label!r}: pass distinct labels")
    if a.manifest["dataset"]["sha256"] != b.manifest["dataset"]["sha256"]:
        raise ValueError("the runs were made on different datasets")
    differences = field_differences(gold, a, b)
    between = [d for d in differences if not _same(d[a.label], d[b.label])]
    return {
        "dataset": a.manifest["dataset"],
        "controlled": {
            key: [a.manifest.get(key), b.manifest.get(key)]
            for key in ("git_commit", "git_dirty", "prompt_version", "pricing_table")
        }
        | {
            "provider_settings": [
                a.manifest.get("provider_settings"),
                b.manifest.get("provider_settings"),
            ]
        },
        "runs": {a.label: summary(a), b.label: summary(b)},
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
        "field_differences_vs_gold": differences,
        "prediction_differences_between_models": len(between),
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


def to_markdown(result: dict[str, Any]) -> str:
    (la, a), (lb, b) = result["runs"].items()
    metrics: list[tuple[str, Callable[[dict[str, Any]], Any]]] = [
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
    rows = [(name, value(a), value(b)) for name, value in metrics]
    out = [f"| Metric | {la} | {lb} |", "|---|---|---|"]
    out += [f"| {name} | {_fmt(x)} | {_fmt(y)} |" for name, x, y in rows]
    out += ["", f"| Header field F1 | {la} | {lb} |", "|---|---|---|"]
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
    out += ["", f"| Document | Field | Gold | {la} | {lb} |", "|---|---|---|---|---|"]
    for d in result["field_differences_vs_gold"]:
        marks = ["" if d[f"{label}_correct"] else " ✗" for label in (la, lb)]
        out.append(
            f"| {d['doc_id']} | {d['field']} | {_fmt(d['gold'])} | "
            f"{_fmt(d[la])}{marks[0]} | {_fmt(d[lb])}{marks[1]} |"
        )
    return "\n".join(out) + "\n"


def load_gold(dataset: Path) -> dict[str, dict[str, Any]]:
    """Scorer-side only: the printed ``invoice`` part of the ground truth."""
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    return {
        e["id"]: json.loads((dataset / e["ground_truth"]).read_text(encoding="utf-8"))["invoice"]
        for e in manifest["documents"]
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.compare")
    parser.add_argument("run_a", type=Path)
    parser.add_argument("run_b", type=Path)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--labels", nargs=2, metavar=("A", "B"), help="default: the model ids")
    args = parser.parse_args(argv)
    labels = args.labels or (None, None)
    result = compare(
        load_run(args.run_a, labels[0]), load_run(args.run_b, labels[1]), load_gold(args.dataset)
    )
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "comparison.json").write_bytes(
        (json.dumps(result, indent=2, sort_keys=True, default=str) + "\n").encode()
    )
    (args.out / "comparison.md").write_bytes(to_markdown(result).encode())
    print(f"wrote {args.out / 'comparison.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
