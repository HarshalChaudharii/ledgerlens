"""Extraction comparison (M2 step 8): monetary accuracy, paired tests, descriptive breakdowns."""

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation.compare import (
    compare,
    load_metadata,
    load_run,
    load_verified_dataset_gold,
    main,
    mcnemar_p,
    money_values,
    report,
)
from ledgerlens.evaluation.harness import RunConfig, execute
from ledgerlens.evaluation.providers import ReplayProvider, RulesBaselineProvider
from ledgerlens.extraction.schema import Invoice

REPO = Path(__file__).resolve().parents[3]
TUNING = REPO / "evaluations" / "datasets" / "synthetic-invoices" / "tuning-extraction-v1"


def _pricing(tmp_path: Path) -> None:
    (tmp_path / "pricing.toml").write_text(
        'version = "t"\n'
        '[models.rules-baseline]\ninput_usd_per_mtok = "0"\noutput_usd_per_mtok = "0"\n'
        '[models.replay]\ninput_usd_per_mtok = "0"\noutput_usd_per_mtok = "0"\n',
        encoding="utf-8",
    )


def _gold_responses() -> dict[str, Any]:
    manifest = json.loads((TUNING / "manifest.json").read_text("utf-8"))
    responses = {}
    for entry in manifest["documents"]:
        truth = json.loads((TUNING / entry["ground_truth"]).read_text("utf-8"))
        responses[entry["document_sha256"]] = truth["invoice"]
    return responses


def _run(tmp_path: Path, name: str, provider: Any) -> Path:
    _pricing(tmp_path)
    config = RunConfig(
        experiment=name,
        dataset=TUNING.as_posix(),
        split="tuning",
        provider="rules" if isinstance(provider, RulesBaselineProvider) else "replay",
        model=provider.model,
        prompt_version=provider.prompt_version,
        budget_usd="0",
        pricing="pricing.toml",
    )
    return execute(
        config, tmp_path, config_file=f"{name}.toml", provider=provider, run_dir=tmp_path / name
    )


@pytest.fixture(scope="module")
def runs(tmp_path_factory: pytest.TempPathFactory) -> tuple[Path, Path]:
    tmp_path = tmp_path_factory.mktemp("runs")
    rules = _run(tmp_path, "rules", RulesBaselineProvider())
    perfect = _run(tmp_path, "gold", ReplayProvider(_gold_responses()))
    return rules, perfect


def test_mcnemar_exact_p() -> None:
    assert mcnemar_p(0, 0) is None
    assert mcnemar_p(0, 5) == pytest.approx(2 / 32)
    assert mcnemar_p(3, 3) == 1.0
    assert mcnemar_p(1, 9) == pytest.approx(2 * 11 / 1024)


def test_money_values_are_gold_anchored() -> None:
    gold = Invoice.model_validate(
        {
            "invoice_number": "A-1",
            "invoice_date": "2026-01-05",
            "supplier_name": "S",
            "po_ref": "PO-1",
            "lines": [
                {
                    "item_code": "X",
                    "description": "x",
                    "qty": 2,
                    "unit_price": "10.00",
                    "tax_rate": "0.18",
                    "line_net": "20.00",
                },
                {
                    "item_code": "Y",
                    "description": "y",
                    "qty": 1,
                    "unit_price": "5.00",
                    "tax_rate": "0",
                    "line_net": "5.00",
                    "line_tax": "0.00",
                },
            ],
            "subtotal": "25.00",
            "tax_total": "3.60",
            "total": "28.60",
        }
    )
    swapped = gold.model_copy(
        update={
            "lines": [gold.lines[1], gold.lines[0].model_copy(update={"unit_price": "11.00"})],
            "total": "28.61",
        }
    )
    assert money_values(gold, None) == dict.fromkeys(
        [
            "subtotal",
            "tax_total",
            "total",
            "lines[0].unit_price",
            "lines[0].line_net",
            "lines[1].unit_price",
            "lines[1].line_net",
            "lines[1].line_tax",
        ],
        False,
    )
    result = money_values(gold, swapped)  # lines are matched by code, not by position
    assert [k for k, ok in result.items() if not ok] == ["total", "lines[0].unit_price"]
    assert len(result) == 8


def test_extraction_comparison_on_the_tuning_set(runs: tuple[Path, Path]) -> None:
    rules_dir, gold_dir = runs
    a, b = load_run(rules_dir, "rules-v1"), load_run(gold_dir, "gold")
    gold = load_verified_dataset_gold(TUNING, (a, b))
    x = compare(a, b, gold, load_metadata(TUNING))["extraction"]

    perfect = x["overall"]["gold"]
    assert perfect["documents_exact"] == perfect["documents"] == 16
    assert perfect["money_correct"] == perfect["money_total"] == 207  # datasheet count
    assert perfect["validation_matches_expected"] == perfect["validation_expected_known"] == 16
    assert perfect["silent_corruption"] == 0

    rules = x["overall"]["rules-v1"]
    by_quality = x["breakdowns"]["quality"]
    assert set(by_quality) == {"digital", "clean_scan", "degraded_scan"}
    for scan in ("clean_scan", "degraded_scan"):  # v1 has no OCR: every scan fails the schema
        cell = by_quality[scan]
        assert len(cell["documents"]) == 4
        assert cell["runs"]["rules-v1"]["schema_failures"] == 4
        assert cell["runs"]["rules-v1"]["money_correct"] == 0
    assert rules["schema_failures"] >= 8
    assert set(x["breakdowns"]["template"]) == {"T1", "T2", "T3", "T4"}
    assert set(x["breakdowns"]["amount_format"]) == {"indian", "western"}
    assert sum(len(c["documents"]) for c in x["breakdowns"]["template"].values()) == 16

    pairs = x["paired"]["document_exact_match"]
    assert pairs["n"] == 16 and pairs["only_a"] == 0
    assert pairs["both_correct"] + pairs["only_b"] == 16
    assert pairs["mcnemar_exact_p"] == mcnemar_p(0, pairs["only_b"])
    money = x["paired"]["money_values"]
    assert money["n"] == 207 and money["only_a"] == 0
    # values within an invoice are correlated: counts only, never a pooled test
    assert "mcnemar_exact_p" not in money
    assert "mcnemar_exact_p" in x["paired"]["total_match"]


def test_comparison_refuses_runs_whose_metrics_do_not_reproduce(
    runs: tuple[Path, Path], tmp_path: Path
) -> None:
    rules_dir, gold_dir = runs
    a, b = load_run(rules_dir, "rules-v1"), load_run(gold_dir, "gold")
    gold = load_verified_dataset_gold(TUNING, (a, b))
    tampered = a.__class__(
        a.label, a.manifest, {**a.metrics, "schema_failure_rate": 0.0}, a.predictions, a.scores
    )
    with pytest.raises(ValueError, match="does not reproduce"):
        compare(tampered, b, gold, load_metadata(TUNING))


def _copy_run(source: Path, target: Path) -> Path:
    import shutil

    shutil.copytree(source, target)
    return target


def _rewrite(path: Path, edit: Any) -> None:
    rows = [json.loads(line) for line in path.read_text("utf-8").splitlines() if line]
    rows = edit(rows)
    path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")


@pytest.mark.parametrize(
    ("file", "edit", "message"),
    [
        ("predictions.jsonl", lambda rows: [*rows, rows[0]], "duplicate document id"),
        ("scores.jsonl", lambda rows: [*rows, rows[3]], "duplicate document id"),
        ("predictions.jsonl", lambda rows: rows[1:], "missing"),
        ("scores.jsonl", lambda rows: rows[:-1], "missing"),
        (
            "predictions.jsonl",
            lambda rows: [*rows, {**rows[0], "doc_id": "doc-9999"}],
            "unexpected",
        ),
    ],
)
def test_comparison_refuses_duplicate_missing_or_unexpected_documents(
    runs: tuple[Path, Path], tmp_path: Path, file: str, edit: Any, message: str
) -> None:
    rules_dir, gold_dir = runs
    copy = _copy_run(rules_dir, tmp_path / "copy")
    _rewrite(copy / file, edit)
    with pytest.raises(ValueError, match=message):
        a, b = load_run(copy, "rules-v1"), load_run(gold_dir, "gold")
        compare(a, b, load_verified_dataset_gold(TUNING, (a, b)), load_metadata(TUNING))


def test_comparison_refuses_a_saved_score_that_does_not_reproduce(
    runs: tuple[Path, Path], tmp_path: Path
) -> None:
    rules_dir, gold_dir = runs
    copy = _copy_run(rules_dir, tmp_path / "copy")

    def flip(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        # flip one document's saved verdict; metrics.json is left untouched and still matches
        failed = next(r for r in rows if not r["exact_match"])
        return [{**r, "validation_outcome": "valid"} if r is failed else r for r in rows]

    _rewrite(copy / "scores.jsonl", flip)
    a, b = load_run(copy, "rules-v1"), load_run(gold_dir, "gold")
    with pytest.raises(ValueError, match="does not reproduce its saved score"):
        compare(a, b, load_verified_dataset_gold(TUNING, (a, b)))


def test_grouping_metadata_must_agree_with_the_verified_ground_truth(tmp_path: Path) -> None:
    import shutil

    dataset = tmp_path / "tuning"
    shutil.copytree(TUNING, dataset)
    manifest = json.loads((dataset / "manifest.json").read_text("utf-8"))
    assert load_metadata(dataset)["doc-0001"].groups["quality"] == "degraded_scan"
    manifest["documents"][0]["quality"] = "digital"  # the manifest is not hash-covered
    (dataset / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match="disagrees with the verified ground truth"):
        load_metadata(dataset)


def test_cli_writes_the_extraction_section(runs: tuple[Path, Path], tmp_path: Path) -> None:
    rules_dir, gold_dir = runs
    out = tmp_path / "cmp"
    args = [str(rules_dir), str(gold_dir), "--dataset", str(TUNING), "--out", str(out)]
    assert main([*args, "--labels", "rules-v1", "gold", "--extraction"]) == 0
    markdown = (out / "comparison.md").read_text("utf-8")
    assert "## Extraction comparison (M2 step 8)" in markdown
    assert "### By quality" in markdown and "descriptive" in markdown
    first = hashlib.sha256((out / "comparison.json").read_bytes()).hexdigest()
    assert main([*args, "--labels", "rules-v1", "gold", "--extraction"]) == 0
    assert hashlib.sha256((out / "comparison.json").read_bytes()).hexdigest() == first


# --- single-run report ----------------------------------------------------------------------


def test_single_run_report_matches_the_two_run_comparison(runs: tuple[Path, Path]) -> None:
    rules_dir, gold_dir = runs
    a, b = load_run(rules_dir, "rules-v1"), load_run(gold_dir, "gold")
    gold = load_verified_dataset_gold(TUNING, (a, b))
    meta = load_metadata(TUNING)
    pair = compare(a, b, gold, meta)
    single = report(a, gold, meta)

    assert single["overall"] == pair["extraction"]["overall"]["rules-v1"]
    assert single["run"] == pair["runs"]["rules-v1"]
    for grouping, cells in pair["extraction"]["breakdowns"].items():
        for value, cell in cells.items():
            assert single["breakdowns"][grouping][value]["run"] == cell["runs"]["rules-v1"]
    assert single["provenance"]["prompt_version"] == a.manifest["prompt_version"]
    assert single["provenance"]["leakage_checks"] == a.manifest["leakage_checks"]
    assert single["reproducibility"]["saved_score_rows_reproduced"] == 16

    docs = single["per_document"]
    assert len(docs) == 16
    assert docs["doc-0001"]["groups"]["quality"] == "degraded_scan"
    failing = [d for d, x in docs.items() if not x["exact_match"]]
    assert failing and all(docs[d]["differences"] for d in failing)
    assert sum(x["money_total"] for x in docs.values()) == 207
    assert sum(x["money_correct"] for x in docs.values()) == single["overall"]["money_correct"]
    every = len(pair["differences_vs_gold"]["rules-v1"])
    assert sum(len(x["differences"]) for x in docs.values()) == every

    perfect = report(b, gold, meta)
    assert all(x["exact_match"] and not x["differences"] for x in perfect["per_document"].values())


def test_conditional_money_accuracy_excludes_schema_failures(runs: tuple[Path, Path]) -> None:
    rules_dir, gold_dir = runs
    a, b = load_run(rules_dir, "rules-v1"), load_run(gold_dir, "gold")
    gold = load_verified_dataset_gold(TUNING, (a, b))
    meta = load_metadata(TUNING)
    for run in (a, b):
        r = report(run, gold, meta)
        docs = r["per_document"].values()
        valid = [x for x in docs if not x["schema_failure"]]
        overall = r["overall"]
        # the primary end-to-end figure is unchanged: every printed value counts
        assert overall["money_total"] == 207
        assert overall["money_total_schema_valid"] == sum(x["money_total"] for x in valid)
        assert overall["money_correct_schema_valid"] == sum(x["money_correct"] for x in valid)
        # a schema failure gets no value right, so excluding it loses no correct value
        assert overall["money_correct_schema_valid"] == overall["money_correct"]
    assert report(a, gold, meta)["overall"]["money_total_schema_valid"] < 207


DEV_RULES = REPO / "evaluations" / "results" / "2026-12-15-m2-08-rules-dev"
DEV = REPO / "evaluations" / "datasets" / "synthetic-invoices" / "dev-extraction-v1"


def test_committed_rules_dev_run_conditional_money_accuracy() -> None:
    run = load_run(DEV_RULES / "run", "rules-v2")
    r = report(run, load_verified_dataset_gold(DEV, (run,)), load_metadata(DEV))
    overall = r["overall"]
    assert (overall["money_correct"], overall["money_total"]) == (554, 594)
    assert (overall["money_correct_schema_valid"], overall["money_total_schema_valid"]) == (
        554,
        558,
    )


DEV_LUNA = REPO / "evaluations" / "results" / "2026-12-15-m2-08-luna-vs-rules-dev" / "luna-run"


def test_secondary_diagnostics_on_the_committed_development_runs() -> None:
    a, b = load_run(DEV_RULES / "run", "rules-ocr"), load_run(DEV_LUNA, "luna-b")
    x = compare(a, b, load_verified_dataset_gold(DEV, (a, b)), load_metadata(DEV))["extraction"]
    rules, luna = x["overall"]["rules-ocr"], x["overall"]["luna-b"]
    # primary metrics are unchanged
    assert (rules["documents_exact"], luna["documents_exact"]) == (45, 49)
    assert (rules["money_correct"], luna["money_correct"]) == (554, 594)
    # full transcription, overall and by medium, derived from the saved predictions
    assert (rules["full_transcription_matches"], luna["full_transcription_matches"]) == (21, 46)
    medium = x["breakdowns"]["medium"]
    full = {
        (m, label): (cell["runs"][label]["full_transcription_matches"], len(cell["documents"]))
        for m, cell in medium.items()
        for label in ("rules-ocr", "luna-b")
    }
    assert full == {
        ("digital", "rules-ocr"): (16, 30),
        ("digital", "luna-b"): (28, 30),
        ("scanned", "rules-ocr"): (5, 20),
        ("scanned", "luna-b"): (18, 20),
    }
    assert medium["scanned"]["runs"]["luna-b"]["documents_exact"] == 20
    # silent primary exact-match errors: schema-valid, not exact, yet `valid`
    assert rules["silent_exact_errors"] == 0
    assert rules["non_exact_schema_valid_by_validation"] == {"invalid": 2}
    assert luna["silent_exact_error_documents"] == ["doc-0004"]
    assert luna["non_exact_schema_valid_by_validation"] == {"valid": 1}
    # validated (`valid`) documents with any transcription difference
    assert (rules["validated_with_transcription_difference"], rules["validated_documents"]) == (
        23,
        43,
    )
    assert luna["validated_with_transcription_difference_documents"] == [
        "doc-0004",
        "doc-0024",
        "doc-0034",
        "doc-0044",
    ]
    # unsupported line_tax over aligned lines whose gold prints none
    assert (rules["unsupported_line_tax"], rules["unsupported_line_tax_opportunities"]) == (0, 83)
    assert (luna["unsupported_line_tax"], luna["unsupported_line_tax_opportunities"]) == (3, 84)


def test_a_perfect_run_has_no_secondary_errors(runs: tuple[Path, Path]) -> None:
    run = load_run(runs[1], "gold")
    overall = report(run, load_verified_dataset_gold(TUNING, (run,)), load_metadata(TUNING))[
        "overall"
    ]
    assert overall["full_transcription_matches"] == overall["documents"] == 16
    assert overall["silent_exact_errors"] == overall["unsupported_line_tax"] == 0
    assert overall["validated_with_transcription_difference"] == 0
    assert overall["validated_documents"] == overall["validation_outcomes"].get("valid")


def test_single_run_report_refuses_a_saved_score_that_does_not_reproduce(
    runs: tuple[Path, Path], tmp_path: Path
) -> None:
    copy = _copy_run(runs[0], tmp_path / "copy")
    _rewrite(copy / "scores.jsonl", lambda rows: [{**rows[0], "exact_match": True}, *rows[1:]])
    run = load_run(copy, "rules-v1")
    gold = load_verified_dataset_gold(TUNING, (run,))
    with pytest.raises(ValueError, match="does not reproduce"):
        report(run, gold, load_metadata(TUNING))


def test_cli_writes_a_single_run_report(runs: tuple[Path, Path], tmp_path: Path) -> None:
    out = tmp_path / "report"
    args = [str(runs[0]), "--dataset", str(TUNING), "--out", str(out), "--labels", "rules-v1"]
    assert main(args) == 0
    assert not (out / "comparison.json").exists()
    markdown = (out / "report.md").read_text("utf-8")
    assert "# Extraction report: rules-v1" in markdown
    assert "### By quality" in markdown and "Documents that are not an exact match" in markdown
    assert "Every difference from gold" in markdown
    first = hashlib.sha256((out / "report.json").read_bytes()).hexdigest()
    assert main(args) == 0
    assert hashlib.sha256((out / "report.json").read_bytes()).hexdigest() == first


def test_cli_needs_one_label_per_run(runs: tuple[Path, Path], tmp_path: Path) -> None:
    args = [str(runs[0]), "--dataset", str(TUNING), "--out", str(tmp_path / "x")]
    with pytest.raises(SystemExit):
        main([*args, "--labels", "a", "b"])
    with pytest.raises(SystemExit):
        main([str(runs[0]), str(runs[1]), *args[1:], "--labels", "a"])


# --- step-8 configurations ------------------------------------------------------------------

CONFIGS = REPO / "evaluations" / "configs"
LUNA_B = {
    "provider": "openai",
    "model": "gpt-6-luna",
    "prompt_version": "openai-extract-raw-v1",
    "max_output_tokens": 4000,
    "reasoning_effort": "none",
    "detail": "high",
}


def test_the_provisional_default_is_luna_pipeline_b_and_step_8_uses_it() -> None:
    from ledgerlens.evaluation.harness import load_config

    default = load_config(CONFIGS / "extraction-default.toml").model_dump()
    luna = load_config(CONFIGS / "m2-08-luna-dev.toml").model_dump()
    assert {k: default[k] for k in LUNA_B} == LUNA_B
    assert {k: luna[k] for k in LUNA_B} == LUNA_B
    rules_dev = load_config(CONFIGS / "m2-08-rules-dev.toml")
    rules_tuning = load_config(CONFIGS / "m2-08-rules-tuning.toml")
    assert luna["dataset"] == rules_dev.dataset  # both approaches on the same documents
    assert (rules_dev.model, rules_dev.prompt_version) == ("rules-ocr-baseline", "rules-v2")
    assert (rules_tuning.model, rules_tuning.prompt_version) == ("rules-ocr-baseline", "rules-v2")
    assert "tuning-extraction-v1" in rules_tuning.dataset


def test_the_step_8_luna_cap_covers_its_upper_bound() -> None:
    from decimal import Decimal

    from ledgerlens.evaluation.budget import cost_usd, load_pricing
    from ledgerlens.evaluation.harness import load_config, load_dataset
    from ledgerlens.evaluation.openai_provider import estimate_usage
    from ledgerlens.evaluation.providers import Usage

    config = load_config(CONFIGS / "m2-08-luna-dev.toml")
    dataset = load_dataset((CONFIGS / config.dataset).resolve())
    total = Usage()
    for document in dataset.documents:
        total = total + estimate_usage(
            document.path.read_bytes(),
            config.prompt_version,
            max_output_tokens=4000,
            image_tokens_per_page=4000,
        )
    bound = cost_usd(total, load_pricing(CONFIGS / config.pricing).price(config.model))
    assert (total.input_tokens, total.output_tokens) == (435_358, 200_000)  # as in the config
    assert bound <= Decimal(config.budget_usd) == Decimal("0.20")


def test_the_step_8_luna_run_is_refused_without_allow_live(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from ledgerlens.evaluation import harness
    from ledgerlens.evaluation.__main__ import main as run_main

    def no_client() -> None:
        raise AssertionError("no client may be created without --allow-live")

    monkeypatch.setattr(harness, "make_client", no_client)
    assert run_main(["--config", str(CONFIGS / "m2-08-luna-dev.toml")]) == 5
    assert "--allow-live" in capsys.readouterr().err
