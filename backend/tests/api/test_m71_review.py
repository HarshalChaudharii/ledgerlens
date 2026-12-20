"""Regression cases for the M7.1 Linux review. Live requests use FakeLiveProvider only."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from decimal import Decimal
from threading import Barrier, Event
from typing import Any

import pypdfium2 as pdfium
import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from ledgerlens.api.documents import add_document
from ledgerlens.demo import jobs
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.extraction import run_rules
from ledgerlens.demo.storage import InvalidPdf, inspect_pdf
from ledgerlens.evaluation.providers import ProviderError, ProviderResponse, Usage
from tests.api.conftest import Api, MakeApi

pytestmark = pytest.mark.postgres


@pytest.mark.parametrize("uncertain", [False, True])
def test_live_spend_survives_workspace_deletion(make_api: MakeApi, uncertain: bool) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.003")
    workspace = api.workspace()
    if uncertain:
        api.live.error = ProviderError("timeout", billing="unknown")
    job = api.extract(api.sample(workspace)["id"], "live", confirm_live=True)
    charged = "0.003" if uncertain else "0.0002"
    assert job["cost_usd"] == charged
    assert api.client.delete(f"/api/workspaces/{workspace}").status_code == 204
    assert api.json("GET", "/api/meta", 200)["live_ai"]["spent_usd"] == charged
    other = api.sample(api.workspace("dev-matching-v2/doc-0002"))["id"]
    result = api.json(
        "POST",
        f"/api/documents/{other}/extractions",
        409,
        json={"mode": "live", "confirm_live": True},
    )
    assert result["code"] == "budget_exhausted" and len(api.live.calls) == 1


@pytest.mark.parametrize("bad", [1, "yes"])
def test_live_confirmations_require_booleans(make_api: MakeApi, bad: Any) -> None:
    api = make_api(live_ai="armed")
    doc = api.sample(api.workspace())["id"]
    url = f"/api/documents/{doc}/extractions"
    assert api.client.post(url, json={"mode": "live", "confirm_live": bad}).status_code == 422
    assert not api.live.calls
    api.extract(doc, "live", confirm_live=True)
    body = {"mode": "live", "confirm_live": True, "repeat_live": bad}
    assert api.client.post(url, json=body).status_code == 422
    assert len(api.live.calls) == 1


def test_known_usage_survives_postprocessing_failure(
    make_api: MakeApi, monkeypatch: pytest.MonkeyPatch
) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.003")
    doc = api.sample(api.workspace())["id"]
    original = api.live.extract

    def above_reservation(pdf: bytes) -> ProviderResponse:
        r = original(pdf)
        return ProviderResponse(r.raw, Usage(20_000, 4000), r.request_sha256, r.served_model)

    def fail(*args: Any, **kwargs: Any) -> None:
        raise RuntimeError("postprocessing failed")

    monkeypatch.setattr(api.live, "extract", above_reservation)
    monkeypatch.setattr(jobs, "locate_fields", fail)
    job = api.extract(doc, "live", confirm_live=True)
    assert job["status"] == "failed" and len(api.live.calls) == 1
    assert Decimal(job["cost_usd"]) == Decimal("0.004")
    assert api.json("GET", "/api/meta", 200)["live_ai"]["spent_usd"] == "0.004"


def test_backfilled_workspace_is_read_only(api: Api) -> None:
    with api.engine.begin() as connection:
        ws = connection.scalar(
            text(
                "INSERT INTO workspace (title) VALUES ('Data from before workspaces') RETURNING id"
            )
        )
        connection.execute(
            text("INSERT INTO supplier (name,workspace_id) VALUES ('Legacy',:ws)"), {"ws": ws}
        )
    result = api.json("DELETE", f"/api/workspaces/{ws}", 409)
    assert result["code"] == "workspace_read_only"
    assert api.json("GET", f"/api/workspaces/{ws}", 200)["counts"]["suppliers"] == 1


@pytest.mark.parametrize("direction", ["extraction", "job"])
def test_job_and_result_belong_together(api: Api, direction: str) -> None:
    # Direct DB writes test the database guarantee. The public API supplies consistent ids.
    w1, w2 = api.workspace(), api.workspace()
    d1, d2 = api.sample(w1)["id"], api.sample(w2)["id"]
    a, b = api.extract(d1, "recorded"), api.extract(d2, "recorded")
    if direction == "extraction":
        # Keep a valid (document_id, workspace_id) pair, but the job belongs to w1.
        query = "UPDATE extraction SET document_id=:d, workspace_id=:ws WHERE id=:eid"
        values = {"d": d2, "ws": w2, "eid": a["result_id"]}
    else:
        query = "UPDATE job SET result_id=:eid WHERE id=:jid"
        values = {"eid": b["result_id"], "jid": a["id"]}
    with pytest.raises(IntegrityError), api.engine.begin() as connection:
        connection.execute(text(query), values)


def test_delete_during_shared_pdf_add_retains_bytes(api: Api) -> None:
    old, new = api.workspace(), api.workspace()
    doc = api.sample(old)
    pdf = api.client.get(doc["file_url"]).content
    started = Event()

    def remove() -> int:
        started.set()
        return api.client.delete(f"/api/workspaces/{old}").status_code

    with ThreadPoolExecutor(max_workers=1) as executor:
        with api.services.session_factory() as session, session.begin():
            row, _ = add_document(
                session, api.services, new, pdf, filename="shared.pdf", origin="upload"
            )
            document_id = row.id
            pending = executor.submit(remove)
            assert started.wait(5)
            # A fix can block deletion until commit. Never wait indefinitely before committing.
            with suppress(TimeoutError):
                pending.result(timeout=1)
        assert pending.result(timeout=10) == 204
    response = api.client.get(f"/api/documents/{document_id}/file")
    assert response.status_code == 200 and response.content == pdf


def test_recomputed_amount_can_be_larger_than_a_printed_field(api: Api) -> None:
    job = api.extract(api.sample(api.workspace())["id"], "recorded")
    inv = api.json("GET", f"/api/extractions/{job['result_id']}", 200)["invoice"]
    inv["lines"][0].update(qty=2, unit_price="9999999999999.99")
    response = api.json("POST", "/api/validate", 200, json={"invoice": inv})
    assert response["status"] == "invalid"
    assert response["recomputed"]["lines"][0]["line_net"] == "19999999999999.98"


def test_missing_multipart_boundary_is_a_client_error(api: Api) -> None:
    response = api.client.post(
        f"/api/workspaces/{api.workspace()}/documents",
        headers={"Content-Type": "multipart/form-data"},
        content=b"",
    )
    assert response.headers["content-type"].startswith("application/problem+json")
    assert 400 <= response.status_code < 500
    assert response.json()["status"] == response.status_code
    assert response.json()["code"] != "internal_error"


@pytest.mark.parametrize("same", [False, True])
def test_simultaneous_start_only_reserves_once(make_api: MakeApi, same: bool) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.005")
    first = api.sample(api.workspace())["id"]
    second = first if same else api.sample(api.workspace())["id"]
    gate = Barrier(2, timeout=10)

    def reserve(doc: int) -> str:
        with api.services.session_factory() as session:
            gate.wait()
            try:
                with session.begin():
                    job, _ = jobs.start_extraction(
                        session, api.services, doc, "live", confirm_live=True
                    )
                    return job.status
            except DemoError as error:
                return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        observed = sorted(executor.map(reserve, (first, second)))
    assert observed == ["job_in_progress" if same else "budget_exhausted", "queued"]
    assert api.json("GET", "/api/meta", 200)["live_ai"]["spent_usd"] == "0.003"
    assert not api.live.calls


def test_upload_and_rules_do_not_enter_pdfium_together(
    api: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Each thread reaches only an instrumented stub. No concurrent native work is attempted.
    inspecting, ready, release, overlap = Event(), Event(), Event(), Event()

    def fake_pdf(data: bytes) -> None:
        if data == b"%PDF-first":
            inspecting.set()
            assert release.wait(10)
        elif not release.is_set():
            overlap.set()
        raise pdfium.PdfiumError("stop at the wrapper")

    def rules() -> None:
        ready.set()
        with pytest.raises((pdfium.PdfiumError, DemoError)):
            run_rules(b"%PDF-second", api.services.tesseract)

    def inspect() -> None:
        with pytest.raises(InvalidPdf):
            inspect_pdf(b"%PDF-first")

    monkeypatch.setattr(pdfium, "PdfDocument", fake_pdf)
    with ThreadPoolExecutor(max_workers=2) as executor:
        upload = executor.submit(inspect)
        try:
            assert inspecting.wait(5)
            extraction = executor.submit(rules)
            assert ready.wait(5)
            overlap.wait(0.5)
        finally:
            release.set()
        upload.result(timeout=5)
        extraction.result(timeout=5)
    assert not overlap.is_set()
