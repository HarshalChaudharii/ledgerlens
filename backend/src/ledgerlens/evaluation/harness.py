"""Extraction evaluation harness (EVALUATION sections 4, 8 and 9).

A run has two phases, kept apart on purpose:

1. **Predict.** Only document files are opened, each verified against the dataset manifest, and
   the provider receives only their bytes. Every call is checked against the budget first. An
   audit hook records every file opened in the process.
2. **Score.** Only now is ground truth opened (verified against its hashes and the dataset
   fingerprint) and scored with the provider-independent metrics.

Outputs go to a new, never-overwritten run directory (``evaluations/runs/`` is git-ignored):
``manifest.json``, ``metrics.json``, ``predictions.jsonl`` and ``scores.jsonl`` (primary
metrics), plus ``diagnostics.json`` and ``differences.jsonl`` (secondary diagnostics).
"""

import json
import math
import subprocess
import tempfile
import time
import tomllib
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from ledgerlens.evaluation.budget import (
    Budget,
    BudgetExceeded,
    Price,
    PricingTable,
    cost_usd,
    load_pricing,
)
from ledgerlens.evaluation.diagnostics import (
    DocumentDiagnostics,
    aggregate_diagnostics,
    diagnose,
)
from ledgerlens.evaluation.diagnostics import report_to_dict as diagnostics_to_dict
from ledgerlens.evaluation.extraction_metrics import (
    Counts,
    DocumentScore,
    ExtractionReport,
    aggregate,
    score_document,
)
from ledgerlens.evaluation.leakage import opened_under, perturbed_copy, record_opened_files
from ledgerlens.evaluation.openai_provider import EXTRACTION_SCHEMA, OpenAIProvider, make_client
from ledgerlens.evaluation.openai_provider import PROMPT as OPENAI_PROMPT
from ledgerlens.evaluation.openai_provider import PROMPT_VERSION as OPENAI_PROMPT_VERSION
from ledgerlens.evaluation.providers import (
    ExtractionProvider,
    ProviderError,
    ReplayProvider,
    RulesBaselineProvider,
    Usage,
)
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import validate_raw
from ledgerlens.synthetic.dataset import GROUND_TRUTH_DIR, dataset_fingerprint, sha256_hex

# --- configuration --------------------------------------------------------------------------


class RunConfig(BaseModel):
    """One experiment, read from a TOML file. Paths are relative to that file's directory."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    experiment: str = Field(pattern=r"^[a-z0-9][a-z0-9-]{0,63}$")
    dataset: str
    split: str
    provider: Literal["rules", "replay", "openai"]
    model: str
    prompt_version: str
    temperature: float | None = None
    budget_usd: str  # required: no run without an explicit cap
    pricing: str
    responses: str | None = None  # replay provider only
    output_dir: str = "../runs"
    # openai provider only (None: the provider's default)
    max_output_tokens: int | None = Field(default=None, gt=0, le=32_000)
    reasoning_effort: Literal["none", "minimal", "low", "medium", "high"] | None = None
    detail: Literal["low", "high", "auto"] | None = None

    @field_validator("budget_usd")
    @classmethod
    def _budget(cls, value: str) -> str:
        try:
            amount = Decimal(value)
        except InvalidOperation:
            raise ValueError("budget_usd must be a decimal string") from None
        if not amount.is_finite() or amount < 0:
            raise ValueError("budget_usd must be a finite non-negative amount")
        return value


def load_config(path: Path) -> RunConfig:
    return RunConfig.model_validate(tomllib.loads(path.read_text(encoding="utf-8")))


LIVE_PROVIDERS = frozenset({"openai"})


class LiveCallsNotAllowed(Exception):
    """A paid live-model run was requested without explicit permission (``--allow-live``)."""


def _openai_options(config: RunConfig) -> dict[str, Any]:
    options = {
        "max_output_tokens": config.max_output_tokens,
        "reasoning_effort": config.reasoning_effort,
        "detail": config.detail,
    }
    return {k: v for k, v in options.items() if v is not None}


def make_provider(config: RunConfig, base: Path) -> ExtractionProvider:
    options = _openai_options(config)
    if config.provider == "openai":
        if config.temperature is not None:
            raise ValueError("the openai provider does not take a temperature")
        if config.prompt_version != OPENAI_PROMPT_VERSION:  # checked before reading the key
            raise ValueError(f"the openai provider's prompt version is {OPENAI_PROMPT_VERSION!r}")
        return OpenAIProvider(make_client(), config.model, **options)
    if options:
        raise ValueError(f"{sorted(options)} apply only to the openai provider")
    if config.provider == "rules":
        provider = RulesBaselineProvider()
        if config.model != provider.model:
            raise ValueError(f"the rules provider's model is {provider.model!r}")
        return provider
    if config.responses is None:
        raise ValueError("the replay provider needs a responses file")
    return ReplayProvider.from_file(
        base / config.responses, model=config.model, prompt_version=config.prompt_version
    )


# --- dataset --------------------------------------------------------------------------------


@dataclass(frozen=True)
class Document:
    doc_id: str
    path: Path
    sha256: str


@dataclass(frozen=True)
class Dataset:
    root: Path
    seed: int | None
    sha256: str
    documents: tuple[Document, ...]
    ground_truth: tuple[tuple[str, Path, str], ...]  # (doc_id, path, sha256): scorer only


def load_dataset(root: Path) -> Dataset:
    """Read the manifest only. No document or ground-truth file is opened here."""
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    entries = manifest["documents"]
    return Dataset(
        root=root,
        seed=manifest.get("seed"),
        sha256=manifest["dataset_sha256"],
        documents=tuple(
            Document(e["id"], root / e["document"], e["document_sha256"]) for e in entries
        ),
        ground_truth=tuple(
            (e["id"], root / e["ground_truth"], e["ground_truth_sha256"]) for e in entries
        ),
    )


class IntegrityError(Exception):
    """A dataset file does not match its manifest hash."""


def _read_verified(path: Path, expected_sha256: str) -> bytes:
    data = path.read_bytes()
    if sha256_hex(data) != expected_sha256:
        raise IntegrityError(f"{path} does not match its manifest hash")
    return data


# --- phase 1: predict -----------------------------------------------------------------------


CostBasis = Literal["actual", "none", "estimated_upper_bound"]


@dataclass(frozen=True)
class Prediction:
    doc_id: str
    raw: Any
    error: str | None
    request_sha256: str | None
    latency_s: float
    usage: Usage
    cost_usd: Decimal
    cost_basis: CostBasis
    served_model: str | None = None  # the model id the provider reports having used


@dataclass
class PredictionRun:
    predictions: list[Prediction] = field(default_factory=list)
    opened_files: list[str] = field(default_factory=list)
    status: Literal["completed", "aborted_budget"] = "completed"
    budget_message: str | None = None
    estimated: Usage = field(default_factory=Usage)  # summed pre-call estimates


def _failed(
    doc_id: str, exc: Exception, latency: float, estimate: Usage, price: Price
) -> Prediction:
    """A failed call is recorded and scored as a failure, and charged by what is known."""
    if isinstance(exc, ProviderError) and exc.billing == "not_billed":
        return Prediction(
            doc_id, None, repr(exc), None, latency, Usage(), Decimal("0.000000"), "none"
        )
    if isinstance(exc, ProviderError) and exc.billing == "billed" and exc.usage is not None:
        usage = exc.usage
        return Prediction(
            doc_id, None, repr(exc), None, latency, usage, cost_usd(usage, price), "actual"
        )
    # Unknown billing (or an unexpected exception): charge the conservative pre-call estimate.
    return Prediction(
        doc_id,
        None,
        repr(exc),
        None,
        latency,
        Usage(),
        cost_usd(estimate, price),
        "estimated_upper_bound",
    )


def predict(
    dataset: Dataset, provider: ExtractionProvider, pricing: PricingTable, budget: Budget
) -> PredictionRun:
    """Phase 1. Raises BudgetExceeded *before any call* if the estimate exceeds the cap.

    Spending is checked before each call (against its estimate) and again after each charge,
    including the last call: a run whose actual spending exceeds the cap is ``aborted_budget``.
    """
    price = pricing.price(provider.model)
    run = PredictionRun()
    with record_opened_files() as opened:
        documents = [(d.doc_id, _read_verified(d.path, d.sha256)) for d in dataset.documents]
        usages = [provider.estimate(data) for _, data in documents]
        run.estimated = sum(usages, Usage())
        estimates = [cost_usd(usage, price) for usage in usages]
        budget.check(sum(estimates, Decimal("0")))  # whole-run estimate, before any call

        for (doc_id, data), usage, estimate in zip(documents, usages, estimates, strict=True):
            try:
                budget.check(estimate)
            except BudgetExceeded as exc:  # actual usage ran above the estimates
                run.status, run.budget_message = "aborted_budget", str(exc)
                break
            started = time.perf_counter()
            try:
                response = provider.extract(data)
            except Exception as exc:  # a provider failure is recorded and scored, not fatal
                prediction = _failed(doc_id, exc, time.perf_counter() - started, usage, price)
            else:
                prediction = Prediction(
                    doc_id,
                    response.raw,
                    None,
                    response.request_sha256,
                    time.perf_counter() - started,
                    response.usage,
                    cost_usd(response.usage, price),
                    "actual",
                    response.served_model,
                )
            run.predictions.append(prediction)
            budget.charge(prediction.cost_usd)
            if budget.exceeded():
                run.status = "aborted_budget"
                run.budget_message = (
                    f"spent {budget.spent_usd} USD exceeds the cap of {budget.cap_usd} USD"
                )
                break
    run.opened_files = opened
    return run


def label_perturbation_invariant(
    dataset: Dataset, provider: ExtractionProvider, pricing: PricingTable, cap_usd: Decimal
) -> bool:
    """Predictions and model-visible requests must not change when ground truth changes."""
    if not provider.deterministic:
        raise ValueError("the perturbation check runs only with deterministic providers")

    def fingerprint(run: PredictionRun) -> list[tuple[str, str | None, str, str | None]]:
        return [
            (p.doc_id, p.request_sha256, json.dumps(p.raw, sort_keys=True, default=str), p.error)
            for p in run.predictions
        ]

    original = predict(dataset, provider, pricing, Budget(cap_usd))
    with tempfile.TemporaryDirectory() as tmp:
        copy = load_dataset(perturbed_copy(dataset.root, Path(tmp), GROUND_TRUTH_DIR))
        perturbed = predict(copy, provider, pricing, Budget(cap_usd))
    return fingerprint(original) == fingerprint(perturbed)


CheckStatus = Literal["passed", "failed", "skipped"]
RunStatus = Literal["completed", "aborted_budget", "invalid_leakage"]

PERTURBATION_SKIPPED = (
    "nondeterministic live provider: model randomness would be indistinguishable from leakage; "
    "perturbation invariance is verified with deterministic replay/mock providers in tests"
)


def _check(status: CheckStatus, reason: str | None = None, **details: Any) -> dict[str, Any]:
    return {"status": status, "reason": reason, **details}


def leakage_checks(
    dataset: Dataset,
    run: PredictionRun,
    provider: ExtractionProvider,
    pricing: PricingTable,
    cap_usd: Decimal,
) -> dict[str, dict[str, Any]]:
    """Every required check is recorded as passed, failed or skipped: never a bare boolean."""
    violations = [
        Path(p).resolve().relative_to(dataset.root.resolve()).as_posix()
        for p in opened_under(run.opened_files, dataset.root / GROUND_TRUTH_DIR)
    ]
    untouched = (
        _check("failed", "scorer-only files were opened during prediction", paths=violations)
        if violations
        else _check("passed")
    )
    if not provider.deterministic:
        perturbation = _check("skipped", PERTURBATION_SKIPPED)
    elif label_perturbation_invariant(dataset, provider, pricing, cap_usd):
        perturbation = _check("passed")
    else:
        perturbation = _check("failed", "predictions or requests changed when labels changed")
    return {
        "scorer_only_paths_untouched": untouched,
        "label_perturbation_invariant": perturbation,
    }


def run_status(run: PredictionRun, checks: dict[str, dict[str, Any]]) -> RunStatus:
    """A failed leakage check invalidates the run, whatever else happened."""
    if any(c["status"] == "failed" for c in checks.values()):
        return "invalid_leakage"
    return run.status


# --- phase 2: score -------------------------------------------------------------------------


def load_verified_gold(dataset: Dataset, *, verify_documents: bool = False) -> dict[str, Invoice]:
    """Scorer side only: verify ground truth (and optionally documents) against the manifest
    hashes and the dataset fingerprint, then return the printed ``invoice`` part per document."""
    hashes = {}
    for document in dataset.documents:
        if verify_documents:
            _read_verified(document.path, document.sha256)
        hashes[document.path.relative_to(dataset.root).as_posix()] = document.sha256
    golds: dict[str, Invoice] = {}
    for doc_id, path, expected in dataset.ground_truth:
        truth = json.loads(_read_verified(path, expected))
        golds[doc_id] = Invoice.model_validate(truth["invoice"])  # printed values only
        hashes[path.relative_to(dataset.root).as_posix()] = expected
    if dataset_fingerprint(hashes) != dataset.sha256:
        raise IntegrityError("the manifest's file hashes do not reproduce its dataset_sha256")
    return golds


def parse_prediction(prediction: Prediction) -> Invoice | None:
    """The prediction as a validated Invoice, or None (provider error or schema failure)."""
    return None if prediction.error else validate_raw(prediction.raw)[0]


def score(dataset: Dataset, run: PredictionRun) -> tuple[ExtractionReport, list[DocumentScore]]:
    """Phase 2: verify ground truth and the dataset fingerprint, then score every document."""
    golds = load_verified_gold(dataset)
    scores = [
        score_document(p.doc_id, golds[p.doc_id], parse_prediction(p)) for p in run.predictions
    ]
    return aggregate(scores), scores


def diagnose_run(dataset: Dataset, run: PredictionRun) -> list[DocumentDiagnostics]:
    """Secondary diagnostics (reported separately from the primary metrics)."""
    golds = load_verified_gold(dataset)
    return [diagnose(p.doc_id, golds[p.doc_id], parse_prediction(p)) for p in run.predictions]


# --- run ------------------------------------------------------------------------------------


def percentile(values: Sequence[float], p: float) -> float | None:
    """Nearest-rank percentile (deterministic, no interpolation)."""
    if not values:
        return None
    ordered = sorted(values)
    return ordered[max(0, math.ceil(p / 100 * len(ordered)) - 1)]


def _git_state(directory: Path) -> dict[str, Any]:
    def git(*args: str) -> str:
        return subprocess.run(  # noqa: S603 - fixed git arguments, no user input
            ["git", *args],  # noqa: S607 - git resolved from PATH, as in development
            cwd=directory,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()

    try:
        return {
            "git_commit": git("rev-parse", "HEAD"),
            "git_dirty": bool(git("status", "--porcelain")),
        }
    except (OSError, subprocess.CalledProcessError):
        return {"git_commit": None, "git_dirty": None}


def _counts(c: Counts) -> dict[str, Any]:
    return {
        "tp": c.tp,
        "fp": c.fp,
        "fn": c.fn,
        "precision": c.precision,
        "recall": c.recall,
        "f1": c.f1,
    }


def report_to_dict(report: ExtractionReport) -> dict[str, Any]:
    return {
        "documents": report.documents,
        "header": _counts(report.header),
        "header_by_field": {k: _counts(v) for k, v in report.header_by_field.items()},
        "lines": _counts(report.lines),
        "line_field_accuracy": {
            k: {"correct": v.correct, "total": v.total, "accuracy": v.accuracy}
            for k, v in report.line_fields.items()
        },
        "total_exact_match_rate": report.total_exact_match_rate,
        "document_exact_match_rate": report.document_exact_match_rate,
        "schema_failure_rate": report.schema_failure_rate,
        "validation_outcomes": report.validation_outcomes,
    }


def _json_file(value: dict[str, Any]) -> bytes:
    # Bytes, not write_text: write_text would emit CRLF on Windows, so outputs would differ by OS.
    return (json.dumps(value, indent=2, sort_keys=True) + "\n").encode()


def _jsonl(rows: Sequence[dict[str, Any]]) -> bytes:
    return "".join(json.dumps(r, sort_keys=True, default=str) + "\n" for r in rows).encode()


def _provider_settings(provider: ExtractionProvider) -> dict[str, Any]:
    if isinstance(provider, OpenAIProvider):
        return {
            "max_output_tokens": provider.max_output_tokens,
            "reasoning_effort": provider.reasoning_effort,
            "detail": provider.detail,
            # Prove that compared runs used the identical prompt and output schema.
            "prompt_sha256": sha256_hex(OPENAI_PROMPT.encode()),
            "schema_sha256": sha256_hex(
                json.dumps(EXTRACTION_SCHEMA, sort_keys=True, separators=(",", ":")).encode()
            ),
        }
    return {}


def run_experiment(config_path: Path, *, allow_live: bool = False) -> Path:
    """Run one configured experiment end to end. Returns the new run directory.

    A live (paid) provider runs only with ``allow_live=True``; the check comes before any
    client is created or any key is read.
    """
    base = config_path.parent
    config = load_config(config_path)
    if config.provider in LIVE_PROVIDERS and not allow_live:
        raise LiveCallsNotAllowed(
            f"provider {config.provider!r} makes paid calls: pass --allow-live to run it"
        )
    provider = make_provider(config, base)
    pricing = load_pricing(base / config.pricing)
    cap = Decimal(config.budget_usd)
    dataset = load_dataset(base / config.dataset)

    started_at = datetime.now(UTC)
    run_dir = base / config.output_dir / f"{started_at:%Y%m%dT%H%M%SZ}-{config.experiment}"

    clock = time.perf_counter()
    run = predict(dataset, provider, pricing, Budget(cap))  # BudgetExceeded: nothing written
    duration = time.perf_counter() - clock
    run_dir.mkdir(parents=True, exist_ok=False)  # never overwrite an earlier run
    checks = leakage_checks(dataset, run, provider, pricing, cap)
    status = run_status(run, checks)

    total_usage = sum((p.usage for p in run.predictions), Usage())
    errors = [p for p in run.predictions if p.error]
    served = sorted({p.served_model for p in run.predictions if p.served_model})
    manifest: dict[str, Any] = {
        "experiment": config.experiment,
        "status": status,
        **_git_state(base),
        "dataset": {
            "name": dataset.root.parent.name,
            "version": dataset.root.name,
            "sha256": dataset.sha256,
            "split": config.split,
        },
        "config_file": config_path.name,
        "seed": dataset.seed,
        "model": {
            "provider": provider.name,
            "model": provider.model,
            "temperature": config.temperature,
            "served_models": served,
        },
        "provider_settings": _provider_settings(provider),
        "prompt_version": provider.prompt_version,
        "pricing_table": f"{config.pricing}@{pricing.version}",
        "started_at": started_at.isoformat(),
        "duration_s": round(duration, 3),
        "documents_attempted": len(run.predictions),
        "provider_errors": len(errors),
        "latency_s": {
            "p50": percentile([p.latency_s for p in run.predictions], 50),
            "p95": percentile([p.latency_s for p in run.predictions], 95),
        },
        "tokens": {"input": total_usage.input_tokens, "output": total_usage.output_tokens},
        "estimated_tokens": {
            "input": run.estimated.input_tokens,
            "output": run.estimated.output_tokens,
        },
        "cost_usd": str(sum((p.cost_usd for p in run.predictions), Decimal("0"))),
        "cost_unconfirmed_usd": str(
            sum(
                (p.cost_usd for p in run.predictions if p.cost_basis == "estimated_upper_bound"),
                Decimal("0.000000"),
            )
        ),
        "budget_usd": config.budget_usd,
        "budget_message": run.budget_message,
        "leakage_checks": checks,
    }

    (run_dir / "predictions.jsonl").write_bytes(
        _jsonl([{**asdict(p), "usage": asdict(p.usage)} for p in run.predictions])
    )
    if status == "completed":  # benchmark metrics only for a valid, complete run
        report, scores = score(dataset, run)
        (run_dir / "metrics.json").write_bytes(_json_file(report_to_dict(report)))
        (run_dir / "scores.jsonl").write_bytes(
            _jsonl(
                [
                    {
                        "doc_id": s.doc_id,
                        "schema_failure": s.schema_failure,
                        "header": asdict(s.header),
                        "lines": asdict(s.lines),
                        "total_match": s.total_match,
                        "exact_match": s.exact_match,
                        "validation_outcome": s.validation_outcome,
                    }
                    for s in scores
                ]
            )
        )
        diagnostics = diagnose_run(dataset, run)
        (run_dir / "diagnostics.json").write_bytes(
            _json_file(diagnostics_to_dict(aggregate_diagnostics(diagnostics)))
        )
        (run_dir / "differences.jsonl").write_bytes(
            _jsonl(
                [
                    {"doc_id": d.doc_id, **asdict(diff)}
                    for d in diagnostics
                    for diff in d.differences
                ]
            )
        )
    (run_dir / "manifest.json").write_bytes(_json_file(manifest))
    return run_dir
