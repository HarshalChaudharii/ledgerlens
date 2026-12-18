"""Matching detection evaluation (M3 step 6, EVALUATION §5 "Matching and detection").

Scores the deterministic matcher against the frozen scenario expectations of ``dev-matching-v2``
for three sources of the subject invoice, each reported separately and per rule:

- ``clean``: the extraction ground truth (target: exactly 100%);
- one entry per saved M2 run (rules-v2, Luna): end to end on what extraction actually produced.

Integrity and leakage:
1. **Inputs are verified first.** The scenario set must rebuild byte for byte from its specs and
   point at the dataset given. The runs must pass M2's record checks (``compare``).
2. **Only verified worlds may be opened during detection.** The controller supplies invoices
   in memory. The audit rejects every Python file open by path outside the verified world list,
   including reads of other datasets or previous scores. Scoring follows detection.
3. **Nothing is excluded.** A document whose extraction failed (no schema-valid invoice) is
   counted: it is routed to manual review (PRODUCT-SPEC §10), raises no flag, and is scored like
   any other document. Coverage and failures are reported explicitly.

    python -m ledgerlens.evaluation.matching_eval --scenarios DIR --dataset DIR \\
        --run rules-v2=DIR --run luna=DIR --out DIR
"""

import argparse
import json
import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ledgerlens.evaluation.compare import Run, load_run, load_verified_dataset_gold, parsed
from ledgerlens.evaluation.harness import _git_state, _json_file
from ledgerlens.evaluation.leakage import record_opened_files
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import validate_invoice
from ledgerlens.matching.match import detect, route
from ledgerlens.synthetic.dataset import sha256_hex
from ledgerlens.synthetic.scenarios import RULES, check, load_world_file

CLEAN = "clean"
EXTRACTION_FAILED = "extraction_failed"


class LeakageError(Exception):
    """The detection phase opened a file outside its verified inputs."""


@dataclass(frozen=True)
class Outcome:
    """What the system produced for one document from one source (no expectation in it)."""

    document: str
    status: str  # a matching status, or ``extraction_failed``
    route: str
    flags: tuple[str, ...]
    validation: str | None  # §5 outcome of the subject invoice; None when extraction failed


def verify_scenarios(scenarios: Path, dataset: Path) -> dict[str, Any]:
    """The scenario set rebuilds byte for byte and was built from ``dataset``."""
    problems = check(scenarios, dataset)
    if problems:
        raise ValueError(f"scenario set does not rebuild: {problems[:5]}")
    manifest: dict[str, Any] = json.loads((scenarios / "manifest.json").read_text(encoding="utf-8"))
    source = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    if manifest["source_dataset"]["sha256"] != source["dataset_sha256"]:
        raise ValueError("the scenario set was built from another dataset")
    return manifest


def detect_all(
    scenarios: Path, subjects: dict[str, dict[str, Invoice | None]]
) -> tuple[dict[str, dict[str, Outcome]], list[str]]:
    """Detection for every source and document, reading only ``world/`` files. Returns the
    outcomes and every file opened during the phase, for the leakage audit."""
    outcomes: dict[str, dict[str, Outcome]] = {source: {} for source in subjects}
    with record_opened_files() as opened:
        for path in sorted((scenarios / "world").glob("*.json")):
            document, seq, world = load_world_file(path)
            for source, invoices in subjects.items():
                subject = invoices[document]
                if subject is None:
                    outcomes[source][document] = Outcome(
                        document, EXTRACTION_FAILED, "manual_review", (), None
                    )
                    continue
                result = detect(subject, document_id=document, ingest_seq=seq, world=world)
                outcomes[source][document] = Outcome(
                    document,
                    result.status,
                    route(result).route,
                    tuple(sorted(result.flags)),
                    validate_invoice(subject).outcome,
                )
    return outcomes, list(opened)


def audit(opened: list[str], scenarios: Path, documents: list[str]) -> list[str]:
    """Reject paths outside the exact world files for the verified document IDs."""
    world = scenarios.resolve() / "world"
    allowed = {world / f"{doc}.json" for doc in documents}
    return sorted({p for p in opened if Path(p).resolve() not in allowed})


def _ratio(numerator: int, denominator: int) -> str | None:
    return None if denominator == 0 else f"{numerator}/{denominator}"


def _rate(numerator: int, denominator: int) -> float | None:
    return None if denominator == 0 else round(numerator / denominator, 4)


def _differing_fields(gold: Invoice, predicted: Invoice | None) -> list[str] | None:
    if predicted is None:
        return None
    # Keep Decimal values so scale alone does not contradict extraction_identical.
    a, b = gold.model_dump(), predicted.model_dump()
    return sorted(k for k in a if a[k] != b.get(k))


def score_source(
    outcomes: dict[str, Outcome],
    expected: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Per-rule confusion counts, status and route agreement, coverage, and wrong documents."""
    documents = sorted(expected)
    rules = {}
    for rule in RULES:
        counts = {"tp": 0, "fp": 0, "fn": 0, "tn": 0}
        for doc in documents:
            want = expected[doc]["rules"][rule]["flag"]
            got = rule in outcomes[doc].flags
            counts[("t" if got == want else "f") + ("p" if got else "n")] += 1
        tp, fp, fn = counts["tp"], counts["fp"], counts["fn"]
        rules[rule] = {
            **counts,
            "precision": _rate(tp, tp + fp),
            "recall": _rate(tp, tp + fn),
        }
    wrong = [d for d in documents if not _agrees(outcomes[d], expected[d])]
    statuses: dict[str, int] = {}
    for doc in documents:
        statuses[outcomes[doc].status] = statuses.get(outcomes[doc].status, 0) + 1
    failed = [d for d in documents if outcomes[d].status == EXTRACTION_FAILED]
    return {
        "documents": len(documents),
        "extraction_failures": failed,
        "coverage": _ratio(len(documents) - len(failed), len(documents)),
        "statuses": dict(sorted(statuses.items())),
        "status_agreement": _ratio(
            sum(outcomes[d].status == expected[d]["status"] for d in documents), len(documents)
        ),
        "route_agreement": _ratio(
            sum(outcomes[d].route == expected[d]["route"] for d in documents), len(documents)
        ),
        "fully_correct": _ratio(len(documents) - len(wrong), len(documents)),
        "rules": rules,
        "wrong_documents": wrong,
    }


def _agrees(outcome: Outcome, expected: dict[str, Any]) -> bool:
    flags = {r for r, v in expected["rules"].items() if v["flag"]}
    return (outcome.status, outcome.route, set(outcome.flags)) == (
        expected["status"],
        expected["route"],
        flags,
    )


def attribution(
    source: dict[str, Outcome],
    clean: dict[str, Outcome],
    expected: dict[str, dict[str, Any]],
    gold: dict[str, Invoice],
    predicted: dict[str, Invoice | None],
) -> list[dict[str, Any]]:
    """For every end-to-end document that is wrong: is extraction the cause? It is when the
    clean-input outcome for the same document is right and the extraction differs from gold."""
    rows = []
    for doc in sorted(expected):
        if _agrees(source[doc], expected[doc]):
            continue
        fields = _differing_fields(gold[doc], predicted[doc])
        clean_right = _agrees(clean[doc], expected[doc])
        extraction_differs = fields is None or bool(fields)
        rows.append(
            {
                "document": doc,
                "cause": "extraction" if clean_right and extraction_differs else "matching",
                "extraction_failed": fields is None,
                "differing_fields": fields,
                "validation": source[doc].validation,
                "got": {
                    "status": source[doc].status,
                    "route": source[doc].route,
                    "flags": list(source[doc].flags),
                },
                "expected": {
                    "status": expected[doc]["status"],
                    "route": expected[doc]["route"],
                    "flags": sorted(r for r, v in expected[doc]["rules"].items() if v["flag"]),
                },
            }
        )
    return rows


def evaluate(scenarios: Path, dataset: Path, runs: dict[str, Path]) -> dict[str, Any]:
    manifest = verify_scenarios(scenarios, dataset)
    loaded: dict[str, Run] = {label: load_run(path, label) for label, path in runs.items()}
    gold = load_verified_dataset_gold(dataset, tuple(loaded.values()))
    documents = sorted(e["id"] for e in manifest["scenarios"])
    if set(documents) != set(gold):
        raise ValueError("the scenario set and the dataset cover different documents")
    subjects: dict[str, dict[str, Invoice | None]] = {CLEAN: {d: gold[d] for d in documents}}
    for label, run in loaded.items():
        subjects[label] = {d: parsed(run, d) for d in documents}

    outcomes, opened = detect_all(scenarios, subjects)  # the runtime phase
    leaked = audit(opened, scenarios, documents)
    if leaked:
        raise LeakageError(f"detection opened scorer-side or unexpected files: {leaked[:5]}")

    expected = {  # the scorer phase: expectations are read only now
        d: json.loads((scenarios / "expected" / f"{d}.json").read_text(encoding="utf-8"))
        for d in documents
    }
    sources = {source: score_source(outcomes[source], expected) for source in subjects}
    for label in loaded:
        sources[label]["errors"] = attribution(
            outcomes[label], outcomes[CLEAN], expected, gold, subjects[label]
        )
        extraction_exact = sum(subjects[label][d] == gold[d] for d in documents)
        sources[label]["extraction_identical"] = _ratio(extraction_exact, len(documents))
    return {
        "scenario_set": {
            "name": manifest["name"],
            "fingerprint": manifest["fingerprint"],
            "spec_version": manifest["spec_version"],
        },
        "dataset": {"name": dataset.name, "sha256": manifest["source_dataset"]["sha256"]},
        "runs": {
            label: {
                "directory": path.as_posix(),
                "manifest_sha256": sha256_hex((path / "manifest.json").read_bytes()),
                "model": loaded[label].manifest["model"],
                "prompt_version": loaded[label].manifest["prompt_version"],
            }
            for label, path in runs.items()
        },
        "leakage": {"files_opened_during_detection": len(opened), "scorer_side_opened": []},
        "sources": sources,
        "outcomes": {
            source: {d: vars(o) | {"flags": list(o.flags)} for d, o in by_doc.items()}
            for source, by_doc in outcomes.items()
        },
    }


def _cell(value: Any) -> str:
    return "n/a" if value is None else str(value)


def to_markdown(result: dict[str, Any]) -> str:
    sources = result["sources"]
    names = list(sources)
    s = result["scenario_set"]
    out = [
        "# M3 matching detection: clean input and end to end",
        "",
        f"- Scenario set `{s['name']}` (spec version {s['spec_version']}), fingerprint "
        f"`{s['fingerprint']}`.",
        f"- Dataset `{result['dataset']['name']}` `{result['dataset']['sha256']}`.",
        "- Runs: "
        + "; ".join(
            f"`{label}` = `{r['directory']}` (manifest sha256 `{r['manifest_sha256'][:12]}…`)"
            for label, r in result["runs"].items()
        )
        + ".",
        "- Leakage audit: "
        f"{result['leakage']['files_opened_during_detection']} files opened during detection, "
        "none on the scorer side.",
        "- Labels are not scored here (M5). Failed extractions are kept: routed to manual review, "
        "no flags.",
        "",
        "## Overview",
        "",
        "| | " + " | ".join(names) + " |",
        "|---|" + "---|" * len(names),
    ]
    for key, title in (
        ("coverage", "Extraction coverage (schema-valid invoices)"),
        ("extraction_identical", "Extraction identical to ground truth in every field (†)"),
        ("status_agreement", "Status agrees"),
        ("route_agreement", "Route agrees"),
        ("fully_correct", "Status, route and all four flags agree"),
    ):
        out.append(f"| {title} | " + " | ".join(_cell(sources[n].get(key)) for n in names) + " |")
    out.append(
        "| Extraction failures | "
        + " | ".join(", ".join(sources[n]["extraction_failures"]) or "none" for n in names)
        + " |"
    )
    out += [
        "",
        "(†) Every schema field, descriptions and notes included: stricter than M2's scored "
        "fields, so it is not M2's exact-match rate. A difference may not affect matching.",
        "",
        "## Per rule",
        "",
    ]
    for rule in RULES:
        out += [
            f"### `{rule}`",
            "",
            "| Source | TP | FP | FN | TN | Precision | Recall |",
            "|---|---|---|---|---|---|---|",
        ]
        for n in names:
            r = sources[n]["rules"][rule]
            out.append(
                f"| {n} | {r['tp']} | {r['fp']} | {r['fn']} | {r['tn']} | "
                f"{_cell(r['precision'])} | {_cell(r['recall'])} |"
            )
        out.append("")
    out += ["## Statuses", "", "| Source | Counts |", "|---|---|"]
    for n in names:
        counts = ", ".join(f"{k} {v}" for k, v in sources[n]["statuses"].items())
        out.append(f"| {n} | {counts} |")
    out += ["", "## End-to-end errors and their cause", ""]
    for n in names:
        if n == CLEAN:
            continue
        errors = sources[n]["errors"]
        out.append(f"### {n}: {len(errors)} documents wrong")
        out.append("")
        if not errors:
            continue
        out += [
            "| Document | Cause | Extraction differs in | §5 | Got | Expected |",
            "|---|---|---|---|---|---|",
        ]
        for e in errors:
            fields = "failed" if e["extraction_failed"] else ", ".join(e["differing_fields"])
            got, want = e["got"], e["expected"]
            out.append(
                f"| {e['document']} | {e['cause']} | {fields} | {_cell(e['validation'])} | "
                f"{got['status']}, {got['route']}, {', '.join(got['flags']) or '-'} | "
                f"{want['status']}, {want['route']}, {', '.join(want['flags']) or '-'} |"
            )
        out.append("")
    return "\n".join(out).rstrip() + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.matching_eval")
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--dataset", type=Path, required=True)
    parser.add_argument("--run", action="append", default=[], help="LABEL=DIRECTORY")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    runs = {}
    for item in args.run:
        label, _, directory = item.partition("=")
        if not label or not directory or label == CLEAN or label in runs:
            parser.error(f"bad --run {item!r}")
        runs[label] = Path(directory)
    git = _git_state(Path.cwd())  # before any output is written into the working tree
    try:
        result = evaluate(args.scenarios, args.dataset, runs)
    except LeakageError as error:
        print(f"invalid_leakage: {error}", file=sys.stderr)
        return 4
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_bytes(_json_file(result))
    (args.out / "report.md").write_bytes(to_markdown(result).encode())
    run_manifest = {
        "experiment": "m3-matching-detection",
        "scenario_set": result["scenario_set"],
        "dataset": result["dataset"],
        "runs": result["runs"],
        "results_sha256": sha256_hex((args.out / "results.json").read_bytes()),
        "python": platform.python_version(),
        "paid_calls": 0,
        **git,
    }
    (args.out / "manifest.json").write_bytes(_json_file(run_manifest))
    print(to_markdown(result))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
