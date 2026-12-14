"""Run a configured extraction experiment.

    uv run python -m ledgerlens.evaluation --config ../evaluations/configs/<experiment>.toml

Live-model runs are never part of normal tests (EVALUATION section 9); every run needs an
explicit ``budget_usd`` cap in its config.
"""

import argparse
import json
import sys
from pathlib import Path

from ledgerlens.evaluation.budget import BudgetExceeded
from ledgerlens.evaluation.harness import run_experiment


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation", description=__doc__)
    parser.add_argument("--config", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        run_dir = run_experiment(args.config)
    except BudgetExceeded as exc:
        print(f"aborted before any model call: {exc}", file=sys.stderr)
        return 2
    manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
    print(f"run: {run_dir}")
    print(f"status: {manifest['status']}  cost_usd: {manifest['cost_usd']}")
    print(f"leakage_checks: {manifest['leakage_checks']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
