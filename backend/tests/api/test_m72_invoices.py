"""M7.2 invoice history, detail and comparison on throwaway databases (`pnpm run check:db`).

The comparison must agree with deterministic matching on every dev-matching-v2 scenario: each
case's printed invoice (its ground truth) is accepted in its own workspace, and the stored
outcome, the frozen expectation and the comparison's displayed arithmetic are checked against
each other. Offline only: rules extraction, no provider."""

import json
from collections import Counter
from typing import Any

import pytest

from tests.api.conftest import Api
from tests.api.test_demo_api import MATCHING_EXPECTED, _floats, _problem
from tests.synthetic.test_scenarios import SCENARIOS_V2, _ground_truth

pytestmark = pytest.mark.postgres

CASES = sorted(path.stem for path in (SCENARIOS_V2 / "world").glob("*.json"))


def _accept_ground_truth(api: Api, case: str) -> tuple[int, dict[str, Any]]:
    """Load ``case``, add its sample PDF, extract it offline and accept its printed invoice
    (the ground truth, as a reviewer's correction): returns (workspace, accept result)."""
    ws = api.workspace(f"dev-matching-v2/{case}")
    document = api.sample(ws)
    extraction_id = api.extract(document["id"], "rules")["result_id"]
    invoice = _ground_truth(case).model_dump(mode="json")
    accepted = api.json(
        "POST", f"/api/extractions/{extraction_id}/accept", 201, json={"invoice": invoice}
    )
    return ws, accepted


def test_every_scenario_detail_and_comparison_agree_with_matching(api: Api) -> None:
    assert len(CASES) == 50
    seen: Counter[str] = Counter()  # proves every branch of _check_rows ran
    for case in CASES:
        expected = json.loads((MATCHING_EXPECTED / f"{case}.json").read_text(encoding="utf-8"))
        flags = {rule for rule, value in expected["rules"].items() if value["flag"]}
        ws, accepted = _accept_ground_truth(api, case)
        invoice_id = accepted["invoice_id"]

        detail = api.json("GET", f"/api/invoices/{invoice_id}", 200)
        outcome = detail["outcome"]
        assert (outcome["status"], outcome["route"]) == (expected["status"], expected["route"])
        assert {e["scenario"] for e in detail["exceptions"]} == flags, case
        assert [e["id"] for e in detail["exceptions"]] == [e["id"] for e in accepted["exceptions"]]
        assert detail["origin"] == "accepted" and detail["source"]["extraction_mode"] == "rules"
        assert not _floats(detail), case

        comparison = api.json("GET", f"/api/invoices/{invoice_id}/comparison", 200)
        assert not _floats(comparison), case
        assert (comparison["status"], comparison["route"]) == (outcome["status"], outcome["route"])
        assert comparison["exceptions"] == detail["exceptions"]
        _check_rows(case, comparison, outcome)
        seen[outcome["status"]] += 1
        for row in comparison["rows"]:
            seen.update(row["flags"])
            if outcome["status"] == "matched" and row["po"] is None:
                seen["not_on_po"] += 1

        listed = api.json("GET", f"/api/workspaces/{ws}/invoices", 200)["items"]
        mine = [item for item in listed if item["id"] == invoice_id]
        assert len(mine) == 1 and mine[0]["outcome"] == {
            "status": expected["status"],
            "route": expected["route"],
        }
        history = [item for item in listed if item["id"] != invoice_id]
        assert all(item["origin"] == "case" and item["outcome"] is None for item in history)
    for branch in ("price_discrepancy", "quantity_discrepancy", "not_on_po", "unmatched_po"):
        assert seen[branch] > 0, (branch, seen)


def _check_rows(case: str, comparison: dict[str, Any], outcome: dict[str, Any]) -> None:
    """The displayed values and the stored flags tell the same story, line by line."""
    rows = comparison["rows"]
    evidence = {e["scenario"]: e["evidence"] for e in comparison["exceptions"]}
    if outcome["status"] != "matched":
        assert comparison["purchase_order"] is None, case
        assert all(r["po"] is None and r["received"] is None and not r["flags"] for r in rows)
        return
    assert comparison["purchase_order"] == outcome["purchase_order"], case
    unmatched = {r["item_code"] for r in rows if r["po"] is None}
    assert unmatched == set(outcome["unmatched_items"]), case

    price = evidence.get("price_discrepancy", {}).get("lines", [])
    quantity = evidence.get("quantity_discrepancy", {}).get("lines", [])
    price_lines = {line["line_index"]: line for line in price}
    quantity_lines = {line["item_code"]: line for line in quantity}
    invoiced = Counter[str]()
    for row in rows:
        invoiced[row["item_code"]] += row["invoice"]["qty"]
    for row in rows:
        flagged_price = "price_discrepancy" in row["flags"]
        assert flagged_price == (row["line_index"] in price_lines), case
        if row["po"] is None:
            assert row["price"] is None and not flagged_price, case
            continue
        # §6.1, displayed: the stored flag and the displayed check agree exactly
        assert row["price"]["exceeds"] == flagged_price, (case, row)
        if flagged_price:
            stored = price_lines[row["line_index"]]
            assert stored["limit"] == row["price"]["limit"], case
            assert stored["difference"] == row["price"]["difference"].lstrip("-"), case
            assert stored["po_unit_price"] == row["po"]["unit_price"], case
        # §6.2, displayed: receipts visible on the matching date, as detect counted them
        flagged_quantity = "quantity_discrepancy" in row["flags"]
        assert flagged_quantity == (row["item_code"] in quantity_lines), case
        received = row["received"]
        assert received["net_received"] == received["qty_received"] - received["qty_rejected"]
        if flagged_quantity:
            stored_q = quantity_lines[row["item_code"]]
            assert row["quantity"] == stored_q, case
            assert stored_q["billed"] > stored_q["net_received"], case
            assert (received["qty_received"], received["qty_rejected"]) == (
                stored_q["qty_received"],
                stored_q["qty_rejected"],
            ), case
            assert stored_q["this_invoice_qty"] == invoiced[row["item_code"]], case
        else:
            assert row["quantity"] is None, case
            # not flagged: even this invoice alone does not exceed what was received
            assert invoiced[row["item_code"]] <= received["net_received"], (case, row)


def test_history_lists_newest_first_filters_and_pages(api: Api) -> None:
    ws, accepted = _accept_ground_truth(api, "doc-0029")  # duplicate + quantity, 2 priors
    other, _ = _accept_ground_truth(api, "doc-0002")  # clear, in another workspace
    page = api.json("GET", f"/api/workspaces/{ws}/invoices", 200)
    items = page["items"]
    assert [item["id"] for item in items] == sorted((item["id"] for item in items), reverse=True)
    assert len(items) == 3 and page["next_cursor"] is None
    assert items[0]["id"] == accepted["invoice_id"] and items[0]["origin"] == "accepted"
    assert {e["scenario"] for e in items[0]["exceptions"]} == {
        "potential_duplicate",
        "quantity_discrepancy",
    }
    assert all(item["workspace_id"] == ws for item in items)  # never another workspace's

    def ids(**query: Any) -> list[int]:
        found = api.json("GET", f"/api/workspaces/{ws}/invoices", 200, params=query)
        return [item["id"] for item in found["items"]]

    assert ids(route="exceptions") == [accepted["invoice_id"]]
    assert ids(route="clear") == [] and ids(route="manual_review") == []
    assert ids(scenario="potential_duplicate") == [accepted["invoice_id"]]
    assert ids(scenario="price_discrepancy") == []
    assert (
        api.json("GET", f"/api/workspaces/{other}/invoices", 200, params={"route": "clear"})[
            "items"
        ][0]["outcome"]["route"]
        == "clear"
    )

    first = api.json("GET", f"/api/workspaces/{ws}/invoices", 200, params={"limit": 2})
    assert len(first["items"]) == 2 and first["next_cursor"] == first["items"][-1]["id"]
    rest = api.json(
        "GET",
        f"/api/workspaces/{ws}/invoices",
        200,
        params={"limit": 2, "cursor": first["next_cursor"]},
    )
    assert [i["id"] for i in first["items"] + rest["items"]] == [i["id"] for i in items]
    assert rest["next_cursor"] is None

    _problem(api.client.get("/api/workspaces/999999/invoices"), 404, "not_found")
    for bad in ({"route": "approved"}, {"scenario": "fraud"}, {"limit": 0}, {"cursor": 0}):
        response = api.client.get(f"/api/workspaces/{ws}/invoices", params=bad)
        _problem(response, 422, "validation_failed")


def test_case_history_has_detail_but_no_comparison(api: Api) -> None:
    ws, accepted = _accept_ground_truth(api, "doc-0029")
    history = [
        item
        for item in api.json("GET", f"/api/workspaces/{ws}/invoices", 200)["items"]
        if item["origin"] == "case"
    ]
    assert len(history) == 2
    prior = api.json("GET", f"/api/invoices/{history[0]['id']}", 200)
    assert (prior["outcome"], prior["source"], prior["exceptions"]) == (None, None, [])
    assert prior["disposition"] in ("approved", "rejected_duplicate", "pending")
    assert prior["supplier"] is not None  # case history is stored resolved
    _problem(api.client.get(f"/api/invoices/{history[0]['id']}/comparison"), 409, "not_matched")
    _problem(api.client.get("/api/invoices/999999"), 404, "not_found")
    _problem(api.client.get("/api/invoices/999999/comparison"), 404, "not_found")

    # the duplicate's candidates are this workspace's own history invoices
    detail = api.json("GET", f"/api/invoices/{accepted['invoice_id']}", 200)
    (duplicate,) = [e for e in detail["exceptions"] if e["scenario"] == "potential_duplicate"]
    assert {int(c["invoice_id"]) for c in duplicate["evidence"]["candidates"]} <= {
        item["id"] for item in history
    }


def test_detail_shows_the_reviewer_correction_and_its_validation(api: Api) -> None:
    ws = api.workspace("dev-matching-v2/doc-0001")
    document = api.sample(ws)
    extraction_id = api.extract(document["id"])["result_id"]
    extraction = api.json("GET", f"/api/extractions/{extraction_id}", 200)
    edited = json.loads(json.dumps(extraction["invoice"]))
    edited["lines"][0]["unit_price"] = "1.00"  # line_net no longer agrees: invalid arithmetic
    accepted = api.json(
        "POST", f"/api/extractions/{extraction['id']}/accept", 201, json={"invoice": edited}
    )
    detail = api.json("GET", f"/api/invoices/{accepted['invoice_id']}", 200)
    assert detail["lines"][0]["unit_price"] == "1.00"
    assert detail["validation"]["status"] == "invalid"
    assert detail["outcome"]["route"] == "manual_review"
    assert detail["outcome"]["reasons"] == ["invalid_arithmetic"]
    assert detail["source"]["edited_fields"] == ["lines[0].unit_price"]
    comparison = api.json("GET", f"/api/invoices/{accepted['invoice_id']}/comparison", 200)
    assert comparison["purchase_order"] is None and comparison["exceptions"] == []
