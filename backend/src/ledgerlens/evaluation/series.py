"""Run a planned series of extraction runs (M2 step 7: the amount-formatting experiment).

    uv run python -m ledgerlens.evaluation.series --config CONFIG --phase pilot --dry-run
    uv run python -m ledgerlens.evaluation.series --config CONFIG --phase pilot --allow-live

The **plan** is a pure function of the series config: every (model, round, pipeline, format) run,
the order runs execute in, and the order of invoices within each run. Each round holds all six
conditions of a model. The ``pilot`` phase is round 1 of every model, shuffled together; the
``repeats`` phase is the remaining rounds, each round shuffled on its own. Every shuffle uses its
own random stream derived from ``order_seed`` and a fixed label, so the plan never depends on
what ran before. ``plan.json`` is written once; a later invocation must compute the same plan.

**Replacements.** A run whose process died mid-run (started, never ended) cannot be resumed: its
call ids are spent. The config may list it under ``replacements``; the plan then appends one run,
``<run_id>-rerun``, with the same condition, round and invoice order. The plan may grow only by
such appended runs: the old ``plan.json`` is kept as ``plan-<sha>.json``. A replacement is refused
unless the original really was interrupted.

**Execution** (``--allow-live``) runs one phase. Each run goes through the normal harness (its
own cap, leakage checks, outputs) with every paid call reserved and settled in the series
ledger (``series_budget``). ``runs.jsonl`` records each run's start and end. Before any call, the
ledger is reconciled against those records and the saved predictions (``reconcile``): if they
show spending the ledger lacks, nothing runs. A run that has
started is never started again, even after a crash: there are no retries. The series stops at
the first run that is not ``completed`` or whose every call failed, or when the ledger refuses a
call. ``--dry-run`` makes no call and reads no key: it prints the plan and the cost upper bounds.

Exit codes: 0 phase finished (or dry run); 3 the series stopped early; 5 live calls without
``--allow-live``; 6 the phase may not start yet (the pilot must have finished first); 7 the
ledger is damaged or does not reconcile with the run records (no call made).
"""

import argparse
import hashlib
import json
import random
import sys
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

import openai
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ledgerlens.evaluation.budget import BudgetExceeded, cost_usd, load_pricing
from ledgerlens.evaluation.harness import (
    PARTIAL_PREDICTIONS,
    LiveCallsNotAllowed,
    RunConfig,
    execute,
    load_dataset,
    read_verified,
)
from ledgerlens.evaluation.openai_provider import (
    PROMPTS,
    Detail,
    OpenAIProvider,
    estimate_usage,
    make_client,
)
from ledgerlens.evaluation.providers import Usage
from ledgerlens.evaluation.series_budget import LedgerError, SeriesLedger

Phase = Literal["pilot", "repeats"]
PHASES: tuple[Phase, ...] = ("pilot", "repeats")
PIPELINES = ("A", "B")
IMAGE_TOKENS_PER_PAGE = 4000  # as OpenAIProvider's default bound


def _usd(value: str) -> str:
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError("must be a decimal string") from None
    if not amount.is_finite() or amount <= 0:
        raise ValueError("must be a finite positive amount")
    return value


class SeriesModel(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    label: str = Field(pattern=r"^[a-z0-9]{1,12}$")
    model: str
    repeats: int = Field(ge=1, le=10)
    run_cap_usd: str

    @field_validator("run_cap_usd")
    @classmethod
    def _cap(cls, value: str) -> str:
        return _usd(value)


class SeriesConfig(BaseModel):
    """A series, read from TOML. Paths are relative to the config file's directory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,40}$")
    dataset: str  # the directory holding one dataset per amount format
    formats: tuple[str, ...]
    pipelines: dict[str, str]  # "A"/"B" -> prompt version
    split: str
    pricing: str
    order_seed: int
    series_limit_usd: str
    output_dir: str
    max_output_tokens: int = Field(gt=0, le=32_000)
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high"]
    detail: Detail
    models: tuple[SeriesModel, ...] = Field(min_length=1)
    replacements: tuple[str, ...] = ()  # interrupted run ids to run again as "<id>-rerun"

    @field_validator("series_limit_usd")
    @classmethod
    def _limit(cls, value: str) -> str:
        return _usd(value)

    @field_validator("formats")
    @classmethod
    def _formats(cls, value: tuple[str, ...]) -> tuple[str, ...]:
        if not value or len(set(value)) != len(value):
            raise ValueError("formats must be distinct and non-empty")
        return value

    @field_validator("pipelines")
    @classmethod
    def _pipelines(cls, value: dict[str, str]) -> dict[str, str]:
        if sorted(value) != list(PIPELINES) or any(v not in PROMPTS for v in value.values()):
            raise ValueError(f"pipelines must map A and B to prompt versions in {sorted(PROMPTS)}")
        return value


def load_series_config(path: Path) -> SeriesConfig:
    return SeriesConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))


# --- the plan -------------------------------------------------------------------------------


@dataclass(frozen=True)
class PlannedRun:
    position: int  # 1-based execution position in the whole series
    run_id: str  # e.g. "mini-r2-b3"
    phase: Phase
    round: int
    model_label: str
    model: str
    pipeline: str  # "A" or "B"
    amount_format: str
    condition: str  # e.g. "B3": pipeline + 1-based format index
    prompt_version: str
    run_cap_usd: str
    document_order: tuple[str, ...]
    replaces: str | None = None  # the interrupted run this one replaces


def _rng(seed: int, label: str) -> random.Random:
    digest = hashlib.sha256(f"{seed}/{label}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))  # noqa: S311 - experiment order


def base_ids(config: SeriesConfig, base: Path) -> list[str]:
    manifest = json.loads((base / config.dataset / "manifest.json").read_text(encoding="utf-8"))
    ids: list[str] = manifest["base_ids"]
    return ids


def plan(config: SeriesConfig, ids: list[str]) -> tuple[PlannedRun, ...]:
    def runs_for(model: SeriesModel, round_: int) -> list[dict[str, Any]]:
        return [
            {
                "run_id": f"{model.label}-r{round_}-{pipeline.lower()}{index}",
                "phase": "pilot" if round_ == 1 else "repeats",
                "round": round_,
                "model_label": model.label,
                "model": model.model,
                "pipeline": pipeline,
                "amount_format": fmt,
                "condition": f"{pipeline}{index}",
                "prompt_version": config.pipelines[pipeline],
                "run_cap_usd": model.run_cap_usd,
            }
            for pipeline in PIPELINES
            for index, fmt in enumerate(config.formats, start=1)
        ]

    pilot = [run for m in config.models for run in runs_for(m, 1)]
    _rng(config.order_seed, "rounds/pilot").shuffle(pilot)
    ordered = pilot
    for round_ in range(2, max(m.repeats for m in config.models) + 1):
        runs = [run for m in config.models if m.repeats >= round_ for run in runs_for(m, round_)]
        _rng(config.order_seed, f"rounds/{round_}").shuffle(runs)
        ordered += runs
    for original in config.replacements:
        match = [run for run in ordered if run["run_id"] == original]
        if not match:
            raise ValueError(f"replacement {original!r} is not a planned run")
        ordered.append({**match[0], "run_id": f"{original}-rerun", "replaces": original})
    result = []
    for position, run in enumerate(ordered, start=1):
        order = list(ids)
        # A replacement keeps its original's invoice order.
        label = run.get("replaces") or run["run_id"]
        _rng(config.order_seed, f"documents/{label}").shuffle(order)
        result.append(PlannedRun(position=position, document_order=tuple(order), **run))
    return tuple(result)


def plan_json(planned: tuple[PlannedRun, ...]) -> bytes:
    rows = [
        {
            **{k: v for k, v in asdict(p).items() if k != "replaces" or v is not None},
            "document_order": list(p.document_order),
        }
        for p in planned
    ]
    return (json.dumps(rows, indent=2, sort_keys=True) + "\n").encode()


def run_config(config: SeriesConfig, run: PlannedRun) -> RunConfig:
    return RunConfig(
        experiment=f"{config.experiment}-{run.run_id}",
        dataset=f"{config.dataset}/{run.amount_format}",
        split=config.split,
        provider="openai",
        model=run.model,
        prompt_version=run.prompt_version,
        budget_usd=run.run_cap_usd,
        pricing=config.pricing,
        max_output_tokens=config.max_output_tokens,
        reasoning_effort=config.reasoning_effort,
        detail=config.detail,
    )


# --- cost upper bounds (no calls, no key) ---------------------------------------------------


def estimate_runs(
    config: SeriesConfig, base: Path, planned: tuple[PlannedRun, ...]
) -> dict[str, Decimal]:
    """Upper-bound cost per run, from the provider's estimate on the actual documents."""
    pricing = load_pricing(base / config.pricing)
    usage: dict[tuple[str, str, str], Usage] = {}  # (format, prompt version, doc) -> estimate
    for run in planned:
        dataset = load_dataset(base / config.dataset / run.amount_format)
        for d in dataset.documents:
            key = (run.amount_format, run.prompt_version, d.doc_id)
            if key not in usage:
                usage[key] = estimate_usage(
                    read_verified(d.path, d.sha256),
                    run.prompt_version,
                    max_output_tokens=config.max_output_tokens,
                    image_tokens_per_page=IMAGE_TOKENS_PER_PAGE,
                )
    return {
        run.run_id: sum(
            (
                cost_usd(
                    usage[(run.amount_format, run.prompt_version, d)], pricing.price(run.model)
                )
                for d in run.document_order
            ),
            Decimal("0"),
        )
        for run in planned
    }


# --- execution ------------------------------------------------------------------------------


class PhaseNotReady(Exception):
    """The repeats phase needs a pilot whose every run completed with usable calls."""


def pilot_issues(
    series_dir: Path, planned: tuple[PlannedRun, ...], events: list[dict[str, Any]]
) -> list[str]:
    """Why the pilot does not count as successfully finished (empty when it does).

    Each pilot run needs an end event with a run directory whose manifest says ``completed``
    and in which at least one call succeeded. An end event alone is not enough.
    """
    ends = {e["run_id"]: e for e in events if e["event"] == "end"}
    problems = []
    for run in (p for p in planned if p.phase == "pilot"):
        end = ends.get(run.run_id)
        if end is None:
            problems.append(f"{run.run_id} has not finished")
            continue
        if not end.get("run_dir"):
            problems.append(f"{run.run_id} made no run ({end.get('status')})")
            continue
        manifest_file = series_dir / end["run_dir"] / "manifest.json"
        if not manifest_file.exists():
            problems.append(f"{run.run_id} has no manifest")
            continue
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        if manifest["status"] != "completed":
            problems.append(f"{run.run_id} is {manifest['status']}")
        elif manifest["provider_errors"] >= manifest["documents_attempted"]:
            problems.append(f"{run.run_id}: every call failed")
    return problems


def reconcile(series_dir: Path, events: list[dict[str, Any]], ledger: SeriesLedger) -> list[str]:
    """Where the run records show spending the ledger does not (empty when they agree).

    The ledger can be cut short at a line boundary and still parse, down to its header alone,
    which would reset spending. The run records are an independent copy of what was spent:

    - every call in a finished run's ``predictions.jsonl`` must be settled in the ledger at the
      same cost and cost basis, and their sum must equal the run manifest's ``cost_usd``;
    - a run that started but never finished must have left calls in the ledger. If it was
      started with a journal (``"journal": true`` in its start event), every call in its
      ``predictions.partial.jsonl`` must be in the ledger (settled at the same cost, or still
      reserved), and every call the ledger settled for it must be in the journal: the harness
      writes the journal before it settles. A run started before journals existed (the one
      interrupted M2 step 7 run) can only be checked for having any ledger entry;
    - every run directory, and every ledger call, must belong to a run that ``runs.jsonl``
      records as started (else ``runs.jsonl`` itself was cut short).
    """
    problems: list[str] = []
    started = {e["run_id"] for e in events if e["event"] == "start"}
    journaled = {e["run_id"] for e in events if e["event"] == "start" and e.get("journal")}
    ends = {e["run_id"]: e for e in events if e["event"] == "end"}
    settled = ledger.settled
    for run_id in sorted(started):
        end = ends.get(run_id)
        if end is None:
            if not any(c.startswith(f"{run_id}/") for c in ledger.call_ids):
                problems.append(f"{run_id} started, never finished, and has no ledger entries")
            elif run_id in journaled:
                problems += _reconcile_journal(series_dir / "runs" / run_id, run_id, ledger)
            continue
        if not end.get("run_dir"):
            continue  # refused before any call
        run_dir = series_dir / end["run_dir"]
        predictions_file = run_dir / "predictions.jsonl"
        manifest_file = run_dir / "manifest.json"
        if not predictions_file.exists() or not manifest_file.exists():
            problems.append(f"{run_id}: run records are missing")
            continue
        total = Decimal("0")
        for line in predictions_file.read_text(encoding="utf-8").splitlines():
            prediction = json.loads(line)
            call_id = f"{run_id}/{prediction['doc_id']}"
            cost = Decimal(prediction["cost_usd"])
            total += cost
            if call_id not in settled:
                problems.append(f"{call_id}: in the run records but not settled in the ledger")
            elif settled[call_id] != (cost, prediction["cost_basis"]):
                problems.append(f"{call_id}: the ledger and the run records disagree on cost")
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        if Decimal(manifest["cost_usd"]) != total:
            problems.append(f"{run_id}: manifest cost differs from its predictions")
    runs_root = series_dir / "runs"
    if runs_root.exists():
        problems += [
            f"run directory {d.name} has no start record"
            for d in sorted(runs_root.iterdir())
            if d.is_dir() and d.name not in started
        ]
    orphans = sorted({c.split("/", 1)[0] for c in ledger.call_ids} - started)
    problems += [f"ledger has calls for {r}, which has no start record" for r in orphans]
    return problems


def _reconcile_journal(run_dir: Path, run_id: str, ledger: SeriesLedger) -> list[str]:
    """An interrupted run's journal against the ledger, in both directions."""
    journal = run_dir / PARTIAL_PREDICTIONS
    rows = (
        [json.loads(line) for line in journal.read_text(encoding="utf-8").splitlines() if line]
        if journal.exists()
        else []
    )
    settled = ledger.settled
    reserved = set(ledger.unsettled)
    problems = []
    recorded = set()
    for row in rows:
        call_id = f"{run_id}/{row['doc_id']}"
        recorded.add(call_id)
        if call_id in settled:
            if settled[call_id] != (Decimal(row["cost_usd"]), row["cost_basis"]):
                problems.append(f"{call_id}: the ledger and the journal disagree on cost")
        elif call_id not in reserved:  # a crash between journal and settle leaves a reservation
            problems.append(f"{call_id}: in the journal but not in the ledger")
    problems += [
        f"{c}: settled in the ledger but missing from the journal"
        for c in sorted(settled)
        if c.startswith(f"{run_id}/") and c not in recorded
    ]
    return problems


def _events(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line]


def _append(path: Path, entry: dict[str, Any]) -> None:
    line = json.dumps({**entry, "at": datetime.now(UTC).isoformat()}, sort_keys=True) + "\n"
    with path.open("ab") as handle:
        handle.write(line.encode())


@dataclass(frozen=True)
class PhaseResult:
    executed: tuple[str, ...]
    skipped: tuple[str, ...]  # already started earlier: never re-run
    stopped: str | None  # why the series stopped early, if it did
    ledger: dict[str, Any]


def run_phase(
    config_path: Path,
    phase: Phase,
    *,
    allow_live: bool = False,
    client_factory: Callable[[], openai.OpenAI] = make_client,
) -> PhaseResult:
    if not allow_live:
        raise LiveCallsNotAllowed("a series makes paid calls: pass --allow-live to run it")
    base = config_path.parent
    config = load_series_config(config_path)
    planned = plan(config, base_ids(config, base))
    series_dir = base / config.output_dir
    plan_sha256 = hashlib.sha256(plan_json(planned)).hexdigest()

    events_file = series_dir / "runs.jsonl"
    events = _events(events_file)
    started = {e["run_id"] for e in events if e["event"] == "start"}
    ended = {e["run_id"] for e in events if e["event"] == "end"}
    for run in planned:
        interrupted = run.replaces in started and run.replaces not in ended
        if run.replaces and run.run_id not in started and not interrupted:
            raise ValueError(
                f"{run.run_id}: {run.replaces} was not interrupted (started, never ended), "
                "so it may not be replaced"
            )
    if phase == "repeats":
        pilot_problems = pilot_issues(series_dir, planned, events)
        if pilot_problems:
            raise PhaseNotReady(
                "the pilot must have completed successfully: " + "; ".join(pilot_problems)
            )

    plan_file = series_dir / "plan.json"
    archive: Path | None = None
    if plan_file.exists():
        old = plan_file.read_bytes()
        if old != plan_json(planned):
            old_rows, new_rows = json.loads(old), json.loads(plan_json(planned))
            appended = new_rows[len(old_rows) :]
            if new_rows[: len(old_rows)] != old_rows or not all(
                r.get("replaces") for r in appended
            ):
                raise ValueError(f"{plan_file} differs from the plan this config gives now")
            # Grown only by replacement runs: the old plan is kept (written below).
            archive = series_dir / f"plan-{hashlib.sha256(old).hexdigest()[:12]}.json"

    # A new ledger only for a series with no execution record at all.
    new_series = not events and not (series_dir / "runs").exists()
    ledger = SeriesLedger.open(
        series_dir / "ledger.jsonl", Decimal(config.series_limit_usd), new_series=new_series
    )
    problems = reconcile(series_dir, events, ledger)
    if problems:
        raise LedgerError(
            "the ledger does not reconcile with the run records: " + "; ".join(problems)
        )
    # Every check passed: only now is anything written.
    series_dir.mkdir(parents=True, exist_ok=True)
    if archive is not None:
        archive.write_bytes(plan_file.read_bytes())
    if archive is not None or not plan_file.exists():
        plan_file.write_bytes(plan_json(planned))
    client: openai.OpenAI | None = None
    executed, skipped = [], []
    stopped = None
    for run in (p for p in planned if p.phase == phase):
        if run.run_id in started:
            skipped.append(run.run_id)
            continue
        client = client or client_factory()
        options: dict[str, Any] = {
            "max_output_tokens": config.max_output_tokens,
            "reasoning_effort": config.reasoning_effort,
            "detail": config.detail,
        }
        provider = OpenAIProvider(client, run.model, prompt_version=run.prompt_version, **options)
        provenance = {
            "series": config.experiment,
            "plan_sha256": plan_sha256,
            "order_seed": config.order_seed,
            **{k: v for k, v in asdict(run).items() if k != "document_order"},
        }
        _append(events_file, {"event": "start", "run_id": run.run_id, "journal": True})
        try:
            run_dir = execute(
                run_config(config, run),
                base,
                config_file=config_path.name,
                allow_live=True,
                order=run.document_order,
                ledger=ledger,
                run_dir=series_dir / "runs" / run.run_id,
                series=provenance,
                provider=provider,
            )
        except BudgetExceeded as exc:  # the run's own estimate exceeded its cap: no call made
            _append(events_file, {"event": "end", "run_id": run.run_id, "status": "not_run"})
            stopped = f"{run.run_id}: {exc}"
            break
        executed.append(run.run_id)
        manifest = json.loads((run_dir / "manifest.json").read_text(encoding="utf-8"))
        _append(
            events_file,
            {
                "event": "end",
                "run_id": run.run_id,
                "status": manifest["status"],
                "run_dir": run_dir.relative_to(series_dir).as_posix(),
                "cost_usd": manifest["cost_usd"],
            },
        )
        if manifest["status"] != "completed":
            stopped = f"{run.run_id}: {manifest['status']}: {manifest['budget_message']}"
            break
        if manifest["provider_errors"] == manifest["documents_attempted"]:
            stopped = f"{run.run_id}: every call failed"
            break
    return PhaseResult(tuple(executed), tuple(skipped), stopped, ledger.summary())


# --- command line ---------------------------------------------------------------------------


def dry_run(config_path: Path, phase: Phase) -> str:
    base = config_path.parent
    config = load_series_config(config_path)
    planned = plan(config, base_ids(config, base))
    estimates = estimate_runs(config, base, planned)
    lines = [
        f"series {config.experiment}: {len(planned)} runs; limit {config.series_limit_usd} USD",
        "pos  run            phase    condition  format     model           upper bound USD",
    ]
    for run in planned:
        flag = "  > run cap!" if estimates[run.run_id] > Decimal(run.run_cap_usd) else ""
        lines.append(
            f"{run.position:>3}  {run.run_id:<14} {run.phase:<8} {run.condition:<10} "
            f"{run.amount_format:<10} {run.model:<15} {estimates[run.run_id]}{flag}"
        )
    for name in PHASES:
        total = sum((estimates[p.run_id] for p in planned if p.phase == name), Decimal("0"))
        calls = sum(len(p.document_order) for p in planned if p.phase == name)
        lines.append(f"phase {name}: {calls} calls, upper bound {total} USD")
    lines.append(f"selected phase: {phase} (dry run: no call made, no key read)")
    lines.append(f"series state: {series_state(base / config.output_dir, config)}")
    return "\n".join(lines)


def series_state(series_dir: Path, config: SeriesConfig) -> str:
    """Read-only: what the ledger holds and whether it reconciles with the run records."""
    ledger_file = series_dir / "ledger.jsonl"
    if not ledger_file.exists():
        if (series_dir / "runs").exists() or (series_dir / "runs.jsonl").exists():
            return "LEDGER MISSING although runs exist: a live phase would refuse"
        return "none yet (new series)"
    try:
        ledger = SeriesLedger.open(ledger_file, Decimal(config.series_limit_usd))
    except LedgerError as exc:
        return f"LEDGER REFUSED: {exc}"
    problems = reconcile(series_dir, _events(series_dir / "runs.jsonl"), ledger)
    summary = ledger.summary()
    verdict = "reconciles with the run records" if not problems else "DOES NOT RECONCILE: "
    return (
        f"{summary['calls']} calls, {summary['confirmed_usd']} USD confirmed + "
        f"{summary['unconfirmed_usd']} USD unconfirmed; {verdict}{'; '.join(problems)}"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m ledgerlens.evaluation.series",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--phase", choices=PHASES, required=True)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true", help="plan and cost only; no calls")
    mode.add_argument("--allow-live", action="store_true", help="permit paid model calls")
    args = parser.parse_args(argv)
    if args.dry_run:
        print(dry_run(args.config, args.phase))
        return 0
    try:
        result = run_phase(args.config, args.phase, allow_live=args.allow_live)
    except LiveCallsNotAllowed as exc:  # pragma: no cover - argparse requires a mode
        print(f"refused: {exc}", file=sys.stderr)
        return 5
    except PhaseNotReady as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 6
    except LedgerError as exc:
        print(f"refused, no call made: {exc}", file=sys.stderr)
        return 7
    print(f"executed: {', '.join(result.executed) or '-'}")
    print(f"skipped (already started): {', '.join(result.skipped) or '-'}")
    print(f"series ledger: {result.ledger}")
    if result.stopped:
        print(f"series stopped: {result.stopped}", file=sys.stderr)
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
