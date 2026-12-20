"""The M7.1 review corrections beyond GPT's regression cases (`pnpm run check:db`). Live requests
use the mocked provider only: no test ever calls a paid API."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerlens.api.limits import MAX_REQUEST_BYTES
from ledgerlens.db import models
from ledgerlens.demo.jobs import start_extraction
from ledgerlens.evaluation.providers import ProviderResponse, Usage
from ledgerlens.main import create_app
from tests.api.conftest import Api, MakeApi

pytestmark = pytest.mark.postgres


def test_a_restart_settles_open_reservations_and_deleting_keeps_them(
    make_api: MakeApi,
) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.003")
    workspace = api.workspace()
    document = api.sample(workspace)["id"]
    with api.services.session_factory() as session, session.begin():
        job, _ = start_extraction(session, api.services, document, "live", confirm_live=True)
        job_id = job.id  # queued, never run: the server "stops" here
    with TestClient(create_app(api.services.settings, api.services)):
        pass  # the startup step of the next server
    job_out = api.json("GET", f"/api/jobs/{job_id}", 200)
    assert (job_out["status"], job_out["reserved_usd"], job_out["cost_usd"]) == (
        "interrupted",
        "0.003",
        "0.003",
    )
    with Session(api.engine) as session:
        charge = session.scalars(select(models.LiveCharge)).one()
        assert (charge.job_id, charge.basis, str(charge.amount_usd.normalize())) == (
            job_id,
            "unknown",
            "0.003",
        )
    assert api.client.delete(f"/api/workspaces/{workspace}").status_code == 204
    live = api.json("GET", "/api/meta", 200)["live_ai"]
    assert (live["spent_usd"], live["remaining_usd"], live["exhausted"]) == ("0.003", "0", True)
    assert not api.live.calls


@pytest.mark.parametrize("budget", ["0.0035", "0.25"])
def test_an_overrun_is_charged_in_full_and_blocks_further_requests(
    make_api: MakeApi, monkeypatch: pytest.MonkeyPatch, budget: str
) -> None:
    api = make_api(live_ai="armed", live_budget_usd=budget)
    original = api.live.extract

    def above_reservation(pdf: bytes) -> ProviderResponse:
        r = original(pdf)
        return ProviderResponse(r.raw, Usage(20_000, 4000), r.request_sha256, r.served_model)

    monkeypatch.setattr(api.live, "extract", above_reservation)
    workspace = api.workspace()
    document = api.sample(workspace)["id"]
    job = api.extract(document, "live", confirm_live=True)
    assert (job["status"], job["reserved_usd"], job["cost_usd"]) == ("succeeded", "0.003", "0.004")
    live = api.json("GET", "/api/meta", 200)["live_ai"]
    assert (live["spent_usd"], live["remaining_usd"], live["exhausted"]) == ("0.004", "0", True)
    assert api.client.delete(f"/api/workspaces/{workspace}").status_code == 204
    with TestClient(create_app(api.services.settings, api.services)):
        pass
    other = api.sample(api.workspace("dev-matching-v2/doc-0002"))["id"]
    estimate = api.json("GET", f"/api/documents/{other}/live-estimate", 200)
    assert estimate["remaining_usd"] == "0" and estimate["fits_budget"] is False
    refused = api.json(
        "POST",
        f"/api/documents/{other}/extractions",
        409,
        json={"mode": "live", "confirm_live": True},
    )
    assert refused["code"] == "budget_exhausted" and len(api.live.calls) == 1


def test_the_live_estimate_is_local_and_needs_an_armed_server(make_api: MakeApi) -> None:
    off = make_api()
    document = off.sample(off.workspace())["id"]
    refused = off.json("GET", f"/api/documents/{document}/live-estimate", 403)
    assert refused["code"] == "live_disabled"

    api = make_api(live_ai="armed", live_budget_usd="0.0025")
    document = api.sample(api.workspace())["id"]
    estimate = api.json("GET", f"/api/documents/{document}/live-estimate", 200)
    assert estimate == {
        "document_id": document,
        "model": "gpt-6-luna",
        "estimate_usd": "0.003",
        "remaining_usd": "0.0025",
        "fits_budget": False,
    }
    assert api.json("GET", "/api/documents/999999/live-estimate", 404)["code"] == "not_found"
    assert not api.live.calls


def _problem_of(response: Response, status: int, code: str) -> None:
    assert response.status_code == status, response.text
    assert response.headers["content-type"].startswith("application/problem+json")
    body = response.json()
    assert (body["status"], body["code"]) == (status, code)


def test_an_oversized_request_is_refused_before_it_is_parsed(api: Api) -> None:
    url = f"/api/workspaces/{api.workspace()}/documents"
    declared = api.client.post(
        url,
        headers={
            "Content-Type": "multipart/form-data; boundary=x",
            "Content-Length": str(MAX_REQUEST_BYTES + 1),
        },
        content=b"--x--\r\n",
    )
    _problem_of(declared, 413, "file_too_large")

    def stream() -> Iterator[bytes]:  # no Content-Length: the bound applies while streaming
        yield b"--x\r\nContent-Disposition: form-data; name=file; filename=a.pdf\r\n\r\n%PDF-"
        chunk = b"0" * (1024 * 1024)
        for _ in range(MAX_REQUEST_BYTES // len(chunk) + 2):
            yield chunk

    streamed = api.client.post(
        url, headers={"Content-Type": "multipart/form-data; boundary=x"}, content=stream()
    )
    _problem_of(streamed, 413, "file_too_large")
    assert api.json("GET", url.removesuffix("/documents"), 200)["counts"]["documents"] == 0


def test_a_framework_error_keeps_its_status_and_headers(api: Api) -> None:
    response = api.client.put("/api/meta")
    _problem_of(response, 405, "method_not_allowed")
    assert response.headers["allow"] == "GET"


def test_start_blocks_workspace_deletion_before_job_insert(
    make_api: MakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    """During estimation the document is locked but the job FK has not been checked yet."""
    api = make_api(live_ai="armed")
    workspace = api.workspace()
    document = api.sample(workspace)["id"]
    original = api.live.estimate

    def estimate(pdf: bytes) -> Usage:
        # Simulate the first step of DELETE in another transaction without hanging the test.
        with Session(api.engine) as other:
            row = other.scalar(
                select(models.Workspace.id)
                .where(models.Workspace.id == workspace)
                .with_for_update(skip_locked=True)
            )
            assert row is None, "DELETE could lock the workspace while start held the document"
        return original(pdf)

    monkeypatch.setattr(api.live, "estimate", estimate)
    with api.services.session_factory() as session, session.begin():
        _, created = start_extraction(session, api.services, document, "live", confirm_live=True)
        assert created
    assert api.client.delete(f"/api/workspaces/{workspace}").status_code == 409
    assert not api.live.calls
