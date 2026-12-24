"""M7.5 end-to-end: the offline demo journey through the public API (`pnpm run check:db`).

The seed (`pnpm run demo:seed`) is driven through the same HTTP routes as the screens, here with
FastAPI's test client in place of urllib: load cases, add sample PDFs, extract with the rules,
accept, investigate. The journey then continues as a visitor would: history, invoice detail,
three-way comparison, an investigation with evidence and trace, a review and the queue. No live
provider is ever called.
"""

from typing import Any

import pytest

from ledgerlens.demo import seed as cli
from ledgerlens.demo.seed import DEFAULT_CASES, Request, seed
from ledgerlens.retrieval.embeddings import Embedder
from tests.api.conftest import Api, MakeApi
from tests.api.test_m73_investigations import bge  # noqa: F401 (fixture)

pytestmark = pytest.mark.postgres

CASES = ("dev-investigation-v1/inv-001", "dev-investigation-v1/inv-011", "dev-matching-v2/doc-0007")


def _request(api: Api) -> Request:
    def request(method: str, path: str, body: Any = None) -> tuple[int, Any]:
        response = api.client.request(method, path, json=body)
        return response.status_code, response.json() if response.content else None

    return request


def test_the_seeded_offline_journey(api: Api) -> None:
    lines: list[str] = []
    seeded = seed(_request(api), CASES, poll=0, report=lines.append)
    by_case = {s.case: s for s in seeded}
    assert len(lines) == len(CASES)

    # A matching case: clear, so there is nothing to investigate.
    clean = by_case["dev-matching-v2/doc-0007"]
    assert (clean.route, clean.runs) == ("clear", {})

    # Investigation cases: A runs offline; recorded B and C need the recording's embedder,
    # which this test does not load, so they say why they are unavailable instead of running.
    price = by_case["dev-investigation-v1/inv-001"]
    assert price.route == "exceptions" and price.runs["A"] == "rules succeeded"
    assert price.runs["B"].startswith("recorded unavailable")
    assert price.runs["C"].startswith("recorded unavailable")

    # History and detail of the seeded invoice.
    ws, invoice = price.workspace_id, price.invoice_id
    history = api.json("GET", f"/api/workspaces/{ws}/invoices", 200)
    assert invoice in [i["id"] for i in history["items"]]
    detail = api.json("GET", f"/api/invoices/{invoice}", 200)
    assert detail["outcome"]["route"] == "exceptions" and detail["exceptions"]
    comparison = api.json("GET", f"/api/invoices/{invoice}/comparison", 200)
    assert any(row["flags"] for row in comparison["rows"])

    # The investigation: a recommendation per exception, with evidence and trace.
    overview = api.json("GET", f"/api/invoices/{invoice}/investigations", 200)
    (run_summary,) = overview["runs"]
    run = api.json("GET", f"/api/investigations/{run_summary['id']}", 200)
    rec = run["recommendations"][0]
    assert rec["final_label"] and rec["evidence"] and rec["trace"]
    assert rec["review"] is None

    # A review, then the queue.
    queue_url = f"/api/workspaces/{ws}/review-queue"
    assert api.json("GET", queue_url, 200)["pending"] >= 1
    before = api.json("GET", f"/api/invoices/{invoice}", 200)
    api.json(
        "POST",
        f"/api/recommendations/{rec['id']}/reviews",
        201,
        json={"decision": "accept", "reviewer_name": "Demo reviewer"},
    )
    assert api.json("GET", f"/api/invoices/{invoice}", 200) == before  # no side effects
    queue = api.json("GET", f"{queue_url}?state=reviewed", 200)
    assert [i["recommendation_id"] for i in queue["items"]] == [rec["id"]]

    # The duplicate supersedes the invoice's other exception: one recommendation, one hidden.
    duplicate = by_case["dev-investigation-v1/inv-011"]
    dup_run = api.json(
        "GET",
        f"/api/invoices/{duplicate.invoice_id}/investigations",
        200,
    )["runs"][0]
    recs = api.json("GET", f"/api/investigations/{dup_run['id']}", 200)["recommendations"]
    assert [r["superseded"] for r in recs] == [False, True]

    # Seeding again loads a fresh set and leaves the first one as it was.
    again = seed(_request(api), CASES[:1], poll=0, report=lines.append)
    assert again[0].workspace_id not in {s.workspace_id for s in seeded}
    assert api.json("GET", f"/api/invoices/{invoice}", 200) == before
    assert api.live.calls == []  # never a live extraction


def test_recorded_b_and_c_are_seeded_with_the_recordings_embedder(
    make_api: MakeApi,
    bge: Embedder,  # noqa: F811
) -> None:
    api = make_api(embedder=bge)
    seeded = seed(_request(api), poll=0)
    assert len(seeded) == len(DEFAULT_CASES) == 8
    assert CASES[0] in DEFAULT_CASES
    for case in seeded:
        if case.case.startswith("dev-investigation-v1/"):
            assert case.runs == {
                "A": "rules succeeded",
                "B": "recorded succeeded",
                "C": "recorded succeeded",
            }, case.case
        elif case.case == "dev-matching-v2/doc-0007":
            assert case.route == "clear" and not case.runs
        else:
            assert case.runs["A"] == "rules succeeded"
    assert api.live.calls == []


@pytest.mark.parametrize("status", ["failed", "interrupted"])
def test_seed_cli_fails_for_unsuccessful_investigations(
    api: Api, status: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    request = _request(api)

    def broken(method: str, path: str, body: Any = None) -> tuple[int, Any]:
        code, data = request(method, path, body)
        if method == "GET" and path.startswith("/api/investigations/"):
            data.update(status=status, error=None, recommendations=[])
        return code, data

    monkeypatch.setattr(cli, "http", lambda _: broken)
    assert cli.main(["--case", CASES[0]]) == 1
    captured = capsys.readouterr()
    assert CASES[0] in captured.err and status in captured.err
    assert "Done." not in captured.out
    assert not api.live.calls
