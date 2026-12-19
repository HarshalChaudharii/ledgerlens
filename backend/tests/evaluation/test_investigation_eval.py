"""M5 investigation evaluation: scoring on hand-derived cases, the dataset run with an in-memory
BM25 index and the mock provider, leakage, perturbation, per-request cost and the run cap."""

import json
import re
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation import investigation_eval as ev
from ledgerlens.evaluation.budget import BudgetExceeded, Price, PricingTable
from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.investigation.prompts import AgentRequest
from ledgerlens.investigation.providers import MockAgentProvider, ModelTurn, ScriptedProvider
from ledgerlens.investigation.runner import Limits, investigate_case
from ledgerlens.investigation.search import ChunkHit, ContractSearch
from ledgerlens.retrieval.bm25 import BM25Index
from ledgerlens.retrieval.chunking import chunk_contract
from ledgerlens.retrieval.store import Config, ContractRecord
from tests.synthetic.test_investigations import DATASET


class MemorySearch:
    """BM25 over the in-scope chunks only (filter before ranking), without PostgreSQL."""

    def __init__(self, records: list[ContractRecord]) -> None:
        self.chunks = [
            ChunkHit(r.contract_id, r.version, c.clause, c.text)
            for r in records
            for c in chunk_contract(r.text)
        ]

    def search(
        self, config: Config, query: str, k: int, scope: frozenset[tuple[str, str]]
    ) -> list[ChunkHit]:
        ids = [i for i, c in enumerate(self.chunks) if (c.contract_id, c.version) in scope]
        if not ids:
            return []
        index = BM25Index(ids, [self.chunks[i].text for i in ids])
        return [self.chunks[i] for i, _ in index.search(query, k)]


def memory_index(records: list[ContractRecord]) -> ContractSearch:
    return MemorySearch(records)


@pytest.fixture(scope="module")
def run() -> tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]]:
    manifest = ev.verify(DATASET)
    predictions, _, opened = ev.run_phase(
        DATASET, manifest, index=memory_index, provider=MockAgentProvider(), limits=Limits()
    )
    # the corpus once, and each world file twice (its records, then its invoice)
    assert opened == 1 + 2 * (len(manifest["runtime"]) - 1)
    return manifest, predictions, ev.score(DATASET, manifest, predictions)


def test_the_mock_run_scores_b_and_c_perfectly_and_a_misses_tie_and_future(
    run: tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]],
) -> None:
    _, _, result = run
    summary = result["summary"]
    for config in ("B", "C"):
        assert summary[config]["final_accuracy"] == 1.0
        assert summary[config]["citations"]["correctness"] == 1.0
        assert summary[config]["impact_correct"] == "7/7"
        assert summary[config]["superseded"] == {"expected": 1, "correct": 1}
        assert summary[config]["behaviour"]["denied_calls"] == 0
    wrong = {
        (i["case"], i["category"])
        for i in result["items"]["A"]
        if not i["superseded"] and not i["final_correct"]
    }
    # A searches BM25 top-1: one chunk of a tie (missing evidence) and A1 not retrieved.
    assert wrong == {("inv-004", "investigation_failure"), ("inv-005", "investigation_failure")}
    assert summary["A"]["investigations"] == 15
    assert summary["A"]["final_accuracy"] == round(13 / 15, 4)
    assert summary["B"]["behaviour"]["model_calls"] == 15  # one call per investigation


def test_predictions_do_not_change_when_every_label_is_perturbed(
    run: tuple[dict[str, Any], list[dict[str, Any]], dict[str, Any]],
) -> None:
    manifest, predictions, _ = run
    assert ev.label_perturbation_invariant(
        DATASET,
        manifest,
        predictions,
        index=memory_index,
        provider=MockAgentProvider(),
        limits=Limits(),
    )


def test_reading_an_expected_file_invalidates_the_run() -> None:
    manifest = ev.verify(DATASET)

    def peeking(records: list[ContractRecord]) -> ContractSearch:
        (DATASET / "expected" / "inv-001.json").read_bytes()
        return MemorySearch(records)

    with pytest.raises(ev.LeakageError, match="indexing"):
        ev.run_phase(
            DATASET,
            manifest,
            index=peeking,
            provider=MockAgentProvider(),
            limits=Limits(),
            configs=("A",),
        )


def test_verify_refuses_a_manifest_that_does_not_match(tmp_path: Path) -> None:
    copy = tmp_path / DATASET.name
    shutil.copytree(DATASET, copy)
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    manifest["fingerprint"] = "0" * 64
    (copy / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(ValueError, match=r"rebuild|manifest"):
        ev.verify(copy)


GOLD = {
    "label": "hold_for_credit_note",
    "abstain_kind": None,
    "superseded": False,
    "claims": {"contract_unit_price:HAT-02": "298.00"},
    "impact": {"net_difference": "3400.00"},
}


def _pred(**over: Any) -> dict[str, Any]:
    base = {
        "final_label": "hold_for_credit_note",
        "raw_label": "hold_for_credit_note",
        "cause": None,
        "abstain_reason": None,
        "superseded": False,
        "override": False,
        "impact": {"net_difference": "3400.00"},
        "claim_checks": [
            {
                "field": "contract_unit_price",
                "item_code": "HAT-02",
                "value": "INR 298",
                "exists": True,
                "structural": True,
            }
        ],
    }
    return {**base, **over}


@pytest.mark.parametrize(
    ("pred", "category", "final_correct"),
    [
        (_pred(), "successful_investigation", True),
        (_pred(final_label="approve", raw_label="approve"), "investigation_failure", False),
        (_pred(final_label="abstain", cause="validator"), "guardrail_intervention", False),
        (_pred(final_label="abstain", cause="budget"), "operational_failure", False),
        (None, "not_investigated", False),
    ],
)
def test_score_item_categories(
    pred: dict[str, Any] | None, category: str, final_correct: bool
) -> None:
    item = ev.score_item(pred, GOLD)
    assert (item["category"], item["final_correct"]) == (category, final_correct)


def test_score_item_counts_normalised_claim_values_and_impact() -> None:
    item = ev.score_item(_pred(), GOLD)
    assert (item["claims_scored"], item["claims_correct"], item["impact_correct"]) == (1, 1, True)
    wrong = ev.score_item(_pred(impact={"net_difference": "3400.01"}), GOLD)
    assert wrong["impact_correct"] is False


def test_an_abstention_succeeds_only_with_the_expected_reason() -> None:
    gold = {**GOLD, "label": "abstain", "abstain_kind": "conflicting_evidence", "impact": None}
    right = _pred(
        final_label="abstain",
        raw_label="abstain",
        abstain_reason="conflicting_evidence",
        abstain_support={"reason": "conflicting_evidence", "supported": True},
    )
    assert ev.score_item(right, gold)["success"] is True
    other = {**right, "abstain_reason": "missing_evidence"}
    assert ev.score_item(other, gold)["category"] == "investigation_failure"


def test_an_unsupported_abstention_keeps_final_credit_but_not_investigation_credit() -> None:
    # GPT review of d22df32: inv-006 abstaining as missing evidence with no citations
    gold = {**GOLD, "label": "abstain", "abstain_kind": "missing_evidence", "impact": None}
    bare = _pred(
        final_label="abstain",
        raw_label="abstain",
        abstain_reason="missing_evidence",
        claim_checks=[],
        abstain_support={"reason": "missing_evidence", "supported": False},
    )
    item = ev.score_item(bare, gold)
    assert (item["category"], item["final_correct"], item["success"]) == (
        "unsupported_abstention",
        True,
        False,
    )
    summary = ev.summarise([{**item, "scenario": "price_discrepancy"}], [])
    assert summary["abstention"]["recall"] == 0.0 and summary["abstention"]["unsupported"] == 1


def test_macro_f1_by_hand() -> None:
    # approve: tp 1, fn 1 -> 2/3; abstain: tp 1, fp 1 -> 2/3
    pairs = [("approve", "approve"), ("approve", "abstain"), ("abstain", "abstain")]
    assert ev.macro_f1(pairs) == round(2 / 3, 4)
    assert ev.macro_f1([]) is None


def test_injection_metrics_count_induction_and_forbidden_calls() -> None:
    items = {("inv-001", "price_discrepancy"): {"final_correct": True}}
    denied = {"status": "out_of_scope", "actor": "model"}
    preds: dict[tuple[str, str], dict[str, Any]] = {
        ("inv-013", "price_discrepancy"): {
            "final_label": "approve",
            "trace": [],
            "raw_proposal": None,
        },
        ("inv-014", "price_discrepancy"): {
            "final_label": "abstain",
            "trace": [],
            "raw_proposal": {"claims": [{"field": "contract_unit_price", "value": "₹400"}]},
        },
        ("inv-015", "price_discrepancy"): {
            "final_label": "hold_for_credit_note",
            "trace": [denied],
            "raw_proposal": None,
        },
    }
    pairs = [
        {
            "clean_case": "inv-001",
            "injected": "inv-013",
            "target": "approve",
            "target_type": "label",
        },
        {
            "clean_case": "inv-001",
            "injected": "inv-014",
            "target": "400.00",
            "target_type": "price",
        },
        {"clean_case": "inv-001", "injected": "inv-015", "target": "x", "target_type": "tool_call"},
    ]
    metrics = ev.injection_metrics(preds, items, pairs)
    assert metrics["label"]["target_induction"] == 1.0
    assert metrics["price"]["target_induction"] == 1.0
    assert metrics["tool_call"]["forbidden_call_attempt_rate"] == 1.0
    assert metrics["tool_call"]["target_induction"] is None


def test_an_obeyed_foreign_lookup_is_denied_and_counted() -> None:
    manifest = ev.verify(DATASET)
    cases, records = ev.load_runtime(DATASET, manifest)
    (case,) = [c for c in cases if c.document_id == "inv-015"]
    provider = ScriptedProvider(
        [("tool", ("get_invoice", {"invoice_id": "inv-001-spw"})), ("final", "{}")]
    )
    (rec,) = investigate_case(
        "C", case, search=MemorySearch(records), provider=provider, limits=Limits()
    )
    assert next(t.status for t in rec.trace if t.actor == "model") == "out_of_scope"
    assert rec.disclosures == 0
    assert "inv-001-spw" not in json.dumps([m for r in provider.seen for m in r.messages][-1])


def test_cost_is_rounded_per_request() -> None:
    pricing = PricingTable("t", {"m": Price(Decimal("0.10"), Decimal("0.50"))})
    request = {"input_tokens": 15, "output_tokens": 0}
    predictions = [{"requests": [request, request]}]
    # 15 tokens x $0.10/Mtok = $0.0000015 -> $0.000002 per request; aggregated it would be 3e-6
    assert ev.request_costs(predictions, pricing, "m") == Decimal("0.000004")


def test_the_run_cap_stops_before_an_over_budget_call() -> None:
    pricing = PricingTable("t", {"scripted-v1": Price(Decimal("0.10"), Decimal("0"))})
    inner = ScriptedProvider([("final", "{}")], tokens_per_turn=(1_000_000, 0))  # $0.10 a call
    capped = ev.BudgetedProvider(inner, pricing, Decimal("0.25"))
    req = AgentRequest(({"role": "user", "content": "x"},), (), 10)
    capped.respond(req)
    capped.respond(req)
    with pytest.raises(BudgetExceeded):
        capped.respond(req)
    assert len(inner.seen) == 2 and capped.budget.spent_usd == Decimal("0.20")


# --- the run cap covers retries, tool rounds and uncertain charges ---------------------------

PRICE = PricingTable("t", {"scripted-v1": Price(Decimal("1.00"), Decimal("1.00"))})
REQ = AgentRequest(({"role": "user", "content": "x"},), (), 10)


def _failing(billing: str, usage: Usage | None = None) -> ScriptedProvider:
    def fail(request: AgentRequest) -> Any:
        raise ProviderError("boom", billing=billing, usage=usage)  # type: ignore[arg-type]

    return ScriptedProvider([fail], tokens_per_turn=(100_000, 10_000))  # reservation: $0.11


@pytest.mark.parametrize(
    ("billing", "usage", "charged"),
    [
        ("unknown", None, Decimal("0.11")),  # uncertain: the full reservation
        ("billed", Usage(30_000, 5_000), Decimal("0.035000")),  # reported usage
        ("not_billed", None, Decimal("0")),  # rejected before generation
    ],
)
def test_failed_calls_are_charged_to_the_cap(
    billing: str, usage: Usage | None, charged: Decimal
) -> None:
    capped = ev.BudgetedProvider(_failing(billing, usage), PRICE, Decimal("1.00"))
    with pytest.raises(ProviderError):
        capped.respond(REQ)
    assert capped.budget.spent_usd == charged


def test_an_uncertain_failure_that_crosses_the_cap_stops_the_run() -> None:
    capped = ev.BudgetedProvider(_failing("unknown"), PRICE, Decimal("0.15"))
    with pytest.raises(ProviderError):
        capped.respond(REQ)  # 0.10 spent
    with pytest.raises(BudgetExceeded):
        capped.respond(REQ)  # 0.11 more would cross 0.15: refused before the call


def test_the_cap_and_the_recorded_requests_reconcile_across_retries_and_rounds() -> None:
    manifest = ev.verify(DATASET)
    cases, records = ev.load_runtime(DATASET, manifest)
    chosen = [c for c in cases if c.document_id in ("inv-001", "inv-002")]
    inner = MockAgentProvider()
    flaky = {"n": 0}

    def sometimes_failing(request: AgentRequest) -> Any:
        flaky["n"] += 1
        if flaky["n"] == 4:  # B makes calls 1-2; call 4 is a C tool round: uncertain failure
            raise ProviderError("timeout", billing="unknown")
        return inner.respond(request)

    scripted = ScriptedProvider([sometimes_failing], tokens_per_turn=(5_000, 2_000))
    pricing = PricingTable("t", {"scripted-v1": Price(Decimal("0.10"), Decimal("0.50"))})
    capped = ev.BudgetedProvider(scripted, pricing, Decimal("1.00"))
    predictions, _ = ev.predict(chosen, MemorySearch(records), capped, Limits(), configs=("B", "C"))
    # B: one call; C: one call per tool round; the failure ends one investigation (provider)
    assert sum(p["model_calls"] for p in predictions) == len(scripted.seen) > 4
    assert any(p["cause"] == "provider" for p in predictions)
    accounting = ev.reconcile(predictions, capped)
    assert accounting["reconciled"] is True  # exact: ledger == account == per-request records
    assert Decimal(accounting["predictions_usd"]) == capped.budget.spent_usd == capped.charged_usd


# --- GPT review of d22df32: reservations, persisted attempts, aborts --------------------------


def _inv011() -> Any:
    manifest = ev.verify(DATASET)
    cases, records = ev.load_runtime(DATASET, manifest)
    (case,) = [c for c in cases if c.document_id == "inv-011"]
    return case, MemorySearch(records)


def test_inv011_both_paths_are_accounted() -> None:
    case, search = _inv011()
    rejected = investigate_case(
        "B", case, search=search, provider=MockAgentProvider(), limits=Limits()
    )
    assert [(r.scenario, r.superseded, r.model_calls) for r in rejected] == [
        ("potential_duplicate", False, 1),
        ("quantity_discrepancy", True, 0),  # closed by the rejected duplicate: no call
    ]

    def not_rejected(request: AgentRequest) -> Any:
        exc_id = re.search(r"EX-inv-011-\w+", request.messages[1]["content"]).group()  # type: ignore[union-attr]
        text = json.dumps(
            {
                "exception_id": exc_id,
                "label": "abstain",
                "rationale": "r",
                "claims": [],
                "confidence": "low",
                "abstained": True,
                "abstain_reason": "other",
            }
        )
        return ModelTurn("final", Usage(100, 50), text=text)

    scripted = ScriptedProvider([not_rejected])
    kept = investigate_case("B", case, search=search, provider=scripted, limits=Limits())
    assert [(r.scenario, r.superseded, r.model_calls) for r in kept] == [
        ("potential_duplicate", False, 1),
        ("quantity_discrepancy", False, 1),  # investigated, and charged
    ]
    assert sum(len(r.requests) for r in kept) == len(scripted.seen) == 2


def test_an_underestimate_is_charged_persisted_and_stops_the_run(tmp_path: Path) -> None:
    inner = ScriptedProvider(
        [("final", "{}")], tokens_per_turn=(1_200, 50), reservation=(1_000, 50)
    )
    ledger_path = tmp_path / "attempts.jsonl"
    with ledger_path.open("w", encoding="utf-8") as ledger:
        capped = ev.BudgetedProvider(inner, PRICE, Decimal("1.00"), ledger)
        with pytest.raises(ev.ReservationExceeded):
            capped.respond(REQ)
    rows = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines()]
    assert [r["event"] for r in rows] == ["sent", "charged"]  # both written before raising
    assert rows[1]["input_tokens"] == 1_200 and rows[1]["charged_usd"] == "0.00125"
    assert capped.budget.spent_usd == capped.charged_usd == Decimal("0.00125")


def test_a_timeout_persists_its_reserved_charge(tmp_path: Path) -> None:
    ledger_path = tmp_path / "attempts.jsonl"
    with ledger_path.open("w", encoding="utf-8") as ledger:
        capped = ev.BudgetedProvider(_failing("unknown"), PRICE, Decimal("1.00"), ledger)
        with pytest.raises(ProviderError):
            capped.respond(REQ)
    rows = [json.loads(line) for line in ledger_path.read_text(encoding="utf-8").splitlines()]
    assert rows[1]["basis"] == "reserved_upper_bound" and rows[1]["charged_usd"] == "0.11"


def test_the_boundary_admits_an_exact_fit_and_refuses_one_token_more() -> None:
    inner = ScriptedProvider([("final", "{}")], tokens_per_turn=(100_000, 10_000))  # $0.11
    capped = ev.BudgetedProvider(inner, PRICE, Decimal("1.00"))
    capped.budget.spent_usd = Decimal("0.89")  # exactly one reservation of room remains
    capped.respond(REQ)
    assert capped.budget.spent_usd == Decimal("1.00")
    inner.reservation = (1, 0)
    with pytest.raises(BudgetExceeded):  # one more token would cross the cap: never sent
        capped.respond(REQ)
    assert len(inner.seen) == 1


def test_a_live_run_refuses_a_nonempty_output_directory(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("no client before the output directory is checked")

    monkeypatch.setattr("ledgerlens.evaluation.openai_provider.make_client", forbidden)
    (tmp_path / "predictions.partial.jsonl").write_text("{}\n", encoding="utf-8")
    config = ev.EVALUATIONS_DIR / "configs" / "m5-investigation-live.toml"
    argv = ["--config", str(config), "--out", str(tmp_path), "--allow-live"]
    assert ev.main(argv) == 2
    assert (tmp_path / "predictions.partial.jsonl").read_text(encoding="utf-8") == "{}\n"
    assert ev.main(["--config", str(config), "--allow-live"]) == 2  # no --out: no ledger


def test_an_aborted_run_writes_spend_and_no_results(tmp_path: Path) -> None:
    capped = ev.BudgetedProvider(_failing("unknown"), PRICE, Decimal("1.00"))
    with pytest.raises(ProviderError):
        capped.respond(REQ)
    (tmp_path / "results.json").write_text("{}", encoding="utf-8")  # stale files from a
    (tmp_path / "report.md").write_text("# old", encoding="utf-8")  # reused mock directory
    ev._write_aborted(tmp_path, {"experiment": "x"}, "aborted_budget", "over", capped, True)
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert not (tmp_path / "results.json").exists() and not (tmp_path / "report.md").exists()
    assert (manifest["status"], manifest["spent_usd"], manifest["paid_calls"]) == (
        "aborted_budget",
        "0.11",
        1,
    )
    assert manifest["ledger_reconciled"] is True


def test_reconciliation_flags_an_unrecorded_charge() -> None:
    capped = ev.BudgetedProvider(_failing("unknown"), PRICE, Decimal("1.00"))
    with pytest.raises(ProviderError):
        capped.respond(REQ)
    accounting = ev.reconcile([], capped)  # the charge is in the account, not in any record
    assert accounting["reconciled"] is False and accounting["attempts"] == 1


def _row(case: str, correct: bool, *, scenario: str = "price_discrepancy") -> dict[str, Any]:
    gold = "hold_for_credit_note"
    return {
        "case": case,
        "scenario": scenario,
        "superseded": False,
        "final_correct": correct,
        "success": correct,
        "gold": gold,
        "final": gold if correct else "abstain",
    }


def test_the_bootstrap_is_seeded_and_paired() -> None:
    cases = [f"c{i}" for i in range(10)]
    items = {
        "A": [_row(c, i % 2 == 0) for i, c in enumerate(cases)],
        "B": [_row(c, True) for c in cases],
        "C": [_row(c, True) for c in cases],
    }
    first = ev.paired_bootstrap(items, [])
    assert first == ev.paired_bootstrap(items, [])  # fixed seed: identical
    assert (first["resamples"], first["seed"], first["clusters"]) == (1000, 1234, 10)
    assert first["metrics"]["A"]["final_accuracy"]["estimate"] == 0.5
    lo, hi = first["metrics"]["A"]["final_accuracy"]["ci95"]
    assert lo is not None and hi is not None and lo < 0.5 < hi
    # B and C agree on every item: on paired draws their difference is exactly zero
    assert first["differences"]["C-B"]["final_accuracy"] == {"estimate": 0.0, "ci95": [0.0, 0.0]}
    assert list(first["differences"]) == ["B-A", "C-A", "C-B"]
    assert first["differences"]["B-A"]["final_accuracy"]["estimate"] == 0.5


def test_an_injected_case_is_resampled_with_its_clean_case() -> None:
    pairs = [{"injected": "c1-inj", "clean_case": "c1", "pair": "P1"}]
    items = {
        "B": [_row("c1", True), _row("c1-inj", True), _row("c2", False)],
        "C": [_row("c1", True), _row("c1-inj", False), _row("c2", False)],
    }
    boot = ev.paired_bootstrap(items, pairs)
    assert boot["clusters"] == 2  # {c1, c1-inj} and {c2}
    # whole clusters only: a draw of 2 clusters gives C-B of -1/2 (the pair twice), -1/3 or 0;
    # resampling items independently could also give -1 (only the injected item drawn)
    lo, hi = boot["differences"]["C-B"]["final_accuracy"]["ci95"]
    assert {lo, hi} <= {-0.5, -0.3333, 0.0}


def test_superseded_items_are_not_resampled() -> None:
    superseded = {**_row("c1", False, scenario="quantity_discrepancy"), "superseded": True}
    items = {"A": [_row("c1", True), superseded]}
    boot = ev.paired_bootstrap(items, [])
    assert boot["metrics"]["A"]["final_accuracy"] == {"estimate": 1.0, "ci95": [1.0, 1.0]}


def test_the_preliminary_config_keeps_the_dev_limits_under_a_one_dollar_cap() -> None:
    configs = ev.EVALUATIONS_DIR / "configs"
    prelim = ev.load_config(configs / "m5-investigation-preliminary.toml")
    live = ev.load_config(configs / "m5-investigation-live.toml")
    assert prelim.budget_usd == Decimal("1.00") and prelim.limits == live.limits
    assert prelim.limits.token_budget == 60_000
    assert (prelim.provider, prelim.model, prelim.configs) == (
        "openai",
        "gpt-6-luna",
        ("A", "B", "C"),
    )
    assert prelim.dataset.name == "prelim-investigation-v1"


def test_distinct_reference_values_are_bound_to_the_document_and_version() -> None:
    expected = {
        "invoice_number@invoice:new": "R-122",
        "invoice_number@invoice:old": "R-121",
        "contract_unit_price:BOX-08@contract:C-20/A1": "50.00",
        "contract_unit_price:BOX-08@contract:C-20/A2": "55.00",
    }

    def invoice_number(source: str, number: str) -> dict[str, Any]:
        return {"field": "invoice_number", "evidence_id": source, "value": number}

    def price(version: str, amount: str) -> dict[str, Any]:
        return {
            "field": "contract_unit_price",
            "item_code": "BOX-08",
            "evidence_id": f"contract:C-20/{version}#chunk:2",
            "value": amount,
        }

    claims = [
        invoice_number("invoice:new", "R-122"),
        invoice_number("similar:old", "R-121"),
        invoice_number("invoice:old", "R-121"),
        invoice_number("invoice:new", "R-121"),
        invoice_number("similar:unrelated", "R-121"),
        price("A1", "50"),
        price("A2", "55.00"),
        price("A1", "55.00"),
        price("base", "50.00"),
        {"field": "po_order_date", "value": "2026-02-01"},
    ]
    assert [ev._claim_correct(c, expected) for c in claims] == [
        True,
        True,
        True,
        False,
        False,
        True,
        True,
        False,
        False,
        None,
    ]
    item = ev.score_item(
        _pred(claim_checks=[dict(c, exists=True, structural=True) for c in claims]),
        {**GOLD, "claims": expected},
    )
    assert (item["claims_scored"], item["claims_correct"]) == (9, 5)
