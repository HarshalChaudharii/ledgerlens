"""M7.4 simulated review on throwaway databases (`pnpm run check:db`).

- **Append-only, with provenance:** each review keeps its decision, label, reason, reviewer
  name, timestamp and the label it reviewed; the latest is current, earlier ones stay.
- **No side effects:** reviews change no invoice, match outcome, exception, run or
  recommendation: the recommendation's evidence and validator outcome read exactly as before.
- **Validation:** an override needs another label from the closed set (never abstain) and a
  reason; a superseded exception cannot be reviewed.
- **Queue:** the latest successful run of each configuration, pending first.
"""

from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.investigation.providers import MockAgentProvider
from tests.api.conftest import Api, MakeApi
from tests.api.test_demo_api import _problem
from tests.api.test_m73_investigations import RUN, _accept_case, _run

pytestmark = pytest.mark.postgres

ACCEPT = {"decision": "accept", "reviewer_name": "  Asha  "}
OVERRIDE = {
    "decision": "override",
    "override_label": "request_po_amendment",
    "reason": "Contract A2 was signed after the PO; the buyer will amend it.",
    "reviewer_name": "Ravi",
}
REVIEW_FIELDS = ("review", "review_count")


def _reviews(rec_id: int) -> str:
    return f"/api/recommendations/{rec_id}/reviews"


def _state(api: Api, invoice_id: int) -> dict[str, Any]:
    """Everything a review must not touch, as stored."""
    with Session(api.engine) as s:
        invoice = s.get_one(models.Invoice, invoice_id)
        outcome = s.get_one(models.MatchOutcome, invoice_id)
        runs = s.scalars(select(models.InvestigationRun).order_by(models.InvestigationRun.id))
        recs = s.scalars(select(models.Recommendation).order_by(models.Recommendation.id))
        return {
            "invoice": (invoice.disposition, invoice.total, invoice.notes),
            "outcome": (outcome.status, outcome.route, outcome.reasons),
            "exceptions": [
                (e.id, e.scenario, e.evidence)
                for e in s.scalars(
                    select(models.ExceptionRecord).order_by(models.ExceptionRecord.id)
                )
            ],
            "runs": [(r.id, r.status, r.cost_usd, r.finished_at) for r in runs],
            "recommendations": [
                (r.id, r.final_label, r.superseded, r.record, r.evidence, r.recorded) for r in recs
            ],
            "charges": s.scalars(select(models.LiveCharge.id)).all(),
        }


def _without_review(rec: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in rec.items() if k not in REVIEW_FIELDS}


def test_reviews_are_appended_with_provenance_and_change_nothing(api: Api) -> None:
    invoice = _accept_case(api, "inv-002")  # A recommends request_po_amendment
    run = _run(api, invoice, "A", "rules")
    (rec,) = run["recommendations"]
    assert rec["final_label"] == "request_po_amendment"
    assert (rec["review"], rec["review_count"]) == (None, 0)
    before = _state(api, invoice)

    accepted = api.json("POST", _reviews(rec["id"]), 201, json=ACCEPT)
    assert accepted["reviewer_name"] == "Asha"  # trimmed
    assert (accepted["decision"], accepted["override_label"], accepted["reason"]) == (
        "accept",
        None,
        None,
    )
    assert accepted["reviewed_label"] == "request_po_amendment"
    overridden = api.json(
        "POST",
        _reviews(rec["id"]),
        201,
        json={**OVERRIDE, "override_label": "hold_for_credit_note"},
    )
    assert overridden["created_at"] >= accepted["created_at"]

    history = api.json("GET", _reviews(rec["id"]), 200)
    assert [r["id"] for r in history["reviews"]] == [overridden["id"], accepted["id"]]
    assert history["reviewable"] and history["final_label"] == "request_po_amendment"
    assert "request_po_amendment" not in history["allowed_overrides"]
    assert "abstain" not in history["allowed_overrides"]

    after = api.json("GET", f"{RUN}/{run['id']}", 200)
    (reviewed,) = after["recommendations"]
    assert reviewed["review"] == overridden and reviewed["review_count"] == 2
    assert _without_review(reviewed) == _without_review(rec)  # label, claims, evidence, trace
    assert _state(api, invoice) == before  # no side effects anywhere
    invoice_view = api.json("GET", f"/api/invoices/{invoice}", 200)
    assert invoice_view["disposition"] == "pending"


def test_a_review_must_be_complete_and_choose_from_the_closed_set(api: Api) -> None:
    invoice = _accept_case(api, "inv-002")
    (rec,) = _run(api, invoice, "A", "rules")["recommendations"]
    url = _reviews(rec["id"])
    for body in (
        {**OVERRIDE, "override_label": None},  # an override without a label
        {**OVERRIDE, "reason": "   "},  # or a reason
        {k: v for k, v in OVERRIDE.items() if k != "reason"},
        {**ACCEPT, "override_label": "approve"},  # accepting keeps the label
        {**OVERRIDE, "override_label": "abstain"},  # a reviewer decides
        {**OVERRIDE, "override_label": "pay_now"},
        {**ACCEPT, "decision": "approve"},
        {**ACCEPT, "reviewer_name": "  "},
        {**ACCEPT, "reviewer_name": "x" * 201},
        {**OVERRIDE, "reason": "x" * 2001},
        {**ACCEPT, "reviewer_name": "A\x00B"},
        {**OVERRIDE, "reason": "PO\x00revision"},
        {**ACCEPT, "final_label": "approve"},  # no other field is accepted
    ):
        _problem(api.client.post(url, json=body), 422, "validation_failed")
    same = {**OVERRIDE, "override_label": rec["final_label"]}
    problem = _problem(api.client.post(url, json=same), 422, "validation_failed")
    assert "accept" in problem["detail"]
    _problem(api.client.post(_reviews(999_999), json=ACCEPT), 404, "not_found")
    _problem(api.client.get(_reviews(999_999)), 404, "not_found")
    assert api.json("GET", url, 200)["reviews"] == []


def test_a_superseded_exception_cannot_be_reviewed(api: Api) -> None:
    invoice = _accept_case(api, "inv-011")  # a duplicate supersedes the quantity exception
    run = _run(api, invoice, "A", "rules")
    by_scenario = {r["scenario"]: r for r in run["recommendations"]}
    superseded = by_scenario["quantity_discrepancy"]
    assert superseded["superseded"]
    body = _problem(api.client.post(_reviews(superseded["id"]), json=ACCEPT), 409, "not_reviewable")
    assert "§6.2" in body["detail"]
    history = api.json("GET", _reviews(superseded["id"]), 200)
    assert history["allowed_overrides"] == []
    assert not history["reviewable"] and history["reason"]
    queue = api.json("GET", f"/api/workspaces/{run['workspace_id']}/review-queue", 200)
    assert [i["recommendation_id"] for i in queue["items"]] == [
        by_scenario["potential_duplicate"]["id"]
    ]


def test_the_queue_shows_each_configurations_latest_run_pending_first(
    make_api: MakeApi,
) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.25")
    provider = MockAgentProvider()
    api.services.live_agent_provider = lambda: provider
    invoice = _accept_case(api, "inv-001")
    a = _run(api, invoice, "A", "rules")
    api.json("POST", _reviews(a["recommendations"][0]["id"]), 201, json=ACCEPT)
    first = _run(api, invoice, "C", "live", confirm_live=True)
    latest = _run(api, invoice, "C", "live", confirm_live=True, repeat_live=True)
    assert first["status"] == latest["status"] == "succeeded" and first["id"] != latest["id"]
    url = f"/api/workspaces/{a['workspace_id']}/review-queue"

    queue = api.json("GET", url, 200)
    assert (queue["pending"], queue["reviewed"]) == (1, 1)
    pending, reviewed = queue["items"]
    assert (pending["run_id"], pending["config"], pending["mode"]) == (latest["id"], "C", "live")
    assert pending["review"] is None and pending["model"] == "gpt-6-luna"
    assert reviewed["run_id"] == a["id"] and reviewed["review"]["decision"] == "accept"
    assert [i["run_id"] for i in api.json("GET", f"{url}?state=pending", 200)["items"]] == [
        latest["id"]
    ]
    assert [i["run_id"] for i in api.json("GET", f"{url}?state=reviewed", 200)["items"]] == [
        a["id"]
    ]
    # The earlier live run's recommendation keeps its own (empty) history and can be reviewed.
    old = first["recommendations"][0]["id"]
    api.json("POST", _reviews(old), 201, json=ACCEPT)
    assert api.json("GET", url, 200)["pending"] == 1
    _problem(api.client.get(f"{url}?state=done"), 422, "validation_failed")
    _problem(api.client.get("/api/workspaces/999999/review-queue"), 404, "not_found")


def test_reviews_go_with_their_workspace(api: Api) -> None:
    invoice = _accept_case(api, "inv-002")
    run = _run(api, invoice, "A", "rules")
    rec_id = run["recommendations"][0]["id"]
    api.json("POST", _reviews(rec_id), 201, json=ACCEPT)
    assert api.client.delete(f"/api/workspaces/{run['workspace_id']}").status_code == 204
    _problem(api.client.post(_reviews(rec_id), json=ACCEPT), 404, "not_found")
    with Session(api.engine) as s:
        assert s.scalars(select(models.Review)).all() == []
