"""M7.3 investigations on throwaway databases (`pnpm run check:db`).

- **Fidelity:** every dev-investigation-v1 case, loaded into its own workspace with its own
  invoice accepted, replays the frozen dev-v4 run: configuration A (the rules) gives the
  recorded final labels with any embedder; B and C (recorded) give them through today's
  validator, with the recorded requests and tool trace reproduced, when the pinned bge model is
  cached (the embedder the recording retrieved with). Without it that test is skipped, never
  passed, and the other tests prove a recording is then refused.
- **Guards:** what cannot be investigated and why; modes per configuration; one active run;
  a deterministic run is not repeated; a replay that does not reproduce its recording fails.
- **Live:** refused unless armed and confirmed and within the budget, with a mocked provider
  only (no test calls a paid API); charged from reported usage, in the shared live ledger.
"""

import json
from collections.abc import Iterator
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.demo.catalogue import EVALUATIONS_DIR, INVESTIGATION, Catalogue
from ledgerlens.demo.investigations import run_investigation, start_investigation
from ledgerlens.demo.jobs import interrupt_active_jobs
from ledgerlens.demo.services import MemoEmbedder, exact_cost
from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.investigation.prompts import AgentRequest
from ledgerlens.investigation.providers import MockAgentProvider, ModelTurn, ScriptedProvider
from ledgerlens.retrieval.embeddings import (
    Embedder,
    FastEmbedEmbedder,
    HashEmbedder,
    ModelIntegrityError,
)
from tests.api.conftest import Api, MakeApi
from tests.api.test_demo_api import _floats, _problem
from tests.synthetic.test_scenarios import _ground_truth

pytestmark = pytest.mark.postgres

CASES = sorted(p.stem for p in (EVALUATIONS_DIR / INVESTIGATION / "world").glob("*.json"))
RUN = "/api/investigations"


def _case_invoice(case: str) -> dict[str, Any]:
    world = json.loads(
        (EVALUATIONS_DIR / INVESTIGATION / "world" / f"{case}.json").read_text(encoding="utf-8")
    )
    invoice: dict[str, Any] = world["invoice"]
    return invoice


_SAMPLE: list[bytes] = []


def _accept(api: Api, demo_case: str, invoice: dict[str, Any]) -> int:
    """Load the case, add a PDF (its sample, else another case's), extract it offline and
    accept ``invoice`` as the reviewer's correction. Returns the invoice id."""
    ws = api.workspace(demo_case)
    response = api.client.post(f"/api/workspaces/{ws}/documents/sample")
    if response.status_code == 409:  # inv-015: no sample PDF; any PDF can be uploaded
        if not _SAMPLE:
            catalogue = Catalogue()
            pdf = catalogue.sample_pdf(catalogue.get("dev-investigation-v1/inv-001"))  # type: ignore[arg-type]
            assert pdf is not None
            _SAMPLE.append(pdf)
        response = api.client.post(
            f"/api/workspaces/{ws}/documents",
            files={"file": ("invoice.pdf", _SAMPLE[0], "application/pdf")},
        )
    assert response.status_code in (200, 201), response.text
    extraction = api.extract(response.json()["id"])["result_id"]
    accepted = api.json(
        "POST", f"/api/extractions/{extraction}/accept", 201, json={"invoice": invoice}
    )
    return int(accepted["invoice_id"])


def _accept_case(api: Api, case: str) -> int:
    return _accept(api, f"dev-investigation-v1/{case}", _case_invoice(case))


def _run(api: Api, invoice_id: int, config: str, mode: str, **body: Any) -> dict[str, Any]:
    """Start a run and return it finished (background tasks run before the client returns)."""
    response = api.client.post(
        f"/api/invoices/{invoice_id}/investigations", json={"config": config, "mode": mode, **body}
    )
    assert response.status_code in (200, 202), response.text
    run: dict[str, Any] = api.json("GET", f"{RUN}/{response.json()['id']}", 200)
    return run


def _recorded_labels(api: Api, case: str, config: str) -> dict[str, str | None]:
    rows = api.services.investigations._rows[(case, config)]
    return {r.exception_id: r.data["final_label"] for r in rows}


TIMINGS = ("elapsed_s", "latency_s")  # seconds: the only numbers that are not exact


def _untimed(value: Any) -> Any:
    """``value`` without its timings: no amount, quantity or rate may be a JSON number."""
    if isinstance(value, dict):
        return {k: _untimed(v) for k, v in value.items() if k not in TIMINGS}
    if isinstance(value, list):
        return [_untimed(v) for v in value]
    return value


def _recording_embedder() -> str:
    results = EVALUATIONS_DIR / "results/2026-12-19-m5-investigation-live-luna-dev-v4/results.json"
    return str(json.loads(results.read_text(encoding="utf-8"))["embedder"])


def _bge() -> Embedder:
    try:
        return MemoEmbedder(FastEmbedEmbedder())
    except ModelIntegrityError:
        pytest.skip("the pinned bge model is not cached (fetch it with --allow-download)")


@pytest.fixture(scope="module")
def bge() -> Iterator[Embedder]:
    yield _bge()


def test_recorded_runs_replay_the_frozen_labels(make_api: MakeApi, bge: Embedder) -> None:
    api = make_api(embedder=bge)
    replayed = 0
    for case in CASES:
        invoice_id = _accept_case(api, case)
        overview = api.json("GET", f"/api/invoices/{invoice_id}/investigations", 200)
        assert overview["investigable"], (case, overview["reason"])
        assert all(
            m["available"] for o in overview["options"] for m in o["modes"] if m["mode"] != "live"
        )
        for config, mode in (("A", "rules"), ("B", "recorded"), ("C", "recorded")):
            run = _run(api, invoice_id, config, mode)
            assert run["status"] == "succeeded", (case, config, run["error"])
            assert run["cost_usd"] == "0" and not _floats(_untimed(run))
            expected = _recorded_labels(api, case, config)
            got = {r["exception_key"]: r["final_label"] for r in run["recommendations"]}
            assert got == expected, (case, config)
            for rec in run["recommendations"]:
                cited = {e["evidence_id"] for e in rec["evidence"]}
                assert {c["evidence_id"] for c in rec["claims"] if c["exists"]} <= cited
                if mode == "recorded":
                    assert rec["recorded"]["final_label"] == rec["final_label"]
                    assert run["recorded_from"].endswith("m5-investigation-live-luna-dev-v4")
                    replayed += 1
    assert replayed == 32  # 16 exceptions x B and C, a superseded one included


def test_configuration_a_reproduces_the_rules_with_any_embedder(api: Api) -> None:
    for case in CASES:
        invoice_id = _accept_case(api, case)
        run = _run(api, invoice_id, "A", "rules")
        assert run["status"] == "succeeded"
        got = {r["exception_key"]: r["final_label"] for r in run["recommendations"]}
        assert got == _recorded_labels(api, case, "A"), case
        overview = api.json("GET", f"/api/invoices/{invoice_id}/investigations", 200)
        for option in overview["options"]:
            if option["config"] != "A":  # recorded with bge: refused under the hash embedder
                recorded = next(m for m in option["modes"] if m["mode"] == "recorded")
                assert not recorded["available"] and "bge" in recorded["reason"]
    response = api.client.post(
        f"/api/invoices/{invoice_id}/investigations", json={"config": "B", "mode": "recorded"}
    )
    _problem(response, 409, "recording_unavailable")


def test_the_run_shows_its_evidence_trace_and_decisions(api: Api) -> None:
    by_case = {case: _accept_case(api, case) for case in ("inv-001", "inv-011", "inv-012")}
    workspaces = api.json("GET", "/api/workspaces", 200)
    assert {w["counts"]["contract_versions"] for w in workspaces} == {20}  # each its own corpus

    price = _run(api, by_case["inv-001"], "A", "rules")["recommendations"]
    (rec,) = price
    assert (rec["final_label"], rec["raw_label"], rec["override"]) == (
        "hold_for_credit_note",
        "hold_for_credit_note",
        False,
    )
    assert rec["impact"] == {
        "net_difference": "3400.00",
        "tax_difference": "612.00",
        "gross_difference": "4012.00",
    }
    assert rec["usage"]["model_calls"] == 0 and rec["rule_check"]["agrees"]
    ok = [s for s in rec["trace"] if s["status"] == "ok"]
    assert ok and all(s["result"] is not None for s in ok)
    assert [s["tool"] for s in rec["trace"]][:2] == ["get_exception", "get_invoice"]
    search = next(s for s in rec["trace"] if s["tool"] == "search_contracts")
    assert search["result"]["results"] and all(
        r["evidence_id"].startswith("contract:") for r in search["result"]["results"]
    )
    ids = {e["evidence_id"]: e for e in rec["evidence"]}
    for claim in rec["claims"]:
        assert claim["exists"] and claim["evidence_id"] in ids  # every citation resolves
    chunk = next(e for e in rec["evidence"] if e["kind"] == "contract_chunk")
    assert chunk["text"] and chunk["contract_id"] and chunk["version"]

    duplicate, quantity = _run(api, by_case["inv-011"], "A", "rules")["recommendations"]
    assert duplicate["scenario"] == "potential_duplicate"
    assert duplicate["final_label"] == "reject_duplicate"
    assert quantity["superseded"] and quantity["final_label"] is None and not quantity["trace"]

    (auth,) = _run(api, by_case["inv-012"], "A", "rules")["recommendations"]
    assert auth["final_label"] == "escalate_missing_authorization"  # §6.4 whatever was proposed


def test_what_cannot_be_investigated_says_why(api: Api) -> None:
    for case, reason in (
        ("doc-0002", "only invoices routed to exceptions"),  # clear
        ("doc-0041", "manual review is never investigated"),
    ):
        invoice_id = _accept(
            api, f"dev-matching-v2/{case}", _ground_truth(case).model_dump(mode="json")
        )
        overview = api.json("GET", f"/api/invoices/{invoice_id}/investigations", 200)
        assert not overview["investigable"] and reason in overview["reason"]
        assert overview["options"] == [] and overview["runs"] == []
        response = api.client.post(
            f"/api/invoices/{invoice_id}/investigations", json={"config": "A", "mode": "rules"}
        )
        _problem(response, 409, "not_investigable")
    history = api.json(
        "GET", f"/api/workspaces/{api.workspace('dev-matching-v2/doc-0029')}/invoices", 200
    )
    prior = history["items"][0]["id"]
    overview = api.json("GET", f"/api/invoices/{prior}/investigations", 200)
    assert "case history" in overview["reason"]
    _problem(api.client.get("/api/invoices/999999/investigations"), 404, "not_found")
    _problem(api.client.get(f"{RUN}/999999"), 404, "not_found")


def test_a_matching_case_runs_the_rules_without_contracts(api: Api) -> None:
    invoice_id = _accept(
        api, "dev-matching-v2/doc-0001", _ground_truth("doc-0001").model_dump(mode="json")
    )
    overview = api.json("GET", f"/api/invoices/{invoice_id}/investigations", 200)
    recorded = next(
        m
        for o in overview["options"]
        if o["config"] == "B"
        for m in o["modes"]
        if m["mode"] == "recorded"
    )
    assert not recorded["available"] and "investigation dev cases" in recorded["reason"]
    run = _run(api, invoice_id, "A", "rules")
    assert run["status"] == "succeeded"
    (rec,) = run["recommendations"]
    search = [s for s in rec["trace"] if s["tool"] == "search_contracts"]
    assert all(s["result"]["results"] == [] for s in search)  # no contracts: nothing retrieved


def test_modes_runs_and_repeats(api: Api) -> None:
    invoice_id = _accept_case(api, "inv-001")
    url = f"/api/invoices/{invoice_id}/investigations"
    for body in ({"config": "A", "mode": "recorded"}, {"config": "B", "mode": "rules"}):
        _problem(api.client.post(url, json=body), 422, "mode_unavailable")
    _problem(api.client.post(url, json={"config": "D", "mode": "rules"}), 422, "validation_failed")
    first = api.client.post(url, json={"config": "A", "mode": "rules"})
    assert first.status_code == 202
    again = api.client.post(url, json={"config": "A", "mode": "rules"})
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    overview = api.json("GET", url, 200)
    assert [r["id"] for r in overview["runs"]] == [first.json()["id"]]
    assert overview["runs"][0]["labels"][0]["final_label"] == "hold_for_credit_note"
    assert [e["scenario"] for e in overview["exceptions"]] == ["price_discrepancy"]

    with Session(api.engine) as session, session.begin():  # an active run blocks a second
        run = session.get_one(models.InvestigationRun, first.json()["id"])
        session.add(
            models.InvestigationRun(
                workspace_id=run.workspace_id,
                invoice_id=invoice_id,
                config="A",
                mode="rules",
                status="running",
                attempt=2,
                protocol="m5-v4",
                embedder="hash",
                reserved_usd=Decimal("0"),
                cost_usd=Decimal("0"),
            )
        )
    _problem(api.client.post(url, json={"config": "A", "mode": "rules"}), 409, "job_in_progress")
    assert interrupt_active_jobs(api.services.session_factory) == 1
    with Session(api.engine) as session:
        statuses = session.scalars(
            select(models.InvestigationRun.status).order_by(models.InvestigationRun.id)
        ).all()
    assert statuses == ["succeeded", "interrupted"]


def test_a_replay_that_differs_from_its_recording_fails(make_api: MakeApi) -> None:
    """The hash embedder under the recording's embedder name: retrieval then differs from the
    recording, which the replay must detect; so must it a reviewer's edit of the invoice."""
    impostor = HashEmbedder()
    impostor.name = _recording_embedder()
    api = make_api(embedder=impostor)
    invoice_id = _accept_case(api, "inv-001")
    for config in ("B", "C"):
        run = _run(api, invoice_id, config, "recorded")
        assert run["status"] == "failed" and run["recommendations"] == []
        assert run["error"]["code"] == "recording_mismatch", run["error"]

    edited = _case_invoice("inv-002")
    edited["notes"] = "Edited by the reviewer"  # what the model would be shown changes
    other = _accept(api, "dev-investigation-v1/inv-002", edited)
    url = f"/api/invoices/{other}/investigations"
    for config in ("B", "C"):
        _problem(
            api.client.post(url, json={"config": config, "mode": "recorded"}),
            409,
            "recording_unavailable",
        )
    overview = api.json("GET", url, 200)
    assert overview["runs"] == []
    assert all(
        not m["available"]
        for o in overview["options"]
        for m in o["modes"]
        if m["mode"] == "recorded"
    )


def test_live_runs_are_armed_confirmed_budgeted_and_charged(make_api: MakeApi) -> None:
    off = make_api()
    invoice_id = _accept_case(off, "inv-001")
    url = f"/api/invoices/{invoice_id}/investigations"
    _problem(off.client.post(url, json={"config": "C", "mode": "live"}), 403, "live_disabled")

    poor = make_api(live_ai="armed", live_budget_usd="0.01")
    invoice_id = _accept_case(poor, "inv-001")
    url = f"/api/invoices/{invoice_id}/investigations"
    body = {"config": "C", "mode": "live", "confirm_live": True}
    _problem(poor.client.post(url, json=body), 409, "budget_exhausted")  # reserves 0.03 USD

    api = make_api(live_ai="armed", live_budget_usd="0.25")
    provider = MockAgentProvider()
    calls: list[str] = []

    def live() -> MockAgentProvider:
        calls.append("built")
        return provider

    api.services.live_agent_provider = live
    invoice_id = _accept_case(api, "inv-001")
    url = f"/api/invoices/{invoice_id}/investigations"
    _problem(
        api.client.post(url, json={"config": "C", "mode": "live"}),
        400,
        "live_confirmation_required",
    )
    assert calls == []  # nothing was built, let alone called, before confirmation
    run = _run(api, invoice_id, "C", "live", confirm_live=True)
    assert run["status"] == "succeeded" and run["model"] == "gpt-6-luna"
    assert run["reserved_usd"] == "0.03"  # 60,000 tokens at the higher (output) price
    (rec,) = run["recommendations"]
    assert rec["usage"]["model_calls"] >= 2 and rec["recorded"] is None
    usage = Usage(rec["usage"]["input_tokens"], rec["usage"]["output_tokens"])
    cost = exact_cost(usage, api.services.live_price())
    assert Decimal(run["cost_usd"]) == cost > 0
    with Session(api.engine) as session:
        charge = session.scalars(
            select(models.LiveCharge).where(models.LiveCharge.run_id == run["id"])
        ).one()
        assert (charge.amount_usd, charge.basis, charge.job_id) == (cost, "usage", None)
    _problem(api.client.post(url, json=body), 409, "live_result_exists")
    meta = api.json("GET", "/api/meta", 200)
    assert Decimal(meta["live_ai"]["spent_usd"]) == cost


def test_recorded_c_checks_values_even_when_identifiers_match(
    make_api: MakeApi, bge: Embedder
) -> None:
    api = make_api(embedder=bge)
    edited = _case_invoice("inv-001")
    edited["invoice_number"] = "REVIEWER-CHANGED"
    invoice = _accept(api, "dev-investigation-v1/inv-001", edited)
    url = f"/api/invoices/{invoice}/investigations"
    _problem(
        api.client.post(url, json={"config": "C", "mode": "recorded"}), 409, "recording_unavailable"
    )
    assert _run(api, invoice, "A", "rules")["status"] == "succeeded"

    # A change between queueing and execution must also be caught by the worker.
    invoice = _accept_case(api, "inv-001")
    with Session(api.engine) as s, s.begin():
        run, _ = start_investigation(s, api.services, invoice, "C", "recorded")
        run_id = run.id
        s.get_one(models.Invoice, invoice).notes = "New note on the same document"
    run_investigation(api.services, run_id)
    failed = api.json("GET", f"{RUN}/{run_id}", 200)
    assert failed["error"]["code"] == "recording_mismatch" and failed["recommendations"] == []

    # The same contract/version/clause ids do not imply the same contract text.
    invoice = _accept_case(api, "inv-001")
    with Session(api.engine) as s, s.begin():
        workspace = s.get_one(models.Invoice, invoice).workspace_id
        chunks = s.scalars(
            select(models.ContractChunk)
            .join(models.ContractVersion)
            .where(models.ContractVersion.workspace_id == workspace)
        ).all()
        assert chunks
        for chunk in chunks:
            chunk.text += " Extra terms."
    failed = _run(api, invoice, "C", "recorded")
    assert failed["error"]["code"] == "recording_mismatch" and failed["recommendations"] == []


def test_same_exception_different_amount_is_stale(api: Api) -> None:
    invoice = _accept_case(api, "inv-001")
    with Session(api.engine) as s, s.begin():
        po_id = s.get_one(models.MatchOutcome, invoice).purchase_order_id
        assert po_id is not None
        s.get_one(models.PurchaseOrder, po_id).lines[0].unit_price = Decimal("297.00")
    url = f"/api/invoices/{invoice}/investigations"
    assert not api.json("GET", url, 200)["investigable"]
    _problem(api.client.post(url, json={"config": "A", "mode": "rules"}), 409, "not_investigable")


def test_pre_0008_investigation_workspace_needs_reloading(api: Api) -> None:
    invoice = _accept_case(api, "inv-001")
    with Session(api.engine) as s, s.begin():
        workspace = s.get_one(models.Invoice, invoice).workspace_id
        s.get_one(models.Workspace, workspace).source_ids = None
        for contract in s.scalars(select(models.ContractVersion)):
            s.delete(contract)
    overview = api.json("GET", f"/api/invoices/{invoice}/investigations", 200)
    assert not overview["investigable"] and "Load the case again" in overview["reason"]


def test_live_run_blocks_delete_until_settled(make_api: MakeApi) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.25")
    invoice = _accept_case(api, "inv-001")
    with Session(api.engine) as s, s.begin():
        run, _ = start_investigation(s, api.services, invoice, "C", "live", confirm_live=True)
        url = f"/api/workspaces/{run.workspace_id}"
        run_id = run.id
    _problem(api.client.delete(url), 409, "job_in_progress")

    def check_running(request: AgentRequest) -> ModelTurn:
        _problem(api.client.delete(url), 409, "job_in_progress")
        return ModelTurn("final", Usage(100, 50), text="{}")

    provider = ScriptedProvider([check_running])
    api.services.live_agent_provider = lambda: provider
    run_investigation(api.services, run_id)
    assert provider.seen and api.json("GET", f"{RUN}/{run_id}", 200)["status"] == "succeeded"
    assert api.client.delete(url).status_code == 204
    with Session(api.engine) as s:
        row = s.scalars(select(models.LiveCharge)).one()
        assert row.basis == "usage" and row.amount_usd > 0 and row.settled_at is not None


def test_live_attempts_keep_partial_usage_and_uncertainty(make_api: MakeApi) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.25")
    first: tuple[str, Any] = ("tool", ("get_exception", {"exception_id": "EX-inv-001-price"}))

    def broken(request: AgentRequest) -> ModelTurn:
        raise ValueError("malformed provider response")

    def timeout(request: AgentRequest) -> ModelTurn:
        raise ProviderError("timeout", billing="unknown")

    def refused(request: AgentRequest) -> ModelTurn:
        raise ProviderError("refused", billing="not_billed")

    def billed(request: AgentRequest) -> ModelTurn:
        raise ProviderError("billed", billing="billed", usage=Usage(75, 25))

    for provider, usage, basis in (
        (ScriptedProvider([refused]), Usage(), "not_billed"),
        (ScriptedProvider([billed]), Usage(75, 25), "usage"),
        (ScriptedProvider([timeout]), Usage(100, 50), "unknown"),
        (ScriptedProvider([first, broken], reservation=(300, 150)), Usage(400, 200), "unknown"),
    ):

        def build(p: ScriptedProvider = provider) -> ScriptedProvider:
            return p

        api.services.live_agent_provider = build
        run = _run(api, _accept_case(api, "inv-001"), "C", "live", confirm_live=True)
        with Session(api.engine) as s:
            row = s.scalars(
                select(models.LiveCharge).where(models.LiveCharge.run_id == run["id"])
            ).one()
            assert row.basis == basis and row.settled_at is not None
            assert (
                row.amount_usd
                == Decimal(run["cost_usd"])
                == exact_cost(usage, api.services.live_price())
            )
