"""GPT review of d22df32, finding 1: the live CLI path in a *fresh* interpreter (an earlier
test cannot have warmed the SDK's imports), with the real SDK on a mocked transport, the
deterministic test embedder and a throwaway database. No network, no key, no paid call."""

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import Engine

from ledgerlens.evaluation.investigation_eval import EVALUATIONS_DIR

pytestmark = pytest.mark.postgres

PROBE = Path(__file__).with_name("live_probe.py")


def _config(tmp: Path) -> Path:
    dataset = (EVALUATIONS_DIR / "datasets/investigation/dev-investigation-v1").as_posix()
    pricing = (EVALUATIONS_DIR / "configs/pricing.toml").as_posix()
    path = tmp / "configs" / "probe.toml"
    path.parent.mkdir()
    path.write_text(
        f'experiment = "live-probe"\ndataset = "{dataset}"\nprovider = "openai"\n'
        f'model = "gpt-6-luna"\nembedder = "hash"\npricing = "{pricing}"\n'
        f'budget_usd = "1.00"\nconfigs = ["B", "C"]\n',
        encoding="utf-8",
    )
    return path


def probe(engine: Engine, tmp: Path, mode: str) -> tuple[dict[str, int], dict[str, Any], Path]:
    out = tmp / f"out-{mode}"
    env = {**os.environ, "LEDGERLENS_DATABASE_URL": engine.url.render_as_string(False)}
    done = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-I", str(PROBE), str(_config(tmp)), str(out), mode],
        capture_output=True,
        text=True,
        env=env,
        timeout=600,
        check=False,
    )
    lines = [ln for ln in done.stdout.splitlines() if ln.startswith('{"rc"')]
    assert lines, done.stderr[-2000:]
    manifest = json.loads((out / "manifest.json").read_text(encoding="utf-8"))
    return json.loads(lines[-1]), manifest, out


def test_a_fresh_process_live_run_passes_the_audit(migrated_engine: Engine, tmp_path: Path) -> None:
    result, manifest, out = probe(migrated_engine, tmp_path, "clean")
    # B: 16 investigations (inv-011's duplicate is not rejected, so quantity runs too);
    # C: get_exception, then the answer, for each of the 16
    assert result == {"rc": 0, "requests": 48}
    assert manifest["status"] == "completed" and manifest["paid_calls"] == 48
    assert manifest["leakage_checks"]["scorer_only_paths_untouched"]["status"] == "passed"
    assert manifest["accounting"]["reconciled"] is True
    ledger = (out / "attempts.jsonl").read_bytes()
    assert b"\r\n" not in ledger  # LF on every platform
    assert len(ledger.decode("utf-8").splitlines()) == 2 * 48


@pytest.mark.parametrize("mode", ["peek-labels", "peek-results"])
def test_reading_answers_stops_before_the_next_request(
    migrated_engine: Engine, tmp_path: Path, mode: str
) -> None:
    result, manifest, out = probe(migrated_engine, tmp_path, mode)
    assert result == {"rc": 4, "requests": 3}  # the violation on request 3 stops request 4
    assert manifest["status"] == "invalid_leakage" and manifest["attempts"] == 3
    assert manifest["ledger_reconciled"] is True and "spent_usd" in manifest
    assert not (out / "results.json").exists()


def test_an_unreconciled_run_publishes_no_scored_results(
    migrated_engine: Engine, tmp_path: Path
) -> None:
    result, manifest, out = probe(migrated_engine, tmp_path, "bad-accounting")
    assert result == {"rc": 6, "requests": 48}
    assert manifest["status"] == "invalid_accounting"
    assert manifest["accounting"]["reconciled"] is False and manifest["results_sha256"] is None
    assert manifest["spent_usd"] == manifest["accounting"]["ledger_charged_usd"]
    assert not (out / "results.json").exists() and not (out / "report.md").exists()
    # the evidence stays: the ledger, the predictions and the manifest
    assert len((out / "attempts.jsonl").read_text(encoding="utf-8").splitlines()) == 2 * 48
    assert (out / "predictions.jsonl").stat().st_size > 0
