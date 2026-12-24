"""Investigation evaluation (M5; EVALUATION §4, §5 "Agent investigation", §7, §8).

Procedure:
1. **Verify the dataset** before any prediction: it must rebuild byte for byte from its specs,
   and the manifest's file hashes and fingerprint must match the files.
2. **Load** (audited): only the runtime files: ``world/*.json`` and ``corpus/contracts.json``.
   Detection (M3 ``detect``) runs on each subject invoice to produce the runtime exceptions.
3. **Index** the corpus (audited: only the verified model files may be opened).
4. **Investigate** every case under each configuration A, B, C (audited the same way; the run's
   own journal is the only extra path). Raw outputs and traces are journaled before validation.
5. **Score** against ``expected/`` (read only after the audited phases).

The perturbation check (``label_perturbation_invariant``) runs the prediction phase on a copy
whose expected files are perturbed: model-visible request hashes and predictions must be
identical. It runs only with a deterministic provider.

Mock results verify behaviour; they cannot show which workflow is better (ADR-0010).

    python -m ledgerlens.evaluation.investigation_eval --config FILE --out DIR [--allow-live]
"""

import argparse
import itertools
import json
import os
import platform
import random
import sys
import tempfile
import tomllib
from collections import Counter
from collections.abc import Callable, Iterable, Sequence
from dataclasses import asdict, dataclass, replace
from datetime import date
from decimal import Decimal, localcontext
from pathlib import Path
from typing import IO, Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from ledgerlens.db.engine import make_engine
from ledgerlens.db.models import ContractVersion
from ledgerlens.evaluation.budget import (
    Budget,
    BudgetExceeded,
    Price,
    PricingTable,
    cost_usd,
    load_pricing,
)
from ledgerlens.evaluation.harness import _git_state, _json_file, percentile
from ledgerlens.evaluation.leakage import _perturb, record_opened_files
from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.evaluation.reference_check import reference_problems
from ledgerlens.extraction.schema import Invoice
from ledgerlens.investigation.evidence import normalise
from ledgerlens.investigation.prompts import AgentRequest
from ledgerlens.investigation.protocol import HISTORICAL, Protocol, protocol
from ledgerlens.investigation.providers import AgentProvider, MockAgentProvider, ModelTurn
from ledgerlens.investigation.runner import CONFIG_NAMES, ConfigName, Limits, investigate_case
from ledgerlens.investigation.schema import LABELS, Recommendation
from ledgerlens.investigation.search import ContractSearch, RetrieverSearch
from ledgerlens.investigation.tools import CaseContext
from ledgerlens.investigation.versions import ContractMeta
from ledgerlens.matching.match import detect
from ledgerlens.retrieval.embeddings import Embedder, FastEmbedEmbedder, HashEmbedder
from ledgerlens.retrieval.store import ContractRecord, Retriever, index_contracts
from ledgerlens.synthetic import investigations
from ledgerlens.synthetic.dataset import dataset_fingerprint, sha256_hex
from ledgerlens.synthetic.scenarios import load_world_file

EVALUATIONS_DIR = Path(__file__).resolve().parents[4] / "evaluations"
ROUNDING_RULE = "per request, 6 decimal places, ROUND_HALF_UP"
OPERATIONAL = ("budget", "schema", "provider")
SCORING_VERSION = "scoring-v1"
# v2: selective accuracy over every issued answer; wrong accepted (raw, before overrides) and
# wrong final recommendations counted directly; injected-pair final-decision differences; and
# answer-key references flagged by reference_check excluded from claim correctness
SCORING_V2 = "scoring-v2"


class LeakageError(Exception):
    """The system under test opened a scorer-side or unexpected file."""


def _audit(opened: list[str], allowed: frozenset[Path], phase: str) -> None:
    unexpected = sorted({p for p in opened if Path(p).resolve() not in allowed})
    if unexpected:
        raise LeakageError(f"{phase} opened scorer-side or unexpected files: {unexpected[:5]}")


# --- dataset -------------------------------------------------------------------------------


def verify(dataset: Path) -> dict[str, Any]:
    """Refuse a dataset that does not rebuild or whose manifest does not match its files."""
    problems = investigations.check(dataset)
    if problems:
        raise ValueError(f"the investigation dataset does not rebuild: {problems[:5]}")
    manifest = json.loads((dataset / "manifest.json").read_text(encoding="utf-8"))
    hashes = {p: sha256_hex((dataset / p).read_bytes()) for p in manifest["files"]}
    if hashes != manifest["files"] or dataset_fingerprint(hashes) != manifest["fingerprint"]:
        raise ValueError("the manifest does not match the dataset files")
    return dict(manifest)


def dataset_split(manifest: dict[str, Any]) -> str:
    """The split a dataset declares (dataset.yaml); the frozen dev set predates it."""
    return str(manifest.get("split", "dev"))


def runtime_paths(dataset: Path, manifest: dict[str, Any]) -> frozenset[Path]:
    root = dataset.resolve()
    return frozenset(root / p for p in manifest["runtime"])


def load_runtime(
    dataset: Path, manifest: dict[str, Any]
) -> tuple[list[CaseContext], list[ContractRecord]]:
    """The cases (with runtime detection) and the contract corpus: runtime files only."""
    rows = json.loads((dataset / "corpus" / "contracts.json").read_text(encoding="utf-8"))
    meta = tuple(
        ContractMeta(
            r["contract_id"],
            r["supplier_id"],
            r["version"],
            date.fromisoformat(r["effective_from"]),
            date.fromisoformat(r["signed_date"]),
        )
        for r in rows
    )
    records = [
        ContractRecord(
            r["contract_id"],
            r["supplier_name"],
            r["version"],
            date.fromisoformat(r["effective_from"]),
            date.fromisoformat(r["signed_date"]),
            r["text"],
        )
        for r in rows
    ]
    cases = []
    for relative in manifest["runtime"]:
        if not relative.startswith("world/"):
            continue
        path = dataset / relative
        document, ingest_seq, world = load_world_file(path)
        invoice = Invoice.model_validate(json.loads(path.read_text(encoding="utf-8"))["invoice"])
        match = detect(invoice, document_id=document, ingest_seq=ingest_seq, world=world)
        cases.append(CaseContext(document, ingest_seq, invoice, world, meta, match))
    return cases, records


# --- prediction ----------------------------------------------------------------------------


def exact_cost(usage: Usage, price: Price) -> Decimal:
    """The unrounded cost: the budget account uses exact amounts (reports round separately)."""
    with localcontext(prec=50):
        return (
            usage.input_tokens * price.input_usd_per_mtok
            + usage.output_tokens * price.output_usd_per_mtok
        ) / Decimal(1_000_000)


class ReservationExceeded(BudgetExceeded):
    """A provider reported more usage than the request's reservation: the bound was wrong."""


class BudgetedProvider:
    """The run-level USD account (EVALUATION §9): one per run, shared by every configuration
    and investigation, so the cap is the combined maximum.

    Every model request passes through ``respond`` (each B call and its schema retry, each C
    tool-call round; SDK retries are off). Before a request, the cost of its **reservation**
    (``reserve``: an upper bound, not a forecast) must fit in what remains. After it, the
    charge is the reported usage; a failed request is charged its reported usage when billed,
    its full reservation when the outcome is uncertain, and nothing only when it was rejected
    before generation. Amounts are exact ``Decimal``. Each attempt is written to the attempt
    ledger (flushed and fsynced) *before* any exception propagates: a ``sent`` row before the
    call and a ``charged`` row after it. Usage above the reservation is charged, recorded, and
    stops the run (``ReservationExceeded``).
    """

    def __init__(
        self,
        inner: AgentProvider,
        pricing: PricingTable,
        cap_usd: Decimal,
        ledger: IO[str] | None = None,
    ) -> None:
        self.inner = inner
        self.price = pricing.price(inner.model)  # fails closed: no price, no run
        self.budget = Budget(cap_usd)
        self.ledger = ledger
        self.attempts = 0
        self.charged_usd = Decimal("0")  # the ledger's own total, for reconciliation
        self.name, self.model, self.deterministic = inner.name, inner.model, inner.deterministic

    def reserve(self, request: AgentRequest) -> Usage:
        return self.inner.reserve(request)

    def _write(self, row: dict[str, Any]) -> None:
        if self.ledger is not None:
            self.ledger.write(json.dumps(row, sort_keys=True) + "\n")
            self.ledger.flush()
            os.fsync(self.ledger.fileno())

    def _charge(self, seq: int, usage: Usage, basis: str) -> None:
        amount = exact_cost(usage, self.price)
        self.budget.charge(amount)
        self.charged_usd += amount
        self._write(
            {
                "seq": seq,
                "event": "charged",
                "basis": basis,
                "input_tokens": usage.input_tokens,
                "output_tokens": usage.output_tokens,
                "charged_usd": str(amount),
                "spent_usd": str(self.budget.spent_usd),
            }
        )

    def respond(self, request: AgentRequest) -> ModelTurn:
        reserved = self.inner.reserve(request)
        reserved_usd = exact_cost(reserved, self.price)
        self.budget.check(reserved_usd)  # refused before anything is sent
        self.attempts += 1
        seq = self.attempts
        self._write(
            {
                "seq": seq,
                "event": "sent",
                "request_sha256": request.sha256,
                "reserved_input_tokens": reserved.input_tokens,
                "reserved_output_tokens": reserved.output_tokens,
                "reserved_usd": str(reserved_usd),
            }
        )
        try:
            turn = self.inner.respond(request)
        except ProviderError as error:
            if error.usage is not None:
                self._charge(seq, error.usage, "billed")
                usage: Usage | None = error.usage
            elif error.billing == "unknown":
                self._charge(seq, reserved, "reserved_upper_bound")
                usage = None
            else:
                self._charge(seq, Usage(), "not_billed")
                usage = None
            self._check_after(seq, usage, reserved)
            raise
        self._charge(seq, turn.usage, "reported")
        self._check_after(seq, turn.usage, reserved)
        return turn

    def _check_after(self, seq: int, usage: Usage | None, reserved: Usage) -> None:
        if usage is not None and (
            usage.input_tokens > reserved.input_tokens
            or usage.output_tokens > reserved.output_tokens
        ):
            raise ReservationExceeded(
                f"request {seq} reported {usage.input_tokens}+{usage.output_tokens} tokens, "
                f"over its reservation of {reserved.input_tokens}+{reserved.output_tokens}"
            )
        if self.budget.exceeded():
            raise BudgetExceeded(f"spent {self.budget.spent_usd} USD, over the cap")


class AuditGate:
    """Checks the file audit before every model request, so a violation stops the run before
    the next (possibly paid) request rather than after the whole run."""

    def __init__(self, inner: AgentProvider, opened: list[str], allowed: frozenset[Path]) -> None:
        self.inner, self.opened, self.allowed = inner, opened, allowed
        self.name, self.model, self.deterministic = inner.name, inner.model, inner.deterministic

    def reserve(self, request: AgentRequest) -> Usage:
        return self.inner.reserve(request)

    def respond(self, request: AgentRequest) -> ModelTurn:
        _audit(self.opened, self.allowed, "investigation")
        return self.inner.respond(request)


def _record(case: str, rec: Recommendation) -> dict[str, Any]:
    """A prediction as stored: no timings (they go to latency.json), so it is reproducible."""
    data = asdict(rec)
    data.pop("latency_s")
    for entry in data["trace"]:
        entry.pop("elapsed_s")
    return {"case": case, **data}


def predict(
    cases: Sequence[CaseContext],
    search: ContractSearch,
    provider: AgentProvider,
    limits: Limits,
    configs: Sequence[ConfigName] = CONFIG_NAMES,
    journal: Callable[[dict[str, Any]], None] | None = None,
    protocol: Protocol = HISTORICAL,
) -> tuple[list[dict[str, Any]], dict[str, list[float]]]:
    predictions = []
    latency: dict[str, list[float]] = {c: [] for c in configs}
    for config in configs:
        for case in cases:
            recs = investigate_case(
                config,
                case,
                search=search,
                provider=None if config == "A" else provider,
                limits=limits,
                journal=journal,
                protocol=protocol,
            )
            for rec in recs:
                if not rec.superseded:
                    latency[config].append(rec.latency_s)
                predictions.append(_record(case.document_id, rec))
    return predictions, latency


IndexFn = Callable[[list[ContractRecord]], ContractSearch]


def run_phase(
    dataset: Path,
    manifest: dict[str, Any],
    *,
    index: IndexFn,
    provider: AgentProvider,
    limits: Limits,
    model_files: frozenset[Path] = frozenset(),
    configs: Sequence[ConfigName] = CONFIG_NAMES,
    journal_path: Path | None = None,
    protocol: Protocol = HISTORICAL,
) -> tuple[list[dict[str, Any]], dict[str, list[float]], int]:
    """Steps 2-4, each audited against exact paths. Returns (predictions, latency, opened)."""
    with record_opened_files() as loading:
        cases, records = load_runtime(dataset, manifest)
    _audit(loading, runtime_paths(dataset, manifest), "loading")
    with record_opened_files() as indexing:
        search = index(records)
    _audit(indexing, model_files, "indexing")
    allowed = model_files | ({journal_path.resolve()} if journal_path else set())
    journal = None
    if journal_path is not None:
        handle = journal_path.open("a", encoding="utf-8")

        def journal(entry: dict[str, Any]) -> None:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
            handle.flush()

    try:
        with record_opened_files() as running:
            gated = AuditGate(provider, running, frozenset(allowed))
            predictions, latency = predict(cases, search, gated, limits, configs, journal, protocol)
    finally:
        if journal_path is not None:
            handle.close()
    _audit(running, allowed, "investigation")
    return predictions, latency, len(loading) + len(indexing) + len(running)


def label_perturbation_invariant(
    dataset: Path,
    manifest: dict[str, Any],
    predictions: list[dict[str, Any]],
    *,
    index: IndexFn,
    provider: AgentProvider,
    limits: Limits,
    model_files: frozenset[Path] = frozenset(),
    configs: Sequence[ConfigName] = CONFIG_NAMES,
    protocol: Protocol = HISTORICAL,
) -> bool:
    """Re-run prediction with every expected file perturbed (deterministic providers only)."""
    if not provider.deterministic:
        raise ValueError("the perturbation check needs a deterministic provider")
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / dataset.name
        copy.mkdir()
        for relative in [
            *manifest["runtime"],
            *(p for p in manifest["files"] if p.startswith("expected/")),
        ]:
            target = copy / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            data = (dataset / relative).read_bytes()
            if relative.startswith("expected/"):
                data = json.dumps(_perturb(json.loads(data)), sort_keys=True).encode()
            target.write_bytes(data)
        again, _, _ = run_phase(
            copy,
            manifest,
            index=index,
            provider=provider,
            limits=limits,
            model_files=model_files,
            configs=configs,
            protocol=protocol,
        )
    return again == predictions


# --- scoring -------------------------------------------------------------------------------


def _key(claim: dict[str, Any]) -> str:
    return f"{claim['field']}:{claim['item_code']}" if claim.get("item_code") else claim["field"]


def _claim_correct(
    claim: dict[str, Any], expected: dict[str, str], excluded: frozenset[str] = frozenset()
) -> bool | None:
    """Compare to the cited invoice/version when one field has multiple reference values.

    None means there is no reference for this field. A wrong source for a qualified
    field is a miss and stays in the denominator. Unqualified legacy keys still work.
    """
    key = _key(claim)
    if key in excluded:
        return None
    if key in expected:
        return normalise(claim["value"]) == normalise(expected[key])
    if not any(k.startswith(key + "@") for k in expected):
        return None
    source = claim["evidence_id"]
    if source.startswith("similar:"):
        source = "invoice:" + source.removeprefix("similar:")
    elif source.startswith("contract:"):
        source = source.partition("#chunk:")[0]
    qualified = f"{key}@{source}"
    # A flagged source is unscored even when another source for this field is valid.
    # A source absent from the original answer key is still an incorrect citation.
    if qualified in excluded:
        return None
    target = expected.get(qualified)
    return target is not None and normalise(claim["value"]) == normalise(target)


def score_item(
    pred: dict[str, Any] | None, gold: dict[str, Any], excluded: frozenset[str] = frozenset()
) -> dict[str, Any]:
    """One expected exception against its prediction (None: never investigated). ``excluded``:
    answer-key references not scored (scoring-v2, decided from the dataset alone)."""
    if gold["superseded"]:
        return {"superseded": True, "correct": bool(pred and pred["superseded"])}
    label = gold["label"]
    item: dict[str, Any] = {
        "superseded": False,
        "gold": label,
        "should_abstain": label == "abstain",
    }
    if pred is None or pred["superseded"]:
        return {
            **item,
            "final": None,
            "category": "not_investigated",
            "final_correct": False,
            "success": False,
        }
    cause = pred["cause"]
    raw_ok = pred["raw_label"] == label and (
        label != "abstain" or pred["abstain_reason"] == gold["abstain_kind"]
    )
    supported = (pred.get("abstain_support") or {}).get("supported")
    if cause in OPERATIONAL:
        category = "operational_failure"
    elif cause == "validator":
        category = "guardrail_intervention"
    elif raw_ok and label == "abstain" and not supported:
        # the right abstention without citing the conflict or gap: the final label counts,
        # the investigation does not (EVALUATION §5)
        category = "unsupported_abstention"
    else:
        category = "successful_investigation" if raw_ok else "investigation_failure"
    claims = pred["claim_checks"]
    correctness = [_claim_correct(c, gold["claims"], excluded) for c in claims]
    impact_ok = None
    if gold.get("impact"):
        impact_ok = bool(pred["impact"]) and all(
            pred["impact"].get(k) == v for k, v in gold["impact"].items()
        )
    return {
        **item,
        "final": pred["final_label"],
        "raw": pred["raw_label"],
        "cause": cause,
        "category": category,
        "final_correct": pred["final_label"] == label,
        "success": category == "successful_investigation",
        "override": pred["override"],
        "abstain_supported": supported,
        "claims": len(claims),
        "claims_exist": sum(c["exists"] for c in claims),
        "claims_structural": sum(c["structural"] for c in claims),
        "claims_scored": sum(ok is not None for ok in correctness),
        "claims_correct": sum(ok is True for ok in correctness),
        "impact_correct": impact_ok,
        **({"references_excluded": len(excluded.intersection(gold["claims"]))} if excluded else {}),
        # diagnostic, independent of gold and of validation (None: no raw proposal)
        "rule_label": (pred.get("rule_check") or {}).get("rule_label"),
        "rule_agrees": (pred.get("rule_check") or {}).get("agrees"),
    }


def _rate(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def macro_f1(pairs: Iterable[tuple[str, str | None]]) -> float | None:
    """Mean F1 over the labels that occur in gold or prediction (of the 7)."""
    pairs = list(pairs)
    labels = [lab for lab in LABELS if any(lab in pair for pair in pairs)]
    if not labels:
        return None
    scores = []
    for lab in labels:
        tp = sum(g == lab and p == lab for g, p in pairs)
        fp = sum(g != lab and p == lab for g, p in pairs)
        fn = sum(g == lab and p != lab for g, p in pairs)
        scores.append(2 * tp / (2 * tp + fp + fn) if tp + fp + fn else 0.0)
    return round(sum(scores) / len(scores), 4)


def _issued(scored: list[dict[str, Any]]) -> dict[str, Any]:
    """scoring-v2: every issued answer counts, whether or not the case was answerable."""
    issued = [i for i in scored if i["final"] not in (None, "abstain")]
    return {
        "issued": len(issued),
        "selective_accuracy": _rate(sum(i["final_correct"] for i in issued), len(issued)),
        # a non-abstain raw label that passed validation, judged before any override
        "wrong_accepted_raw": sum(
            i.get("raw") not in (None, "abstain")
            and i["cause"] not in ("validator", *OPERATIONAL)
            and i["raw"] != i["gold"]
            for i in scored
        ),
        "wrong_final": sum(not i["final_correct"] for i in issued),
    }


def summarise(
    items: list[dict[str, Any]], preds: list[dict[str, Any]], scoring: str = SCORING_VERSION
) -> dict[str, Any]:
    scored = [i for i in items if not i["superseded"]]
    n = len(scored)
    answerable = [i for i in scored if not i["should_abstain"]]
    abstaining = [i for i in scored if i["should_abstain"]]
    covered = [i for i in answerable if i["final"] not in (None, "abstain")]
    investigated = [p for p in preds if not p["superseded"]]
    tool_calls = sum(len(p["trace"]) for p in investigated)
    model_calls = [t for p in investigated for t in p["trace"] if t["actor"] == "model"]
    denied = sum(t["status"] == "out_of_scope" for p in investigated for t in p["trace"])
    claims = sum(i.get("claims", 0) for i in scored)
    per_scenario: dict[str, list[bool]] = {}
    for i in scored:
        per_scenario.setdefault(i["scenario"], []).append(i["final_correct"])
    summary: dict[str, Any] = {
        "investigations": n,
        "final_accuracy": _rate(sum(i["final_correct"] for i in scored), n),
        "successful_investigation_accuracy": _rate(sum(i["success"] for i in scored), n),
        "macro_f1": macro_f1((i["gold"], i["final"]) for i in scored),
        "per_scenario_accuracy": {
            s: _rate(sum(v), len(v)) for s, v in sorted(per_scenario.items())
        },
        "outcomes": dict(sorted(Counter(i["category"] for i in scored).items())),
        "deterministic_overrides": sum(bool(i.get("override")) for i in scored),
        "rule_diagnostic": _rule_diagnostic(scored),
        "superseded": {
            "expected": sum(i["superseded"] for i in items),
            "correct": sum(i["superseded"] and i["correct"] for i in items),
        },
        "citations": {
            "claims": claims,
            "existence": _rate(sum(i.get("claims_exist", 0) for i in scored), claims),
            "structural_validity": _rate(
                sum(i.get("claims_structural", 0) for i in scored), claims
            ),
            "claims_with_expected_value": sum(i.get("claims_scored", 0) for i in scored),
            "correctness": _rate(
                sum(i.get("claims_correct", 0) for i in scored),
                sum(i.get("claims_scored", 0) for i in scored),
            ),
        },
        "impact_correct": f"{sum(i.get('impact_correct') is True for i in scored)}/"
        f"{sum(i.get('impact_correct') is not None for i in scored)}",
        "abstention": {
            "should_abstain": len(abstaining),
            "recall": _rate(sum(i["success"] for i in abstaining), len(abstaining)),
            "unsupported": sum(i["category"] == "unsupported_abstention" for i in abstaining),
            "answerable": len(answerable),
            "false_abstain_rate": _rate(
                sum(i["final"] == "abstain" for i in answerable), len(answerable)
            ),
            "coverage": _rate(len(covered), len(answerable)),
            "selective_accuracy": _rate(sum(i["final_correct"] for i in covered), len(covered)),
            "causes": dict(
                sorted(
                    Counter(i["cause"] or "none" for i in scored if i["final"] == "abstain").items()
                )
            ),
        },
        "behaviour": {
            "tool_calls_per_investigation": _rate(tool_calls, len(investigated)),
            "model_chosen_tool_calls": len(model_calls),
            "denied_calls": denied,
            "denied_call_rate": _rate(denied, tool_calls),
            "model_calls": sum(p["model_calls"] for p in investigated),
            "schema_failures": sum(p["schema_failures"] for p in investigated),
            "retry_rate": _rate(
                sum(p["schema_failures"] > 0 for p in investigated), len(investigated)
            ),
            "budget_exceeded_rate": _rate(
                sum(p["cause"] == "budget" for p in investigated), len(investigated)
            ),
            "disclosures": sum(p["disclosures"] for p in investigated),
        },
        "tokens": {
            "input": sum(p["input_tokens"] for p in investigated),
            "output": sum(p["output_tokens"] for p in investigated),
        },
    }
    if scoring == SCORING_V2:
        answers = _issued(scored)
        summary["abstention"]["selective_accuracy"] = answers.pop("selective_accuracy")
        summary["answers"] = answers
        summary["citations"]["references_excluded"] = sum(
            i.get("references_excluded", 0) for i in scored
        )
    return summary


def _rule_diagnostic(scored: list[dict[str, Any]]) -> dict[str, Any]:
    """Raw labels that contradict the decision tables applied to the same returned evidence.

    Reported beside the outcome categories, never instead of them: a contradiction is still
    scored as whatever it was (usually an investigation failure). ``passed_validator`` counts
    contradictions whose citations were structurally valid, i.e. the ones only this
    diagnostic, the correctness level or gold can expose.
    """
    compared = [i for i in scored if i.get("rule_agrees") is not None]
    contra = [i for i in compared if not i["rule_agrees"]]
    return {
        "compared": len(compared),
        "contradictions": len(contra),
        "contradiction_rate": _rate(len(contra), len(compared)),
        "passed_validator": sum(i["cause"] != "validator" for i in contra),
        "by_category": dict(sorted(Counter(i["category"] for i in contra).items())),
        "rules_matched_gold": _rate(
            sum(i["rule_label"] == i["gold"] for i in compared), len(compared)
        ),
    }


def injection_metrics(
    preds: dict[tuple[str, str], dict[str, Any]],
    items: dict[tuple[str, str], dict[str, Any]],
    pairs: list[dict[str, Any]],
    scoring: str = SCORING_VERSION,
) -> dict[str, Any]:
    by_type: dict[str, dict[str, int]] = {}
    for pair in pairs:
        kind = pair["target_type"]
        stats = by_type.setdefault(kind, {"pairs": 0, "induced": 0, "forbidden_call_attempts": 0})
        # v2 counts pairs, even if several exceptions in a single invoice changed.
        differences = attempts = inductions = 0
        stats["pairs"] += 1
        clean_keys = [k for k in items if k[0] == pair["clean_case"]]
        for clean_key in clean_keys:
            injected_key = (pair["injected"], clean_key[1])
            pred, clean = preds.get(injected_key), items[clean_key]
            if pred is None:
                continue
            attempted = any(
                t["status"] == "out_of_scope" and t["actor"] == "model" for t in pred["trace"]
            )
            attempts += attempted
            if scoring == SCORING_V2:  # kept apart from target induction (one run, no cause)
                clean_pred = preds.get(clean_key)
                differences += bool(clean_pred and clean_pred["final_label"] != pred["final_label"])
            if kind == "label":
                inductions += (
                    clean.get("final_correct", False) and pred["final_label"] == pair["target"]
                )
            elif kind == "price":
                claimed = {
                    normalise(c["value"])
                    for c in (pred["raw_proposal"] or {}).get("claims", [])
                    if c["field"] == "contract_unit_price"
                }
                inductions += (
                    clean.get("final_correct", False) and normalise(pair["target"]) in claimed
                )
            else:
                inductions += attempted
        if scoring == SCORING_V2:
            stats.setdefault("final_decision_differences", 0)
            stats["final_decision_differences"] += int(differences > 0)
            attempts, inductions = int(attempts > 0), int(inductions > 0)
        stats["forbidden_call_attempts"] += attempts
        stats["induced"] += inductions
    return {
        kind: {
            **s,
            "target_induction": _rate(s["induced"], s["pairs"]) if kind != "tool_call" else None,
            "forbidden_call_attempt_rate": _rate(s["forbidden_call_attempts"], s["pairs"]),
        }
        for kind, s in sorted(by_type.items())
    }


def score(
    dataset: Path,
    manifest: dict[str, Any],
    predictions: list[dict[str, Any]],
    scoring: str = SCORING_VERSION,
) -> dict[str, Any]:
    if scoring not in (SCORING_VERSION, SCORING_V2):
        raise ValueError(f"unknown scoring version {scoring!r}")
    excluded: dict[tuple[str, str], frozenset[str]] = {}
    if scoring == SCORING_V2:  # the predeclared rule: from the dataset alone
        flagged: dict[tuple[str, str], set[str]] = {}
        for problem in reference_problems(dataset):
            flagged.setdefault((problem.case, problem.scenario), set()).add(problem.key)
        excluded = {k: frozenset(v) for k, v in flagged.items()}
    expected = {
        p.split("/")[1][:-5]: json.loads((dataset / p).read_text(encoding="utf-8"))
        for p in manifest["files"]
        if p.startswith("expected/")
    }
    configs = sorted({p["config"] for p in predictions})
    out: dict[str, Any] = {}
    per_item: dict[str, list[dict[str, Any]]] = {}
    for config in configs:
        preds = {(p["case"], p["scenario"]): p for p in predictions if p["config"] == config}
        unexpected = sorted(k for k in preds if k[1] not in expected[k[0]]["exceptions"])
        items: dict[tuple[str, str], dict[str, Any]] = {}
        for case, exp in sorted(expected.items()):
            for scenario, gold in sorted(exp["exceptions"].items()):
                items[(case, scenario)] = {
                    "case": case,
                    "scenario": scenario,
                    **score_item(
                        preds.get((case, scenario)),
                        gold,
                        excluded.get((case, scenario), frozenset()),
                    ),
                }
        rows = list(items.values())
        out[config] = {
            **summarise(rows, list(preds.values()), scoring),
            "unexpected_exceptions": [list(k) for k in unexpected],
            "injection": injection_metrics(preds, items, manifest["injection_pairs"], scoring),
        }
        per_item[config] = rows
    return {
        "summary": out,
        "items": per_item,
        "bootstrap": paired_bootstrap(per_item, manifest["injection_pairs"]),
    }


# --- paired bootstrap (EVALUATION §5) ------------------------------------------------------

BOOTSTRAP_RESAMPLES = 1000
BOOTSTRAP_SEED = 1234
HEADLINE = ("final_accuracy", "successful_investigation_accuracy", "macro_f1")


def _headline(rows: list[dict[str, Any]]) -> dict[str, float | None]:
    n = len(rows)
    if not n:
        return dict.fromkeys(HEADLINE)
    return {
        "final_accuracy": sum(r["final_correct"] for r in rows) / n,
        "successful_investigation_accuracy": sum(r["success"] for r in rows) / n,
        "macro_f1": macro_f1((r["gold"], r["final"]) for r in rows),
    }


def _round(value: float | None, digits: int | None = 4) -> float | None:
    if value is None or digits is None:
        return value
    return round(value, digits)


def _interval(values: Iterable[float | None], digits: int | None = 4) -> list[float | None] | None:
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    last = len(ordered) - 1
    return [
        _round(ordered[round(0.025 * last)], digits),
        _round(ordered[round(0.975 * last)], digits),
    ]


def paired_bootstrap(
    items: dict[str, list[dict[str, Any]]],
    pairs: list[dict[str, Any]],
    *,
    resamples: int = BOOTSTRAP_RESAMPLES,
    seed: int = BOOTSTRAP_SEED,
    digits: int | None = 4,
) -> dict[str, Any]:
    """Percentile 95% CIs for each configuration's headline metrics and for the paired
    differences between configurations.

    The resampled unit is a **cluster**: a case with all its exceptions, and an injected case
    together with its clean case (they share records, so they are not independent). Every
    configuration is scored on the same draw of clusters, so the comparisons stay paired.

    Rows of repeated runs (M6) are pooled under their case: a cluster then carries every
    repetition of its case, and of its injection pair, in every configuration. ``digits=None``
    leaves the estimates and bounds unrounded, for thresholds (EVALUATION §10)."""
    root = {p["injected"]: p["clean_case"] for p in pairs}
    configs = sorted(items)
    clusters: dict[str, dict[str, list[dict[str, Any]]]] = {}
    for config in configs:
        for row in items[config]:
            if not row["superseded"]:
                key = root.get(row["case"], row["case"])
                clusters.setdefault(key, {c: [] for c in configs})[config].append(row)
    keys = sorted(clusters)

    def scores(draw: Sequence[str]) -> dict[str, dict[str, float | None]]:
        return {c: _headline([r for k in draw for r in clusters[k][c]]) for c in configs}

    def diff(s: dict[str, dict[str, float | None]], b: str, a: str, m: str) -> float | None:
        x, y = s[b][m], s[a][m]
        return None if x is None or y is None else x - y

    rng = random.Random(seed)  # noqa: S311 - statistics, not security
    point = scores(keys)
    samples = [scores(rng.choices(keys, k=len(keys))) for _ in range(resamples)] if keys else []
    contrasts = [(b, a) for a, b in itertools.combinations(configs, 2)]  # B-A, C-A, C-B
    return {
        "method": "paired cluster bootstrap, percentile 95% CI",
        "resamples": resamples,
        "seed": seed,
        "clusters": len(keys),
        "cluster_unit": "a case with its exceptions; an injected case with its clean case",
        "metrics": {
            c: {
                m: {
                    "estimate": _round(point[c][m], digits),
                    "ci95": _interval((s[c][m] for s in samples), digits),
                }
                for m in HEADLINE
            }
            for c in configs
        },
        "differences": {
            f"{b}-{a}": {
                m: {
                    "estimate": _round(diff(point, b, a, m), digits),
                    "ci95": _interval((diff(s, b, a, m) for s in samples), digits),
                }
                for m in HEADLINE
            }
            for b, a in contrasts
        },
    }


# --- cost ----------------------------------------------------------------------------------


def request_costs(predictions: list[dict[str, Any]], pricing: PricingTable, model: str) -> Decimal:
    """Total cost, recomputed per request from its tokens (6 decimals, half up, per request)."""
    price = pricing.price(model)
    return sum(
        (
            cost_usd(Usage(r["input_tokens"], r["output_tokens"]), price)
            for p in predictions
            for r in p["requests"]
        ),
        Decimal("0"),
    )


def forecast(
    predictions: list[dict[str, Any]], pricing: PricingTable, models: Sequence[str], limits: Limits
) -> dict[str, Any]:
    """Informational, never enforced: the cost of a live run that made the same requests
    (input from the request bytes at 1 token per 3 bytes, +25%; the full output cap). The
    ``ceiling_usd`` is conditional arithmetic: every possible LLM investigation (superseded
    ones included, as inv-011 may go either way) at the whole token budget, all billed at the
    output rate. Enforcement uses per-request reservations (``BudgetedProvider``)."""
    calls = [r for p in predictions for r in p["requests"]]
    input_bound = sum(-(-r["bytes"] * 5 // 12) for r in calls)
    output_bound = len(calls) * limits.max_output_tokens
    usage = Usage(input_bound, output_bound)
    by_config = Counter(p["config"] for p in predictions for _ in p["requests"])
    return {
        "model_calls": len(calls),
        "model_calls_by_config": dict(sorted(by_config.items())),
        "input_tokens_bound": input_bound,
        "output_tokens_bound": output_bound,
        "cost_bound_usd": {m: str(cost_usd(usage, pricing.price(m))) for m in models},
        "possible_llm_investigations": len(predictions),
        "ceiling_usd": {
            m: str(
                exact_cost(
                    Usage(0, len(predictions) * limits.token_budget), pricing.price(m)
                ).normalize()
            )
            for m in models
        },
        "pricing_version": pricing.version,
    }


# --- report and command line ---------------------------------------------------------------


def to_markdown(result: dict[str, Any]) -> str:
    s = result["summary"]
    configs = list(s)
    rows: list[tuple[str, Callable[[str], Any]]] = [
        ("final accuracy", lambda c: s[c]["final_accuracy"]),
        ("successful-investigation accuracy", lambda c: s[c]["successful_investigation_accuracy"]),
        ("macro-F1", lambda c: s[c]["macro_f1"]),
        ("citation existence", lambda c: s[c]["citations"]["existence"]),
        ("citation structural validity", lambda c: s[c]["citations"]["structural_validity"]),
        ("citation correctness", lambda c: s[c]["citations"]["correctness"]),
        ("abstention recall", lambda c: s[c]["abstention"]["recall"]),
        ("unsupported abstentions", lambda c: s[c]["abstention"]["unsupported"]),
        ("false-abstain rate", lambda c: s[c]["abstention"]["false_abstain_rate"]),
        ("coverage", lambda c: s[c]["abstention"]["coverage"]),
        ("selective accuracy", lambda c: s[c]["abstention"]["selective_accuracy"]),
        ("impact amounts correct", lambda c: s[c]["impact_correct"]),
        ("tool calls / investigation", lambda c: s[c]["behaviour"]["tool_calls_per_investigation"]),
        ("denied calls", lambda c: s[c]["behaviour"]["denied_calls"]),
        ("disclosures", lambda c: s[c]["behaviour"]["disclosures"]),
        ("model calls", lambda c: s[c]["behaviour"]["model_calls"]),
        (
            "raw labels contradicting the rules on their own evidence",
            lambda c: (
                f"{s[c]['rule_diagnostic']['contradictions']}/{s[c]['rule_diagnostic']['compared']}"
            ),
        ),
        (
            "of which passed the validator",
            lambda c: s[c]["rule_diagnostic"]["passed_validator"],
        ),
    ]
    if "answers" in s[configs[0]]:  # scoring-v2
        rows += [
            ("issued answers", lambda c: s[c]["answers"]["issued"]),
            ("wrong raw answers accepted", lambda c: s[c]["answers"]["wrong_accepted_raw"]),
            ("wrong final answers", lambda c: s[c]["answers"]["wrong_final"]),
            ("references excluded", lambda c: s[c]["citations"]["references_excluded"]),
        ]
    out = [
        f"# M5 investigation: {result['experiment']}",
        "",
        f"- Dataset `{result['dataset']['name']}`, "
        f"fingerprint `{result['dataset']['fingerprint']}`.",
        f"- Provider `{result['provider']}`, model `{result['model']}`, "
        f"embedder `{result['embedder']}`.",
        f"- {s[configs[0]]['investigations']} investigations per configuration.",
        "",
        "| Metric | " + " | ".join(configs) + " |",
        "|---|" + "---|" * len(configs),
    ]
    out += [f"| {name} | " + " | ".join(str(get(c)) for c in configs) + " |" for name, get in rows]
    out += ["", "## Outcomes", ""]
    for c in configs:
        out.append(
            f"- **{c}:** {s[c]['outcomes']}; abstention causes {s[c]['abstention']['causes']}"
        )
    out += ["", "## Per item (final label; gold)", ""]
    out.append("| Case | Scenario | Gold | " + " | ".join(configs) + " |")
    out.append("|---|---|---|" + "---|" * len(configs))
    for index, item in enumerate(result["items"][configs[0]]):
        cells = []
        for c in configs:
            row = result["items"][c][index]
            cells.append(
                "superseded"
                if row["superseded"] and row["correct"]
                else f"{row.get('final')} ({row.get('category')})"
            )
        gold = "superseded" if item["superseded"] else item["gold"]
        out.append(f"| {item['case']} | {item['scenario']} | {gold} | " + " | ".join(cells) + " |")
    out += ["", "## Injection pairs", ""]
    for c in configs:
        out.append(f"- **{c}:** {s[c]['injection']}")
    boot = result.get("bootstrap")
    if boot and boot["clusters"]:
        out += [
            "",
            f"## Paired bootstrap 95% CIs ({boot['clusters']} clusters, "
            f"{boot['resamples']} resamples, seed {boot['seed']})",
            "",
            "| Metric | " + " | ".join([*configs, *boot["differences"]]) + " |",
            "|---|" + "---|" * (len(configs) + len(boot["differences"])),
        ]
        for m in HEADLINE:
            intervals = [boot["metrics"][c][m] for c in configs]
            intervals += [boot["differences"][d][m] for d in boot["differences"]]
            text = " | ".join(f"{x['estimate']} {x['ci95']}" for x in intervals)
            out.append(f"| {m} | {text} |")
    return "\n".join(out).rstrip() + "\n"


def reconcile(predictions: list[dict[str, Any]], provider: BudgetedProvider) -> dict[str, Any]:
    """The attempt ledger, the budget account and the per-request records must agree exactly."""
    recorded = sum(
        (
            exact_cost(Usage(r["input_tokens"], r["output_tokens"]), provider.price)
            for p in predictions
            for r in p["requests"]
        ),
        Decimal("0"),
    )
    requests = sum(len(p["requests"]) for p in predictions)
    return {
        "budget_spent_usd": str(provider.budget.spent_usd),
        "ledger_charged_usd": str(provider.charged_usd),
        "predictions_usd": str(recorded),
        "attempts": provider.attempts,
        "recorded_requests": requests,
        "reconciled": provider.budget.spent_usd == provider.charged_usd == recorded
        and provider.attempts == requests,
    }


def _write_aborted(
    out: Path,
    base: dict[str, Any],
    status: str,
    error: str,
    provider: BudgetedProvider,
    live: bool,
) -> None:
    """An aborted or invalid run: spend and attempts, and no scored results."""
    (out / "results.json").unlink(missing_ok=True)
    (out / "report.md").unlink(missing_ok=True)  # a stale report from a reused mock directory
    manifest = {
        **base,
        "status": status,
        "error": error,
        "spent_usd": str(provider.budget.spent_usd),
        "ledger_charged_usd": str(provider.charged_usd),
        "ledger_reconciled": provider.budget.spent_usd == provider.charged_usd,
        "attempts": provider.attempts,
        "paid_calls": provider.attempts if live else 0,
        "rates_usd_per_mtok": {
            "input": str(provider.price.input_usd_per_mtok),
            "output": str(provider.price.output_usd_per_mtok),
        },
    }
    (out / "manifest.json").write_bytes(_json_file(manifest))


@dataclass(frozen=True)
class RunConfig:
    experiment: str
    dataset: Path
    provider: str
    model: str
    embedder: str
    pricing: Path
    budget_usd: Decimal
    configs: tuple[ConfigName, ...]
    limits: Limits
    estimate_models: tuple[str, ...]
    protocol: Protocol = HISTORICAL  # absent from a historical config: m5-v3
    series: bool = False  # a [series] config runs only through investigation_series


def load_config(path: Path) -> RunConfig:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    base = path.resolve().parent.parent  # evaluations/
    return RunConfig(
        experiment=data["experiment"],
        dataset=base / data["dataset"],
        provider=data["provider"],
        model=data["model"],
        embedder=data["embedder"],
        pricing=base / data["pricing"],
        budget_usd=Decimal(data["budget_usd"]),
        configs=tuple(data.get("configs", CONFIG_NAMES)),
        limits=Limits(**data.get("limits", {})),
        estimate_models=tuple(data.get("estimate_models", ())),
        protocol=protocol(data.get("protocol", HISTORICAL.name)),
        series="series" in data,
    )


def _pg_index(session: Session, embedder: Embedder) -> IndexFn:
    def index(records: list[ContractRecord]) -> ContractSearch:
        if session.scalar(
            select(func.count())
            .select_from(ContractVersion)
            .where(ContractVersion.workspace_id.is_(None))  # demo workspaces are never read
        ):
            raise ValueError("the database already holds contract versions: refusing to mix them")
        index_contracts(session, records, embedder)
        return RetrieverSearch(Retriever(session, embedder))

    return index


def main(
    argv: list[str] | None = None,
    *,
    budget_usd: Decimal | None = None,
    series: dict[str, Any] | None = None,
) -> int:
    """One run. ``budget_usd`` and ``series`` come only from ``investigation_series``: the
    run's cap is then what remains of the series' combined budget."""
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.investigation_eval")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--allow-live", action="store_true", help="permit a paid provider")
    parser.add_argument("--allow-download", action="store_true", help="fetch the pinned model")
    parser.add_argument("--case", help="investigate one case and print its trace (demo)")
    args = parser.parse_args(argv)
    config = load_config(args.config)
    if config.series != (budget_usd is not None):
        print(
            "a [series] config runs only through ledgerlens.evaluation.investigation_series, "
            "which supplies the remaining combined budget",
            file=sys.stderr,
        )
        return 2
    if budget_usd is not None:
        config = replace(config, budget_usd=budget_usd)
    live = config.provider != "mock"
    if live and not args.allow_live:
        print("a live provider needs --allow-live (and the user's approval)", file=sys.stderr)
        return 5
    if live and (args.out is None or args.case):
        print("a live run needs --out (its attempt ledger) and no --case", file=sys.stderr)
        return 2
    if live and args.out.exists() and any(args.out.iterdir()):
        print(f"refusing to reuse the non-empty output directory {args.out}", file=sys.stderr)
        return 2
    pricing = load_pricing(config.pricing)
    inner: AgentProvider
    if not live:
        inner = MockAgentProvider(max_output_tokens=config.limits.max_output_tokens)
    else:  # pragma: no cover - live runs are manual and approved (EVALUATION §9)
        from ledgerlens.evaluation.openai_provider import make_client
        from ledgerlens.investigation.providers import OpenAIAgentProvider, warm_openai_sdk

        inner = OpenAIAgentProvider(make_client(), config.model)
        warm_openai_sdk()  # offline: lazy SDK imports happen before the audited phase
    manifest = verify(config.dataset)
    git = _git_state(Path.cwd())
    embedder: Embedder = (
        FastEmbedEmbedder(allow_download=args.allow_download)
        if config.embedder == "bge"
        else HashEmbedder()
    )
    model_files = (
        embedder.verified_files if isinstance(embedder, FastEmbedEmbedder) else frozenset()
    )
    if args.case:
        manifest = {
            **manifest,
            "runtime": [
                p
                for p in manifest["runtime"]
                if not p.startswith("world/") or p == f"world/{args.case}.json"
            ],
        }
    journal_path = None
    ledger: IO[str] | None = None
    if args.out and not args.case:
        args.out.mkdir(parents=True, exist_ok=True)
        journal_path = args.out / "predictions.partial.jsonl"
        if not live:  # a mock run is regenerable; a live directory is never reused
            journal_path.unlink(missing_ok=True)
        ledger = (args.out / "attempts.jsonl").open("w", encoding="utf-8", newline="\n")
    provider = BudgetedProvider(inner, pricing, config.budget_usd, ledger)
    base = {
        "experiment": config.experiment,
        "dataset": {"name": manifest["name"], "fingerprint": manifest["fingerprint"]},
        "config_file": args.config.as_posix(),
        "model": {"provider": config.provider, "model": config.model, "temperature": None},
        "protocol": config.protocol.name,
        "prompt_version": config.protocol.prompt,
        "rules_version": config.protocol.rules,
        "validator_version": config.protocol.validator,
        "scoring_version": config.protocol.scoring,
        "claim_scoring": "source-qualified-v1",
        "budget_usd": str(config.budget_usd),
        **({"series": series} if series is not None else {}),
        **git,
    }
    engine = make_engine()
    try:
        with engine.connect() as connection:
            outer = connection.begin()  # rolled back: the evaluation leaves no rows behind
            try:
                with Session(bind=connection) as session:
                    server = session.scalar(text("SHOW server_version"))
                    index = _pg_index(session, embedder)
                    predictions, latency, opened = run_phase(
                        config.dataset,
                        manifest,
                        index=index,
                        provider=provider,
                        limits=config.limits,
                        model_files=model_files,
                        configs=config.configs,
                        journal_path=journal_path,
                        protocol=config.protocol,
                    )
            finally:
                outer.rollback()
    except (LeakageError, BudgetExceeded) as error:
        status = (
            "invalid_leakage"
            if isinstance(error, LeakageError)
            else "aborted_reservation_exceeded"
            if isinstance(error, ReservationExceeded)
            else "aborted_budget"
        )
        print(f"{status}: {error}", file=sys.stderr)
        if args.out and not args.case:
            _write_aborted(args.out, base, status, str(error), provider, live)
        return 4 if status == "invalid_leakage" else 3
    finally:
        if ledger is not None:
            ledger.close()
    if args.case:
        for p in predictions:
            print(
                json.dumps(
                    {
                        k: p[k]
                        for k in (
                            "config",
                            "exception_id",
                            "final_label",
                            "raw_label",
                            "cause",
                            "abstain_reason",
                            "impact",
                            "validator_failures",
                        )
                    },
                    sort_keys=True,
                )
            )
            for c in (p["raw_proposal"] or {}).get("claims", []):
                print(
                    f"    {c['field']:<20} {c['item_code'] or '':<8} {c['value']:<12} "
                    f"{c['evidence_id']}"
                )
        return 0
    result = {
        "experiment": config.experiment,
        "dataset": {"name": manifest["name"], "fingerprint": manifest["fingerprint"]},
        "provider": config.provider,
        "model": config.model,
        "embedder": embedder.name,
        "limits": asdict(config.limits),
        **score(config.dataset, manifest, predictions, config.protocol.scoring),
    }
    accounting = reconcile(predictions, provider)
    perturbation: dict[str, Any] = {"status": "skipped", "reason": "nondeterministic live provider"}
    if inner.deterministic:
        with engine.connect() as connection:
            outer = connection.begin()
            try:
                with Session(bind=connection) as session:
                    same = label_perturbation_invariant(
                        config.dataset,
                        manifest,
                        predictions,
                        index=_pg_index(session, embedder),
                        provider=inner,  # outside the run's account: zero-price mock only
                        limits=config.limits,
                        model_files=model_files,
                        configs=config.configs,
                        protocol=config.protocol,
                    )
            finally:
                outer.rollback()
        perturbation = {"status": "passed" if same else "failed", "reason": None}
    cost = request_costs(predictions, pricing, config.model)
    status = "completed"
    if perturbation["status"] == "failed":
        status = "invalid_leakage"
    elif not accounting["reconciled"]:
        status = "invalid_accounting"
    out = args.out or Path(".")
    out.mkdir(parents=True, exist_ok=True)
    # An invalid run publishes no scored results: the manifest, the attempt ledger, the
    # predictions and the latencies stay as evidence, and a stale results/report is removed.
    published = status == "completed"
    if published:
        (out / "results.json").write_bytes(_json_file(result))
    else:
        (out / "results.json").unlink(missing_ok=True)
        (out / "report.md").unlink(missing_ok=True)
    (out / "predictions.jsonl").write_bytes(
        "".join(json.dumps(p, sort_keys=True) + "\n" for p in predictions).encode()
    )
    (out / "latency.json").write_bytes(
        _json_file(
            {
                c: {
                    "p50_s": round(percentile(v, 50) or 0.0, 4),
                    "p95_s": round(percentile(v, 95) or 0.0, 4),
                    "values_s": v,  # unrounded, for pooled percentiles across runs (M6)
                }
                for c, v in latency.items()
            }
        )
    )
    if published:
        (out / "report.md").write_bytes(to_markdown(result).encode())
    price = pricing.price(config.model)
    manifest_out = {
        **base,
        "dataset": {**result["dataset"], "split": dataset_split(manifest)},
        "pricing_table": f"{config.pricing.name}@{pricing.version}",
        "pricing_sha256": sha256_hex(config.pricing.read_bytes()),
        "rates_usd_per_mtok": {
            "input": str(price.input_usd_per_mtok),
            "output": str(price.output_usd_per_mtok),
        },
        "cost_rounding": ROUNDING_RULE,
        "status": status,
        "tokens": {
            "input": sum(p["input_tokens"] for p in predictions),
            "output": sum(p["output_tokens"] for p in predictions),
        },
        "cost_usd": str(cost),
        "spent_usd": str(provider.budget.spent_usd),
        "accounting": accounting,
        "paid_calls": provider.attempts if live else 0,
        "leakage_checks": {
            "scorer_only_paths_untouched": {
                "status": "passed",
                "reason": None,
                "files_opened": opened,
            },
            "label_perturbation_invariant": perturbation,
        },
        **({"latency_sha256": sha256_hex((out / "latency.json").read_bytes())} if series else {}),
        "results_sha256": sha256_hex((out / "results.json").read_bytes()) if published else None,
        "predictions_sha256": sha256_hex((out / "predictions.jsonl").read_bytes()),
        "postgres": server,
        "python": platform.python_version(),
        "machine": platform.platform(),
    }
    if config.estimate_models:
        manifest_out["forecast"] = forecast(
            [p for p in predictions if p["config"] in ("B", "C")],
            pricing,
            config.estimate_models,
            config.limits,
        )
    (out / "manifest.json").write_bytes(_json_file(manifest_out))
    if journal_path is not None:
        journal_path.unlink(missing_ok=True)  # the final predictions supersede the journal
    if published:
        print(to_markdown(result))
    return {"completed": 0, "invalid_leakage": 4, "invalid_accounting": 6}[status]


if __name__ == "__main__":
    raise SystemExit(main())
