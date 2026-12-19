# ADR-0011: Repeated-run held-out benchmark under one combined budget

- Status: Accepted (M6, 2026-12-19). Pre-registered; not yet run.
- Date: 2026-12-19

## Context

EVALUATION §5 requires at least 3 runs per LLM configuration at the final benchmark. The user approved a combined $1.50 limit across all three B+C repetitions, failures and restarts included, not $1.50 per run. `investigation_eval` enforces a cap within one process and one run. The M2 series ledger (`series_budget`) is built around extraction documents. The decision rule (C over B only with a positive lower bound) must stay paired, and it must be applied to unrounded values.

## Decision

- **Series runner:** a small module, `ledgerlens.evaluation.investigation_series`, runs a config with a `[series]` table as separate `investigation_eval` runs, one directory per attempt. An append-only, fsynced `series.jsonl` records the plan (with the config's SHA-256), each start and each end.
- **Budget:** spending is re-derived before every attempt from each attempt's own attempt ledger, counting in-flight reservations. The run cap is what remains. There is no second ledger to keep in step.
- **Fail closed:**
  - no automatic reruns;
  - a restart is explicit (`--restart K`) and uses a new directory;
  - a killed process is recorded as `interrupted`;
  - a missing attempt directory, a changed config or a manifest that disagrees with its ledger is refused;
  - `investigation_eval` refuses a `[series]` config run on its own.
- **Aggregation:**
  - metrics are pooled from counts over the repetitions;
  - the paired cluster bootstrap resamples cases with all their repetitions and injection pairs together (`paired_bootstrap(..., digits=None)` for unrounded bounds);
  - the frozen §10 gates are compared exactly, with `Fraction`;
  - the result is `not_decided` unless every planned repetition completed consistently.
- **Pre-registration:** the rules are in `docs/experiments/M6-PREREGISTRATION.md`, committed before the held-out set is opened.

## Consequences

- **Kept as published:** historical runs and their records. New runs add `values_s` (unrounded latencies) to `latency.json` and a `series` block to the manifest. Rounded bootstrap output is the default.
- **Limits of the guard:** like `series_budget`, it is local, not a provider-side ceiling. A coordinated deletion of an attempt ledger together with its directory's records is detectable only as a missing directory.
- **What the rule costs:** an interrupted repetition costs a restart from the same budget. Below $0.30 remaining, no attempt starts, so a budget-exhausted series ends `not_decided` rather than partly scored.
