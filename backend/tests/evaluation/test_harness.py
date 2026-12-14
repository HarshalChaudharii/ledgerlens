"""Evaluation harness: budget control, mock provider, leakage checks, integrity, outputs."""

import hashlib
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation.__main__ import main
from ledgerlens.evaluation.budget import (
    Budget,
    BudgetExceeded,
    Price,
    PricingTable,
    cost_usd,
    load_pricing,
)
from ledgerlens.evaluation.harness import (
    Dataset,
    IntegrityError,
    label_perturbation_invariant,
    load_config,
    load_dataset,
    percentile,
    predict,
    run_experiment,
    score,
)
from ledgerlens.evaluation.leakage import opened_under
from ledgerlens.evaluation.providers import (
    ProviderResponse,
    ReplayProvider,
    RulesBaselineProvider,
    Usage,
    request_hash,
)
from ledgerlens.synthetic.dataset import GROUND_TRUTH_DIR, write_dataset

FREE = PricingTable("test", {"rules-baseline": Price(Decimal(0), Decimal(0))})
PRICED = PricingTable("test", {"replay": Price(Decimal("3.00"), Decimal("15.00"))})


@pytest.fixture
def dataset(tmp_path: Path) -> Dataset:
    write_dataset(tmp_path / "ds" / "v0", seed=99, count=4)
    return load_dataset(tmp_path / "ds" / "v0")


_NO_USAGE = Usage()


def _replay(dataset: Dataset, usage: Usage = _NO_USAGE) -> ReplayProvider:
    # Recorded responses for the test: the rules baseline's output for each document.
    responses = {}
    for doc in dataset.documents:
        data = doc.path.read_bytes()
        responses[hashlib.sha256(data).hexdigest()] = RulesBaselineProvider().extract(data).raw
    return ReplayProvider(responses, usage_per_call=usage)


# --- budget ---------------------------------------------------------------------------------


def test_cost_is_decimal_per_million_tokens() -> None:
    price = Price(Decimal("3.00"), Decimal("15.00"))

    # 1,000 in x $3/M + 200 out x $15/M = 0.003 + 0.003
    assert cost_usd(Usage(1000, 200), price) == Decimal("0.006000")


def test_run_aborts_before_any_call_when_the_estimate_exceeds_the_cap(dataset: Dataset) -> None:
    calls: list[bytes] = []

    class Counting(ReplayProvider):
        def extract(self, document: bytes) -> ProviderResponse:
            calls.append(document)
            return super().extract(document)

    provider = Counting(_replay(dataset).responses, usage_per_call=Usage(1000, 200))

    # 4 documents x $0.006 = $0.024 > $0.02 cap
    with pytest.raises(BudgetExceeded):
        predict(dataset, provider, PRICED, Budget(Decimal("0.02")))
    assert calls == []


def test_run_stops_mid_way_when_actual_usage_exceeds_estimates(dataset: Dataset) -> None:
    class Underestimating(ReplayProvider):
        def estimate(self, document: bytes) -> Usage:
            return Usage(100, 0)  # $0.0003 each: the whole-run estimate fits

    provider = Underestimating(_replay(dataset).responses, usage_per_call=Usage(1000, 200))

    run = predict(dataset, provider, PRICED, Budget(Decimal("0.010")))

    # Actual $0.006 per call: after two calls $0.012 is spent, so the third check fails.
    assert run.status == "aborted_budget"
    assert len(run.predictions) == 2
    assert run.budget_message is not None


def test_pricing_table_requires_decimal_strings(tmp_path: Path) -> None:
    path = tmp_path / "pricing.toml"
    path.write_text(
        'version = "x"\n[models.m]\ninput_usd_per_mtok = 3.0\noutput_usd_per_mtok = "1"\n'
    )

    with pytest.raises(ValueError, match="decimal strings"):
        load_pricing(path)


def test_unpriced_model_cannot_run(dataset: Dataset) -> None:
    with pytest.raises(KeyError, match="no entry"):
        predict(dataset, _replay(dataset), FREE, Budget(Decimal(100)))


# --- mock provider and errors ---------------------------------------------------------------


def test_replay_provider_is_deterministic_and_hashes_the_request(dataset: Dataset) -> None:
    provider = _replay(dataset)
    data = dataset.documents[0].path.read_bytes()

    first, second = provider.extract(data), provider.extract(data)

    assert first == second
    assert first.request_sha256 == request_hash("replay-v1", data)


def test_provider_error_is_recorded_and_scored_as_a_failure(dataset: Dataset) -> None:
    provider = ReplayProvider({})  # no recorded responses at all
    pricing = PricingTable("t", {"replay": Price(Decimal(0), Decimal(0))})

    run = predict(dataset, provider, pricing, Budget(Decimal(0)))
    report, _ = score(dataset, run)

    assert all(p.error and "no recorded response" in p.error for p in run.predictions)
    assert report.schema_failure_rate == 1.0
    assert report.header.tp == 0


# --- leakage --------------------------------------------------------------------------------


def test_honest_provider_passes_both_leakage_checks(dataset: Dataset) -> None:
    run = predict(dataset, RulesBaselineProvider(), FREE, Budget(Decimal(0)))

    assert opened_under(run.opened_files, dataset.root / GROUND_TRUTH_DIR) == []
    assert label_perturbation_invariant(dataset, RulesBaselineProvider(), FREE, Decimal(0))


class _CheatingProvider(RulesBaselineProvider):
    """Reads the answer by path: exactly what the checks must catch."""

    def extract(self, document: bytes) -> ProviderResponse:
        response = super().extract(document)
        truths = sorted(Path(_CHEAT_ROOT[0], GROUND_TRUTH_DIR).glob("*.json"))
        answer = json.loads(truths[0].read_text(encoding="utf-8"))
        return ProviderResponse(answer, response.usage, response.request_sha256)


_CHEAT_ROOT: list[str] = []


def test_checks_detect_a_provider_that_reads_ground_truth(dataset: Dataset) -> None:
    _CHEAT_ROOT[:] = [str(dataset.root)]

    run = predict(dataset, _CheatingProvider(), FREE, Budget(Decimal(0)))

    assert opened_under(run.opened_files, dataset.root / GROUND_TRUTH_DIR) != []


def test_perturbation_detects_predictions_that_depend_on_labels(
    dataset: Dataset, monkeypatch: pytest.MonkeyPatch
) -> None:
    # The cheat follows whichever dataset is being predicted, so perturbing labels changes it.
    class FollowingCheat(RulesBaselineProvider):
        def extract(self, document: bytes) -> ProviderResponse:
            response = super().extract(document)
            root = _CHEAT_ROOT[0]
            truth = sorted(Path(root, GROUND_TRUTH_DIR).glob("*.json"))[0]
            return ProviderResponse(
                truth.read_text(encoding="utf-8"), response.usage, response.request_sha256
            )

    import ledgerlens.evaluation.harness as harness

    original_predict = harness.predict

    def tracking_predict(ds: Dataset, *args: Any) -> Any:
        _CHEAT_ROOT[:] = [str(ds.root)]
        return original_predict(ds, *args)

    monkeypatch.setattr(harness, "predict", tracking_predict)

    assert not label_perturbation_invariant(dataset, FollowingCheat(), FREE, Decimal(0))


def test_perturbation_check_refuses_non_deterministic_providers(dataset: Dataset) -> None:
    live = RulesBaselineProvider(deterministic=False)

    with pytest.raises(ValueError, match="deterministic"):
        label_perturbation_invariant(dataset, live, FREE, Decimal(0))


# --- integrity ------------------------------------------------------------------------------


def test_tampered_document_is_rejected_before_prediction(dataset: Dataset) -> None:
    path = dataset.documents[0].path
    path.write_bytes(path.read_bytes() + b"%")

    with pytest.raises(IntegrityError):
        predict(dataset, RulesBaselineProvider(), FREE, Budget(Decimal(0)))


def test_tampered_ground_truth_is_rejected_at_scoring(dataset: Dataset) -> None:
    run = predict(dataset, RulesBaselineProvider(), FREE, Budget(Decimal(0)))
    _, path, _ = dataset.ground_truth[0]
    path.write_text(path.read_text(encoding="utf-8").replace('"', "'", 0) + " ", encoding="utf-8")

    with pytest.raises(IntegrityError):
        score(dataset, run)


# --- run outputs and config -----------------------------------------------------------------


def _config(tmp_path: Path, **overrides: str) -> Path:
    write_dataset(tmp_path / "datasets" / "toy" / "v0", seed=5, count=3)
    (tmp_path / "pricing.toml").write_text(
        'version = "t"\n[models.rules-baseline]\n'
        'input_usd_per_mtok = "0"\noutput_usd_per_mtok = "0"\n'
    )
    values = {
        "experiment": "toy-rules",
        "dataset": "datasets/toy/v0",
        "split": "dev",
        "provider": "rules",
        "model": "rules-baseline",
        "prompt_version": "rules-v1",
        "budget_usd": "0",
        "pricing": "pricing.toml",
        "output_dir": "runs",
        **overrides,
    }
    path = tmp_path / "experiment.toml"
    path.write_text("".join(f'{k} = "{v}"\n' for k, v in values.items()))
    return path


def test_end_to_end_run_writes_manifest_and_metrics(tmp_path: Path) -> None:
    run_dir = run_experiment(_config(tmp_path))

    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
    assert manifest["status"] == "completed"
    assert manifest["leakage_checks"] == {
        "scorer_only_paths_untouched": True,
        "label_perturbation_invariant": True,
    }
    assert manifest["dataset"]["name"] == "toy"
    assert manifest["model"] == {
        "provider": "rules",
        "model": "rules-baseline",
        "temperature": None,
    }
    assert manifest["cost_usd"] == "0.000000"
    assert metrics["document_exact_match_rate"] == 1.0
    assert len((run_dir / "predictions.jsonl").read_text().splitlines()) == 3


def test_cli_reports_budget_abort_and_writes_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    # A rules run costs nothing, so force an estimate above a zero cap with a priced replay.
    config = _config(tmp_path, provider="replay", model="replay", responses="responses.json")
    (tmp_path / "responses.json").write_text("{}")
    (tmp_path / "pricing.toml").write_text(
        'version = "t"\n[models.replay]\ninput_usd_per_mtok = "3"\noutput_usd_per_mtok = "15"\n'
    )

    class Estimating(ReplayProvider):
        def estimate(self, document: bytes) -> Usage:
            return Usage(1000, 0)

    import ledgerlens.evaluation.harness as harness

    monkeypatch.setattr(harness, "ReplayProvider", Estimating)

    assert main(["--config", str(config)]) == 2
    assert "aborted before any model call" in capsys.readouterr().err
    assert not (tmp_path / "runs").exists()


@pytest.mark.parametrize(
    "overrides",
    [{"budget_usd": "-1"}, {"budget_usd": "lots"}, {"experiment": "Has Spaces"}],
)
def test_invalid_config_is_rejected(tmp_path: Path, overrides: dict[str, str]) -> None:
    with pytest.raises(ValueError):
        load_config(_config(tmp_path, **overrides))


def test_unknown_config_key_is_rejected(tmp_path: Path) -> None:
    path = _config(tmp_path)
    path.write_text(path.read_text() + 'approved = "yes"\n')

    with pytest.raises(ValueError):
        load_config(path)


@pytest.mark.parametrize(
    ("values", "p", "expected"),
    [([3.0, 1.0, 2.0], 50, 2.0), ([1.0, 2.0, 3.0, 4.0], 95, 4.0), ([5.0], 95, 5.0), ([], 50, None)],
)
def test_percentile_nearest_rank(values: list[float], p: float, expected: float | None) -> None:
    assert percentile(values, p) == expected


def test_run_outputs_use_lf_line_endings_on_every_platform(tmp_path: Path) -> None:
    run_dir = run_experiment(_config(tmp_path))

    for name in ("manifest.json", "metrics.json", "predictions.jsonl", "scores.jsonl"):
        assert b"\r\n" not in (run_dir / name).read_bytes(), name
