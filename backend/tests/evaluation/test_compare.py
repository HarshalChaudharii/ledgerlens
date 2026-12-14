"""Run comparison: reads two completed runs and reports metrics and field differences."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from ledgerlens.evaluation import harness
from ledgerlens.evaluation.compare import compare, load_gold, load_run, main
from ledgerlens.evaluation.harness import run_experiment
from ledgerlens.evaluation.providers import ProviderResponse, RulesBaselineProvider
from ledgerlens.synthetic.dataset import write_dataset


class _OffByOnePaisa(RulesBaselineProvider):
    """The baseline, but every document's total is one paisa too high."""

    def extract(self, document: bytes) -> ProviderResponse:
        response = super().extract(document)
        raw = dict(response.raw)
        raw["total"] = str(Decimal(raw["total"]) + Decimal("0.01"))
        return ProviderResponse(raw, response.usage, response.request_sha256)


def _config(tmp_path: Path, name: str) -> Path:
    (tmp_path / "pricing.toml").write_text(
        'version = "t"\n[models.rules-baseline]\n'
        'input_usd_per_mtok = "0"\noutput_usd_per_mtok = "0"\n'
    )
    values = {
        "experiment": name,
        "dataset": "datasets/toy/v0",
        "split": "dev",
        "provider": "rules",
        "model": "rules-baseline",
        "prompt_version": "rules-v1",
        "budget_usd": "0",
        "pricing": "pricing.toml",
        "output_dir": f"runs-{name}",
    }
    path = tmp_path / f"{name}.toml"
    path.write_text("".join(f'{k} = "{v}"\n' for k, v in values.items()))
    return path


def test_comparison_reports_metrics_and_field_differences(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_dataset(tmp_path / "datasets" / "toy" / "v0", seed=5, count=3)
    good = run_experiment(_config(tmp_path, "good"))
    monkeypatch.setattr(harness, "RulesBaselineProvider", _OffByOnePaisa)
    bad = run_experiment(_config(tmp_path, "bad"))

    gold = load_gold(tmp_path / "datasets/toy/v0")
    result = compare(load_run(good, "good"), load_run(bad, "bad"), gold)

    differences = result["field_differences_vs_gold"]
    assert {d["field"] for d in differences} == {"total"}
    assert len(differences) == 3
    assert result["prediction_differences_between_models"] == 3
    assert all(d["good_correct"] and not d["bad_correct"] for d in differences)
    assert result["runs"]["good"]["documents_exact"] == 3
    assert result["runs"]["bad"]["documents_exact"] == 0
    assert result["runs"]["bad"]["cost_per_exact_document_usd"] is None  # no exact documents


def test_identical_labels_are_refused(tmp_path: Path) -> None:
    write_dataset(tmp_path / "datasets" / "toy" / "v0", seed=5, count=1)
    run = load_run(run_experiment(_config(tmp_path, "a")))

    with pytest.raises(ValueError, match="distinct labels"):
        compare(run, run, load_gold(tmp_path / "datasets/toy/v0"))


def test_cli_writes_json_and_markdown(tmp_path: Path) -> None:
    write_dataset(tmp_path / "datasets" / "toy" / "v0", seed=5, count=2)
    a = run_experiment(_config(tmp_path, "a"))
    b = run_experiment(_config(tmp_path, "b"))

    out = tmp_path / "cmp"
    dataset = str(tmp_path / "datasets/toy/v0")
    assert (
        main([str(a), str(b), "--dataset", dataset, "--out", str(out), "--labels", "a", "b"]) == 0
    )
    result = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    assert result["field_differences_vs_gold"] == []
    assert "| Header P / R / F1 |" in (out / "comparison.md").read_text(encoding="utf-8")


def test_runs_on_different_datasets_are_refused(tmp_path: Path) -> None:
    write_dataset(tmp_path / "datasets" / "toy" / "v0", seed=5, count=2)
    a = run_experiment(_config(tmp_path, "a"))
    write_dataset(tmp_path / "datasets" / "toy" / "v0b", seed=6, count=2)
    config = _config(tmp_path, "b")
    config.write_text(config.read_text().replace("datasets/toy/v0", "datasets/toy/v0b"))
    b = run_experiment(config)

    with pytest.raises(ValueError, match="different datasets"):
        compare(load_run(a, "a"), load_run(b, "b"), load_gold(tmp_path / "datasets/toy/v0"))
