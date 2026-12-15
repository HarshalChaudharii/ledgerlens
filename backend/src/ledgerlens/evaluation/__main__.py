"""Run a configured extraction experiment.

    uv run python -m ledgerlens.evaluation --config ../evaluations/configs/<experiment>.toml

Live-model runs are never part of normal tests (EVALUATION section 9); every run needs an
explicit ``budget_usd`` cap in its config.

Exit codes: 0 completed; 2 budget estimate over the cap (no call made, nothing written);
3 aborted_budget (actual spending exceeded the cap); 4 invalid_leakage (a leakage check failed);
5 a live (paid) provider without --allow-live (no call made, nothing written).
Only a completed run has benchmark metrics.
"""

import argparse
import json
import sys
from pathlib import Path

from ledgerlens.evaluation.budget import BudgetExceeded
from ledgerlens.evaluation.harness import LiveCallsNotAllowed, run_experiment

EXIT_CODES = {"completed": 0, "aborted_budget": 3, "invalid_leakage": 4}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ledgerlens.evaluation",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument(
        "--allow-live",
        action="store_true",
        help="permit a live, paid model provider (never used by tests or CI)",
    )
    args = parser.parse_args(argv)
    try:
        run_dir = run_experiment(args.config, allow_live=args.allow_live)
    except BudgetExceeded as exc:
        print(f"aborted before any model call: {exc}", file=sys.stderr)
        return 2
    except LiveCallsNotAllowed as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 5
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    status = manifest["status"]
    print(f"run: {run_dir}")
    print(f"status: {status}  cost_usd: {manifest['cost_usd']}")
    print(f"leakage_checks: {manifest['leakage_checks']}")
    if status != "completed":
        print(f"run is not a valid benchmark result: {status}", file=sys.stderr)
    return EXIT_CODES[status]


if __name__ == "__main__":
    sys.exit(main())
