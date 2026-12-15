"""Run comparison: dataset verification, configuration differences, aligned field differences."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from ledgerlens.evaluation import harness
from ledgerlens.evaluation.compare import (
    compare,
    load_run,
    load_verified_dataset_gold,
    main,
)
from ledgerlens.evaluation.harness import IntegrityError, run_experiment
from ledgerlens.evaluation.providers import ProviderResponse, RulesBaselineProvider
from ledgerlens.synthetic.dataset import write_dataset

DATASET = "datasets/toy/v0"


class _OffByOnePaisa(RulesBaselineProvider):
    """The baseline, but every document's total is one paisa too high."""

    def extract(self, document: bytes) -> ProviderResponse:
        response = super().extract(document)
        raw = dict(response.raw)
        raw["total"] = str(Decimal(raw["total"]) + Decimal("0.01"))
        return ProviderResponse(raw, response.usage, response.request_sha256)


class _ReversedLines(RulesBaselineProvider):
    """The baseline with every document's lines in reverse order (still fully correct)."""

    def extract(self, document: bytes) -> ProviderResponse:
        response = super().extract(document)
        raw = dict(response.raw)
        raw["lines"] = list(reversed(raw["lines"]))
        return ProviderResponse(raw, response.usage, response.request_sha256)


def _config(tmp_path: Path, name: str, dataset: str = DATASET) -> Path:
    (tmp_path / "pricing.toml").write_text(
        'version = "t"\n[models.rules-baseline]\n'
        'input_usd_per_mtok = "0"\noutput_usd_per_mtok = "0"\n'
    )
    values = {
        "experiment": name,
        "dataset": dataset,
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


def _run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str, provider: type | None = None
) -> Path:
    if provider is not None:
        monkeypatch.setattr(harness, "RulesBaselineProvider", provider)
    run_dir = run_experiment(_config(tmp_path, name))
    monkeypatch.setattr(harness, "RulesBaselineProvider", RulesBaselineProvider)
    return run_dir


@pytest.fixture
def toy(tmp_path: Path) -> Path:
    write_dataset(tmp_path / DATASET, seed=5, count=3)
    return tmp_path / DATASET


def test_differences_are_reported_per_run_and_between_runs(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    good = load_run(_run(tmp_path, monkeypatch, "good"), "good")
    bad = load_run(_run(tmp_path, monkeypatch, "bad", _OffByOnePaisa), "bad")

    result = compare(good, bad, load_verified_dataset_gold(toy, (good, bad)))

    # The rules baseline does not extract notes (an unscored field): visible only here.
    good_diffs = {
        (d["doc_id"], d["field"], d["kind"]) for d in result["differences_vs_gold"]["good"]
    }
    bad_diffs = {(d["doc_id"], d["field"], d["kind"]) for d in result["differences_vs_gold"]["bad"]}
    assert {kind for _, _, kind in good_diffs} <= {"omission"}
    assert {f for _, f, _ in good_diffs} <= {"notes", "service_period"}
    assert {(f, k) for _, f, k in bad_diffs - good_diffs} == {("total", "substitution")}
    assert len(result["differences_between_runs"]) == 3
    assert result["runs"]["bad"]["cost_per_exact_document_usd"] is None  # no exact documents
    assert result["runs"]["bad"]["secondary_diagnostics"]["full_transcription_matches"] == 0


def test_line_differences_use_the_scorers_alignment_not_position(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Reversed lines are fully correct under the scorer; a positional diff would flag them.
    good = load_run(_run(tmp_path, monkeypatch, "good"), "good")
    reversed_ = load_run(_run(tmp_path, monkeypatch, "reversed", _ReversedLines), "reversed")

    result = compare(good, reversed_, load_verified_dataset_gold(toy, (good, reversed_)))

    assert result["differences_vs_gold"]["reversed"] == result["differences_vs_gold"]["good"]
    assert result["differences_between_runs"] == []
    assert not any("line" in d["field"] for d in result["differences_vs_gold"]["reversed"])


def test_configuration_differences_are_reported(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a = load_run(_run(tmp_path, monkeypatch, "a"), "a")
    b = load_run(_run(tmp_path, monkeypatch, "b"), "b")
    b.manifest["provider_settings"] = {"detail": "low"}  # simulate a changed variable

    config = compare(a, b, load_verified_dataset_gold(toy, (a, b)))["configuration"]

    assert set(config["differs"]) == {"provider_settings.detail"}
    assert "dataset.sha256" in config["identical"]


def test_tampered_ground_truth_is_rejected(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = load_run(_run(tmp_path, monkeypatch, "a"), "a")
    truth = next((toy / "ground_truth").glob("*.json"))
    truth.write_bytes(truth.read_bytes() + b" ")

    with pytest.raises(IntegrityError):
        load_verified_dataset_gold(toy, (run,))


def test_tampered_document_is_rejected(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = load_run(_run(tmp_path, monkeypatch, "a"), "a")
    document = next((toy / "documents").glob("*.pdf"))
    document.write_bytes(document.read_bytes() + b"%")

    with pytest.raises(IntegrityError):
        load_verified_dataset_gold(toy, (run,))


def test_run_made_on_another_dataset_is_rejected(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    write_dataset(tmp_path / "datasets/toy/v1", seed=6, count=2)
    other = load_run(run_experiment(_config(tmp_path, "other", "datasets/toy/v1")), "other")

    with pytest.raises(ValueError, match="was run on dataset"):
        load_verified_dataset_gold(toy, (other,))


def test_identical_labels_are_refused(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = load_run(_run(tmp_path, monkeypatch, "a"))

    with pytest.raises(ValueError, match="distinct labels"):
        compare(run, run, load_verified_dataset_gold(toy, (run,)))


def test_cli_writes_json_and_markdown(
    tmp_path: Path, toy: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    a, b = _run(tmp_path, monkeypatch, "a"), _run(tmp_path, monkeypatch, "b")
    out = tmp_path / "cmp"

    assert (
        main([str(a), str(b), "--dataset", str(toy), "--out", str(out), "--labels", "a", "b"]) == 0
    )
    result = json.loads((out / "comparison.json").read_text(encoding="utf-8"))
    markdown = (out / "comparison.md").read_text(encoding="utf-8")
    assert result["differences_between_runs"] == []
    assert "## Primary metrics" in markdown and "## Secondary diagnostics" in markdown


@pytest.mark.parametrize("change", ["request", "cost", "tokens", "order", "errors"])
def test_inconsistent_run_is_rejected_before_reporting(
    toy: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    run = load_run(_run(tmp_path, monkeypatch, "audit"))
    first = next(iter(run.predictions.values()))
    if change == "request":
        first["request_sha256"] = "0" * 64
    elif change == "cost":
        run.manifest["cost_usd"] = "1.00"
    elif change == "tokens":
        first["usage"]["input_tokens"] += 1
    elif change == "order":
        run.manifest["document_order"].reverse()
    else:
        run.manifest["provider_errors"] += 1
    with pytest.raises(ValueError, match="inconsistent"):
        load_verified_dataset_gold(toy, (run,))
