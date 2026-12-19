"""M6 repeated-run series: combined budget, no automatic reruns, aggregation and gates."""

import json
import shutil
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation import investigation_eval as ev
from ledgerlens.evaluation import investigation_series as series
from ledgerlens.synthetic.dataset import sha256_hex

CONFIGS = ev.EVALUATIONS_DIR / "configs"
PRELIM = ev.EVALUATIONS_DIR / "results" / "2026-12-19-m5-investigation-live-luna-prelim"
PRELIM_DATA = ev.EVALUATIONS_DIR / "datasets" / "investigation" / "prelim-investigation-v1"


def _config(tmp_path: Path, *, budget: str = "1.50", reps: int = 3, provider: str = "mock") -> Path:
    directory = tmp_path / "configs"
    directory.mkdir(exist_ok=True)
    path = directory / "series.toml"
    path.write_text(
        f'experiment = "m5-investigation-preliminary"\n'
        f'dataset = "{PRELIM_DATA.as_posix()}"\n'
        f'provider = "{provider}"\nmodel = "gpt-6-luna"\nembedder = "bge"\n'
        f'pricing = "{(CONFIGS / "pricing.toml").as_posix()}"\n'
        f'budget_usd = "{budget}"\nconfigs = ["A", "B", "C"]\n'
        f'[series]\nrepetitions = {reps}\nmin_remaining_to_start_usd = "0.30"\n',
        encoding="utf-8",
    )
    return path


def _ledger(directory: Path, charges: list[str], in_flight: str | None = None) -> None:
    rows: list[dict[str, Any]] = []
    for seq, amount in enumerate(charges, 1):
        rows.append({"seq": seq, "event": "sent", "reserved_usd": "0.05"})
        rows.append({"seq": seq, "event": "charged", "basis": "reported", "charged_usd": amount})
    if in_flight is not None:
        rows.append({"seq": len(charges) + 1, "event": "sent", "reserved_usd": in_flight})
    (directory / "attempts.jsonl").write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )


class FakeRunner:
    """Writes an attempt ledger and a manifest, as investigation_eval would, and records caps."""

    def __init__(self, outcomes: list[tuple[str, int, list[str]]]) -> None:
        self.outcomes = outcomes
        self.caps: list[Decimal] = []

    def __call__(
        self, config: Path, out: Path, cap: Decimal, info: dict[str, Any], live: bool
    ) -> int:
        assert out.is_dir() and not any(out.iterdir())  # a fresh directory every attempt
        assert Decimal(info["run_cap_usd"]) == cap
        self.caps.append(cap)
        status, code, charges = self.outcomes.pop(0)
        _ledger(out, charges)
        spent = sum((Decimal(c) for c in charges), Decimal("0"))
        (out / "manifest.json").write_text(
            json.dumps(
                {
                    "status": status,
                    "spent_usd": str(spent),
                    "accounting": {"reconciled": True},
                    "leakage_checks": {
                        "scorer_only_paths_untouched": {"status": "passed"},
                        "label_perturbation_invariant": {"status": "passed"},
                    },
                }
            ),
            encoding="utf-8",
        )
        return code


def test_the_budget_is_combined_across_repetitions(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    runner = FakeRunner([("completed", 0, ["0.10", "0.02"])] * 3)
    assert series.run(config, out, runner=runner) == 0
    assert runner.caps == [Decimal("1.50"), Decimal("1.38"), Decimal("1.26")]
    state = series.status(config, out)
    assert (state["spent_confirmed_usd"], state["remaining_usd"]) == ("0.36", "1.14")
    assert series.run(config, out, runner=FakeRunner([])) == 0  # all done: nothing runs


def test_a_failed_repetition_stops_the_series_and_counts_its_spend(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    runner = FakeRunner([("completed", 0, ["0.20"]), ("aborted_budget", 3, ["0.40"])])
    assert series.run(config, out, runner=runner) == 3
    assert series.run(config, out, runner=FakeRunner([])) == series.EXIT_NEEDS_RESTART
    restart = FakeRunner([("completed", 0, ["0.10"]), ("completed", 0, ["0.10"])])
    assert series.run(config, out, restart=2, runner=restart) == 0
    assert restart.caps == [Decimal("0.90")]  # 1.50 - 0.20 - 0.40: the failure still counts
    assert (out / "rep-2").is_dir() and (out / "rep-2-restart-1").is_dir()  # nothing deleted
    assert series.run(config, out, runner=restart) == 0
    assert restart.caps[1] == Decimal("0.80")
    with pytest.raises(series.SeriesError):
        series.run(config, out, restart=1, runner=FakeRunner([]))  # completed: no restart


def test_an_interrupted_attempt_counts_its_in_flight_reservation(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    runner = FakeRunner([("completed", 0, ["0.10"])])
    with pytest.raises(IndexError):  # repetition 2's runner "dies"
        series.run(config, out, runner=runner)
    log = series.read_log(out)
    assert [e["event"] for e in log] == ["plan", "start", "end", "start", "end"]
    assert log[-1]["status"] == "error"
    _ledger(out / "rep-2", ["0.05"], in_flight="0.30")  # what it had recorded when it died
    assert series.run(config, out, runner=FakeRunner([])) == series.EXIT_NEEDS_RESTART
    state = series.status(config, out)
    assert (state["spent_confirmed_usd"], state["spent_unconfirmed_usd"]) == ("0.15", "0.30")
    assert state["remaining_usd"] == "1.05"


def test_a_killed_process_is_recorded_as_interrupted_never_rerun(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    runner = FakeRunner([("completed", 0, ["0.10"]), ("aborted_budget", 3, [])])
    series.run(config, out, runner=runner)
    log_path = out / series.LOG
    lines = log_path.read_text(encoding="utf-8").splitlines()
    log_path.write_text("\n".join(lines[:-1]) + "\n", encoding="utf-8")  # no end event
    never = FakeRunner([])
    assert series.run(config, out, runner=never) == series.EXIT_NEEDS_RESTART
    assert series.read_log(out)[-1] == {
        "event": "interrupted",
        "dir": "rep-2",
        "status": "interrupted",
    }


def test_a_missing_attempt_directory_is_refused(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    series.run(
        config,
        out,
        runner=FakeRunner([("completed", 0, ["0.10"]), ("aborted_budget", 3, ["0.20"])]),
    )
    shutil.rmtree(out / "rep-2")
    with pytest.raises(series.SeriesError, match="missing"):
        series.run(config, out, restart=2, runner=FakeRunner([]))


def test_a_manifest_that_disagrees_with_its_ledger_is_refused(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    series.run(config, out, runner=FakeRunner([("aborted_budget", 3, ["0.20"])]))
    (out / "rep-1" / "manifest.json").write_text(
        json.dumps({"status": "aborted_budget", "spent_usd": "0.01"}), encoding="utf-8"
    )
    with pytest.raises(series.SeriesError, match="disagree"):
        series.run(config, out, restart=1, runner=FakeRunner([]))


def test_a_changed_config_and_a_foreign_directory_are_refused(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    series.run(config, out, runner=FakeRunner([("completed", 0, [])] * 3))
    _config(tmp_path, budget="5.00")
    with pytest.raises(series.SeriesError, match="changed"):
        series.run(config, out, runner=FakeRunner([]))
    other = tmp_path / "other"
    other.mkdir()
    (other / "stray.txt").write_text("x", encoding="utf-8")
    with pytest.raises(series.SeriesError, match="not empty"):
        series.run(config, other, runner=FakeRunner([]))


def test_an_attempt_is_not_started_below_the_minimum_remaining(tmp_path: Path) -> None:
    config, out = _config(tmp_path, budget="0.50"), tmp_path / "s"
    runner = FakeRunner([("completed", 0, ["0.25"])])
    assert series.run(config, out, runner=runner) == 3  # 0.25 left < 0.30
    assert runner.caps == [Decimal("0.50")] and not (out / "rep-2").exists()


def test_a_live_series_needs_allow_live(tmp_path: Path) -> None:
    config = _config(tmp_path, provider="openai")
    assert series.run(config, tmp_path / "s", runner=FakeRunner([])) == 5
    assert not (tmp_path / "s").exists()


def test_investigation_eval_runs_a_series_config_only_through_the_series(tmp_path: Path) -> None:
    heldout = CONFIGS / "m6-investigation-heldout.toml"
    assert ev.main(["--config", str(heldout), "--allow-live"]) == 2
    dev = CONFIGS / "m5-investigation-live-v4.toml"
    assert ev.main(["--config", str(dev)], budget_usd=Decimal("0.01")) == 2


def test_the_m6_configs_use_m5_v4_and_the_approved_caps() -> None:
    heldout = ev.load_config(CONFIGS / "m6-investigation-heldout.toml")
    plan = series.load_plan(CONFIGS / "m6-investigation-heldout.toml")
    dev = ev.load_config(CONFIGS / "m5-investigation-live-v4.toml")
    prelim = ev.load_config(CONFIGS / "m5-investigation-preliminary.toml")
    for config in (heldout, dev):
        assert config.protocol.name == "m5-v4" and config.limits == prelim.limits
        assert (config.provider, config.model) == ("openai", "gpt-6-luna")
    assert heldout.series and not dev.series
    assert (plan.budget_usd, plan.repetitions, plan.live) == (Decimal("1.50"), 3, True)
    assert dev.budget_usd == Decimal("0.15")
    assert dev.dataset.name == "dev-investigation-v1"
    assert heldout.dataset.name == "heldout-investigation-v1"


# --- aggregation ----------------------------------------------------------------------------


def _copy_prelim(
    config: Path, out: Path, *, reps: int = 3, latencies: list[float] | None = None
) -> None:
    def runner(cfg: Path, target: Path, cap: Decimal, info: dict[str, Any], live: bool) -> int:
        for name in ("manifest.json", "predictions.jsonl", "results.json", "attempts.jsonl"):
            shutil.copy(PRELIM / name, target / name)
        latency = json.loads((PRELIM / "latency.json").read_text(encoding="utf-8"))
        # Wrap archived data in a temporary series manifest. No historical file is edited.
        summary = json.loads((target / "results.json").read_bytes())["summary"]
        for c in latency:
            latency[c]["values_s"] = latencies or [1.0] * summary[c]["investigations"]
        timings = json.dumps(latency).encode()
        (target / "latency.json").write_bytes(timings)
        manifest = json.loads((target / "manifest.json").read_bytes())
        protocol = ev.load_config(cfg).protocol
        manifest.update(
            series=info,
            latency_sha256=sha256_hex(timings),
            protocol=protocol.name,
            rules_version=protocol.rules,
            scoring_version=protocol.scoring,
        )
        manifest["model"]["provider"] = "mock"
        (target / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
        return 0

    assert series.run(config, out, runner=runner) == 0


def test_three_identical_repetitions_reproduce_the_single_run(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    _copy_prelim(config, out)
    agg = series.aggregate(config, out)
    assert agg["problems"] == [] and len(agg["repetitions_completed"]) == 3
    published = json.loads((PRELIM / "results.json").read_text(encoding="utf-8"))
    for c in ("A", "B", "C"):
        pooled = agg["per_config"][c]["pooled"]
        single = published["summary"][c]
        assert pooled["successful_investigation_accuracy"] == pytest.approx(
            single["successful_investigation_accuracy"], abs=5e-5
        )
        assert pooled["investigations"] == 3 * single["investigations"]
        assert agg["per_config"][c]["spread"]["sd"] == 0.0
        history = agg["per_config"][c]["metrics_by_repetition"]
        assert set(history) == set(pooled)
        assert history["latency_p95_s"]["values"] == [1.0] * 3
        assert history["final_accuracy"]["sd"] == 0.0
    single_boot = published["bootstrap"]["differences"]["C-B"]["successful_investigation_accuracy"]
    pooled_boot = agg["bootstrap"]["differences"]["C-B"]["successful_investigation_accuracy"]
    assert pooled_boot["estimate"] == pytest.approx(single_boot["estimate"], abs=5e-5)
    assert agg["decision"]["c_minus_b_successful_lower_95"] is not None
    assert agg["spending"]["spent_confirmed_usd"] == str(3 * Decimal("0.0660710"))
    assert agg["injection_coverage"]["distinct_pairs"] == 3


def test_an_incomplete_series_is_not_decided(tmp_path: Path) -> None:
    config, out = _config(tmp_path, reps=3), tmp_path / "s"
    two = _config(tmp_path, reps=2)
    _copy_prelim(two, out)
    assert series.aggregate(two, out)["problems"] == []
    # the same records under a plan for 3 repetitions: only 2 completed
    log = out / series.LOG
    head, *rest = log.read_text(encoding="utf-8").splitlines()
    plan = json.loads(head)
    _config(tmp_path, reps=3)
    plan.update(config_sha256=series.load_plan(config).config_sha256, repetitions=3)
    log.write_text("\n".join([json.dumps(plan), *rest]) + "\n", encoding="utf-8")
    agg = series.aggregate(config, out)
    assert agg["decision"]["outcome"] == "not_decided"
    assert any("without a completed run: [3]" in p for p in agg["problems"])


def test_a_tampered_repetition_is_not_decided(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    _copy_prelim(config, out)
    manifest = out / "rep-2" / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["git_commit"] = "0" * 40
    manifest.write_text(json.dumps(data), encoding="utf-8")
    agg = series.aggregate(config, out)
    assert agg["decision"]["outcome"] == "not_decided"
    assert any("git_commit differs" in p for p in agg["problems"])


def test_gates_compare_unrounded_values() -> None:
    metrics: dict[str, Any] = {m: Fraction(0) for m, _, _ in series.GATES}
    metrics.update(
        selective_accuracy=Fraction(1),
        citation_existence=Fraction(1),
        citation_structural_validity=Fraction(1),
        abstention_recall=Fraction(1),
        impact_correct_when_label_correct=Fraction(1),
        mean_cost_usd_per_investigation=Fraction(1, 1000),
        latency_p95_s=Fraction(8),
        successful_investigation_accuracy=Fraction(4, 5),
    )
    gates = series.apply_gates("B", metrics)
    assert all(g["passed"] for g in gates.values())
    metrics["successful_investigation_accuracy"] = Fraction(79999, 100000)  # rounds to 0.8000
    assert not series.apply_gates("B", metrics)["successful_investigation_accuracy"]["passed"]
    metrics["abstention_recall"] = None  # an empty denominator cannot pass
    gate = series.apply_gates("B", metrics)["abstention_recall"]
    assert (gate["passed"], gate["evaluable"]) == (False, False)
    assert not series.apply_gates("C", {**metrics, "latency_p95_s": Fraction(1501, 100)})[
        "latency_p95_s"
    ]["passed"]


def _per(b: bool, c: bool) -> dict[str, Any]:
    return {k: {"gates": {"g": {"passed": v}}} for k, v in (("B", b), ("C", c))}


def _boot(lower: float) -> dict[str, Any]:
    return {"differences": {"C-B": {"successful_investigation_accuracy": {"ci95": [lower, 0.2]}}}}


def test_the_decision_rule() -> None:
    assert series._decide(_per(True, True), _boot(0.01), [])["selected"] == "C"
    assert series._decide(_per(True, True), _boot(0.0), [])["selected"] == "B"  # strictly > 0
    assert series._decide(_per(False, True), _boot(0.01), [])["selected"] == "C"
    neither = series._decide(_per(False, True), _boot(-0.1), [])
    assert (neither["outcome"], neither["selected"]) == ("no_configuration_qualified", None)
    assert series._decide(_per(True, False), _boot(0.3), [])["selected"] == "B"
    assert series._decide(_per(True, True), _boot(0.3), ["x"])["outcome"] == "not_decided"


def test_the_bootstrap_can_report_unrounded_bounds() -> None:
    row = {"superseded": False, "gold": "approve", "final": "approve", "final_correct": True}
    items = {
        "B": [{**row, "case": f"c{i}", "success": i % 3 == 0} for i in range(7)],
        "C": [{**row, "case": f"c{i}", "success": True} for i in range(7)],
    }
    rounded = ev.paired_bootstrap(items, [])
    raw = ev.paired_bootstrap(items, [], digits=None)
    est = raw["metrics"]["B"]["successful_investigation_accuracy"]["estimate"]
    assert est == 3 / 7 and rounded["metrics"]["B"]["successful_investigation_accuracy"][
        "estimate"
    ] == round(3 / 7, 4)


def test_the_zero_event_upper_bound() -> None:
    assert series.zero_event_upper_bound(5) == pytest.approx(0.4507, abs=1e-4)
    assert series.zero_event_upper_bound(0) is None


def test_the_review_sample_is_stratified_seeded_and_answer_free(tmp_path: Path) -> None:
    run = tmp_path / "rep-1"
    run.mkdir()
    shutil.copy(PRELIM / "predictions.jsonl", run / "predictions.jsonl")
    sample = series.review_sample(run)
    assert len(sample) == 20 and series.review_sample(run) == sample
    assert sum(s["config"] == "B" for s in sample) == 10
    preds = [json.loads(line) for line in (run / "predictions.jsonl").read_text().splitlines()]
    labels = {p["final_label"] for p in preds if p["config"] == "C" and not p["superseded"]}
    picked = {s["final_label"] for s in sample if s["config"] == "C"}
    assert picked == labels or len(picked) == 10
    assert all("gold" not in s and "expected" not in s for s in sample)


def test_overlapping_starts_and_restarts_cannot_claim_the_same_cap(tmp_path: Path) -> None:
    config, out = _config(tmp_path, reps=1), tmp_path / "s"
    first = FakeRunner([("completed", 0, ["0.05"] * 18)])
    second = FakeRunner([("completed", 0, ["0.05"] * 18)])

    def overlap(cfg: Path, target: Path, cap: Decimal, info: dict[str, Any], live: bool) -> int:
        log = (out / series.LOG).read_bytes()
        for restart in (None, 1):
            with pytest.raises(series.SeriesError, match="cannot lock"):
                series.run(cfg, out, restart=restart, runner=second)
        assert (out / series.LOG).read_bytes() == log
        return first(cfg, target, cap, info, live)

    assert series.run(config, out, runner=overlap) == 0
    assert second.caps == []
    assert series.status(config, out)["remaining_usd"] == "0.60"
    assert series.run(config, out, runner=FakeRunner([])) == 0


def test_misleading_completed_status_with_nonzero_exit_does_not_count(tmp_path: Path) -> None:
    config, out = _config(tmp_path, reps=1), tmp_path / "s"
    assert series.run(config, out, runner=FakeRunner([("completed", 6, ["0.10"])])) == 6
    assert series.run(config, out, runner=FakeRunner([])) == series.EXIT_NEEDS_RESTART
    assert series.aggregate(config, out)["decision"]["outcome"] == "not_decided"


def test_missing_ledger_after_a_crash_does_not_restore_the_budget(tmp_path: Path) -> None:
    config, out = _config(tmp_path), tmp_path / "s"
    with pytest.raises(IndexError):
        series.run(config, out, runner=FakeRunner([]))
    with pytest.raises(series.SeriesError, match="missing"):
        series.run(config, out, restart=1, runner=FakeRunner([]))


def test_aggregation_refuses_a_changed_plan(tmp_path: Path) -> None:
    config, out = _config(tmp_path, reps=2), tmp_path / "s"
    _copy_prelim(config, out)
    _config(tmp_path, reps=1)
    agg = series.aggregate(config, out)
    assert agg["decision"]["outcome"] == "not_decided"
    assert any("series plan" in msg for msg in agg["problems"])


@pytest.mark.parametrize(
    "fault", ["accounting", "audit", "status", "exit", "timings", "results", "model"]
)
def test_inconsistent_evidence_cannot_select_a_winner(tmp_path: Path, fault: str) -> None:
    config, out = _config(tmp_path, reps=1), tmp_path / "s"
    _copy_prelim(config, out)
    rep = out / "rep-1"
    manifest = json.loads((rep / "manifest.json").read_bytes())
    if fault == "accounting":
        manifest["accounting"]["reconciled"] = False
    elif fault == "audit":
        manifest["leakage_checks"]["scorer_only_paths_untouched"]["status"] = "failed"
    elif fault == "status":
        manifest["status"] = "invalid_leakage"
    elif fault == "exit":
        events = series.read_log(out)
        events[-1]["exit"] = 6
        (out / series.LOG).write_bytes(b"".join(json.dumps(e).encode() + b"\n" for e in events))
    elif fault == "timings":
        (rep / "latency.json").write_bytes(b"{}")
    elif fault == "results":
        data = json.loads((rep / "results.json").read_bytes())
        data["items"]["A"] = []
        changed = json.dumps(data).encode()
        (rep / "results.json").write_bytes(changed)
        manifest["results_sha256"] = sha256_hex(changed)
    else:
        manifest["model"]["model"] = "different"
    (rep / "manifest.json").write_bytes(json.dumps(manifest).encode())
    agg = series.aggregate(config, out)
    assert agg["decision"]["outcome"] == "not_decided"
    if fault in {"accounting", "audit", "status", "exit"}:
        assert agg["repetitions_completed"] == []
