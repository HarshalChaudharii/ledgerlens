"""The M7.1 demo API end to end on throwaway databases (`pnpm run check:db`).

Offline modes run for real (rules-v2, the verified M2 recording). The live mode is exercised
with ``FakeLiveProvider`` only: the tests prove when it is, and is not, called."""

import io
import json
from decimal import Decimal
from pathlib import Path
from typing import Any

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from ledgerlens.db import models
from ledgerlens.demo.jobs import start_extraction
from ledgerlens.demo.storage import MAX_BYTES
from ledgerlens.evaluation.harness import load_dataset as load_extraction_dataset
from ledgerlens.evaluation.harness import load_verified_gold
from ledgerlens.evaluation.providers import ProviderError, Usage
from ledgerlens.main import create_app
from ledgerlens.matching.repository import load_world
from ledgerlens.synthetic.render import render_pdf
from tests.api.conftest import Api, MakeApi

pytestmark = pytest.mark.postgres

EVALUATIONS = Path(__file__).resolve().parents[3] / "evaluations"
EXTRACTION = EVALUATIONS / "datasets/synthetic-invoices/dev-extraction-v1"
MATCHING_EXPECTED = EVALUATIONS / "datasets/scenarios/dev-matching-v2/expected"


def _floats(value: Any) -> list[Any]:
    """Every float in a JSON value, outside PDF geometry."""
    if isinstance(value, float):
        return [value]
    if isinstance(value, dict):
        return [f for k, v in value.items() if k not in ("bbox", "page_sizes") for f in _floats(v)]
    if isinstance(value, list):
        return [f for v in value for f in _floats(v)]
    return []


def _problem(response: Any, status: int, code: str) -> dict[str, Any]:
    assert response.status_code == status, response.text
    assert response.headers["content-type"] == "application/problem+json"
    body: dict[str, Any] = response.json()
    assert (body["status"], body["code"]) == (status, code)
    assert body["type"].endswith(code.replace("_", "-"))
    return body


# --- catalogue and workspaces ----------------------------------------------------------------


def test_the_case_library_lists_development_cases_only(api: Api) -> None:
    cases = api.json("GET", "/api/demo-cases", 200)
    assert len(cases) == 65
    assert {c["dataset"] for c in cases} == {"dev-matching-v2", "dev-investigation-v1"}
    matching = [c for c in cases if c["source"] == "matching"]
    investigation = [c for c in cases if c["source"] == "investigation"]
    assert len(matching) == 50 and len(investigation) == 15
    assert all(c["extraction_modes"] == ["rules", "recorded", "live"] for c in matching)
    assert all(c["extraction_modes"] == ["rules", "live"] for c in investigation)
    assert {c["case"] for c in investigation if c["sample_document"] == "none"} == {"inv-015"}
    assert not any("expected" in json.dumps(c) for c in cases)


def test_a_workspace_holds_the_case_world(api: Api) -> None:
    ws = api.json(
        "POST", "/api/workspaces", 201, json={"demo_case_id": "dev-investigation-v1/inv-001"}
    )
    assert ws["as_of"] == "2026-04-15"
    assert ws["counts"]["invoices"] >= 1  # the case's prior invoices
    assert api.json("GET", f"/api/workspaces/{ws['id']}", 200) == ws
    assert [w["id"] for w in api.json("GET", "/api/workspaces", 200)] == [ws["id"]]
    _problem(
        api.client.post(
            "/api/workspaces", json={"demo_case_id": "heldout-investigation-v1/ho-001"}
        ),
        404,
        "not_found",
    )


# --- the offline journey -----------------------------------------------------------------------


def test_load_extract_validate_and_accept_offline(api: Api) -> None:
    ws = api.workspace("dev-matching-v2/doc-0001")
    first = api.client.post(f"/api/workspaces/{ws}/documents/sample")
    assert first.status_code == 201
    again = api.client.post(f"/api/workspaces/{ws}/documents/sample")
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]  # one document
    document = first.json()
    assert (document["origin"], document["pages"], document["media_type"]) == (
        "sample",
        1,
        "application/pdf",
    )

    job = api.extract(document["id"], "rules")
    assert (job["status"], job["mode"], job["cost_usd"], job["error"]) == (
        "succeeded",
        "rules",
        "0",
        None,
    )
    extraction = api.json("GET", f"/api/extractions/{job['result_id']}", 200)
    assert extraction["validation"]["status"] == "valid"
    assert extraction["usage"]["cost_basis"] == "none" and extraction["text_source"] == "text_layer"
    assert isinstance(extraction["invoice"]["total"], str) and not _floats(extraction)
    assert {"invoice_number", "total", "lines[0].unit_price"} <= set(extraction["locations"])

    # rules-v2 reads every matched field of this digital PDF exactly as printed (it does not
    # read the free-text notes), so matching must reproduce the frozen expectation
    gold = load_verified_gold(load_extraction_dataset(EXTRACTION))["doc-0001"]
    assert extraction["invoice"] == {**gold.model_dump(mode="json"), "notes": None}
    expected = json.loads((MATCHING_EXPECTED / "doc-0001.json").read_text(encoding="utf-8"))

    rerun = api.client.post(f"/api/documents/{document['id']}/extractions", json={"mode": "rules"})
    assert rerun.status_code == 200 and rerun.json()["id"] == job["id"]  # not processed twice

    accepted = api.json("POST", f"/api/extractions/{extraction['id']}/accept", 201, json={})
    assert (accepted["status"], accepted["route"]) == (expected["status"], expected["route"])
    flagged = {e["scenario"] for e in accepted["exceptions"]}
    assert flagged == {r for r, v in expected["rules"].items() if v["flag"]}
    assert accepted["edited_fields"] == []
    _problem(
        api.client.post(f"/api/extractions/{extraction['id']}/accept", json={}),
        409,
        "already_accepted",
    )
    stored = api.json("GET", f"/api/documents/{document['id']}", 200)
    assert stored["extractions"][0]["accepted_invoice_id"] == accepted["invoice_id"]


def test_recorded_mode_replays_the_verified_m2_run_for_free(api: Api) -> None:
    ws = api.workspace("dev-matching-v2/doc-0007")
    document = api.sample(ws)
    assert document["extraction_modes"] == ["rules", "recorded", "live"]
    job = api.extract(document["id"], "recorded")
    assert (job["status"], job["cost_usd"]) == ("succeeded", "0")
    extraction = api.json("GET", f"/api/extractions/{job['result_id']}", 200)
    assert extraction["extractor"] == "gpt-6-luna"
    assert extraction["recorded_from"] == (
        "evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/luna-run"
    )
    assert extraction["usage"]["cost_basis"] == "recorded"
    assert Decimal(extraction["usage"]["cost_usd"]) > 0  # the historical cost, shown, not charged
    assert api.json("GET", "/api/meta", 200)["live_ai"]["spent_usd"] == "0"
    assert api.live.calls == []


def test_recorded_mode_is_refused_for_a_document_outside_the_recording(api: Api) -> None:
    ws = api.workspace("dev-investigation-v1/inv-001")
    document = api.sample(ws)
    assert (document["origin"], document["extraction_modes"]) == ("rendered", ["rules", "live"])
    _problem(
        api.client.post(f"/api/documents/{document['id']}/extractions", json={"mode": "recorded"}),
        409,
        "recording_unavailable",
    )
    assert api.json("GET", f"/api/documents/{document['id']}", 200)["jobs"] == []


def test_a_case_without_a_sample_still_loads_and_says_so(api: Api) -> None:
    ws = api.workspace("dev-investigation-v1/inv-015")
    _problem(api.client.post(f"/api/workspaces/{ws}/documents/sample"), 409, "sample_unavailable")


def test_accepting_an_edit_records_the_edited_fields(api: Api) -> None:
    ws = api.workspace("dev-matching-v2/doc-0001")
    document = api.sample(ws)
    extraction = api.json(
        "GET", f"/api/extractions/{api.extract(document['id'])['result_id']}", 200
    )
    edited = json.loads(json.dumps(extraction["invoice"]))
    edited["lines"][0]["unit_price"] = "1.00"  # now line_net disagrees with qty x price
    _problem(
        api.client.post(
            f"/api/extractions/{extraction['id']}/accept",
            json={"invoice": {**edited, "total": 10.5}},  # a float amount
        ),
        422,
        "validation_failed",
    )
    _problem(
        api.client.post(
            f"/api/extractions/{extraction['id']}/accept",
            json={"invoice": {**edited, "invoice_date": "2026-02-30"}},
        ),
        422,
        "validation_failed",
    )
    accepted = api.json(
        "POST", f"/api/extractions/{extraction['id']}/accept", 201, json={"invoice": edited}
    )
    assert accepted["edited_fields"] == ["lines[0].unit_price"]
    assert (accepted["status"], accepted["route"]) == ("invalid_arithmetic", "manual_review")
    stored = api.json("GET", f"/api/extractions/{extraction['id']}", 200)
    assert stored["invoice"] == extraction["invoice"]  # the extraction itself is unchanged


# --- workspace isolation -----------------------------------------------------------------------


def test_workspaces_of_the_same_case_never_see_each_other(api: Api) -> None:
    """The same case twice: identical PO numbers, GRNs and tax ids. An approved invoice in A
    makes a re-sent copy a duplicate in A only."""
    a, b = api.workspace(), api.workspace()
    extraction = api.extract(api.sample(a)["id"])
    api.json("POST", f"/api/extractions/{extraction['result_id']}/accept", 201, json={})
    with Session(api.engine) as session, session.begin():
        (invoice_a,) = session.scalars(
            select(models.Invoice).where(
                models.Invoice.workspace_id == a,
                models.Invoice.source_document_id.like("document-%"),
            )
        )
        invoice_a.disposition = "approved"  # as a reviewer would

    gold = load_verified_gold(load_extraction_dataset(EXTRACTION))["doc-0001"]
    copy = render_pdf(gold, "T1")  # the same invoice, a different file
    flags = {}
    for ws in (a, b):
        uploaded = api.json(
            "POST",
            f"/api/workspaces/{ws}/documents",
            201,
            files={"file": ("copy.pdf", copy, "application/pdf")},
        )
        job = api.extract(uploaded["id"])
        accepted = api.json("POST", f"/api/extractions/{job['result_id']}/accept", 201, json={})
        flags[ws] = {e["scenario"] for e in accepted["exceptions"]}
    assert "potential_duplicate" in flags[a]
    assert "potential_duplicate" not in flags[b]

    with Session(api.engine) as session:
        world_b = load_world(session, workspace_id=b, as_of=gold.invoice_date)
        ids_a = set(
            map(
                str,
                session.scalars(select(models.Invoice.id).where(models.Invoice.workspace_id == a)),
            )
        )
        assert ids_a.isdisjoint(p.id for p in world_b.invoices)
        outcomes = session.scalars(select(models.MatchOutcome)).all()
        for outcome in outcomes:
            po = session.get_one(models.PurchaseOrder, outcome.purchase_order_id)
            assert po.workspace_id == outcome.workspace_id


# --- live mode (mocked provider only) ----------------------------------------------------------


def test_live_mode_is_refused_unless_armed(api: Api) -> None:
    document = api.sample(api.workspace())
    url = f"/api/documents/{document['id']}/extractions"
    _problem(
        api.client.post(url, json={"mode": "live", "confirm_live": True}), 403, "live_disabled"
    )
    assert api.live.calls == []
    assert api.json("GET", "/api/meta", 200)["live_ai"]["armed"] is False


def test_live_mode_needs_confirmation_and_never_repeats_silently(make_api: MakeApi) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.25")
    document = api.sample(api.workspace())
    url = f"/api/documents/{document['id']}/extractions"
    _problem(api.client.post(url, json={"mode": "live"}), 400, "live_confirmation_required")
    assert api.live.calls == []

    job = api.extract(document["id"], "live", confirm_live=True)
    assert (job["status"], job["cost_usd"]) == ("succeeded", "0.0002")  # actual, not reserved
    assert len(api.live.calls) == 1
    extraction = api.json("GET", f"/api/extractions/{job['result_id']}", 200)
    assert (extraction["mode"], extraction["usage"]["cost_basis"]) == ("live", "live")

    again = _problem(
        api.client.post(url, json={"mode": "live", "confirm_live": True}),
        409,
        "live_result_exists",
    )
    assert again["job_id"] == job["id"] and len(api.live.calls) == 1
    repeat = api.extract(document["id"], "live", confirm_live=True, repeat_live=True)
    assert (repeat["attempt"], len(api.live.calls)) == (2, 2)
    live = api.json("GET", "/api/meta", 200)["live_ai"]
    assert (live["spent_usd"], live["remaining_usd"]) == ("0.0004", "0.2496")


def test_live_mode_refuses_a_request_the_budget_cannot_cover(make_api: MakeApi) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.002")  # the reservation is 0.003
    document = api.sample(api.workspace())
    body = _problem(
        api.client.post(
            f"/api/documents/{document['id']}/extractions",
            json={"mode": "live", "confirm_live": True},
        ),
        409,
        "budget_exhausted",
    )
    assert "0.003" in body["detail"] and api.live.calls == []


def test_reservations_count_against_the_budget_before_any_call(make_api: MakeApi) -> None:
    api = make_api(live_ai="armed", live_budget_usd="0.005")
    first = api.sample(api.workspace())
    second = api.sample(api.workspace("dev-matching-v2/doc-0002"))
    with Session(api.engine) as session, session.begin():  # queued, not yet run
        job, created = start_extraction(
            session, api.services, first["id"], "live", confirm_live=True
        )
        assert created and job.cost_usd == Decimal("0.003")
    _problem(
        api.client.post(
            f"/api/documents/{second['id']}/extractions",
            json={"mode": "live", "confirm_live": True},
        ),
        409,
        "budget_exhausted",
    )
    assert api.live.calls == []


@pytest.mark.parametrize(
    ("billing", "usage", "charged"),
    [("not_billed", None, "0"), ("billed", Usage(500, 100), "0.0001"), ("unknown", None, "0.003")],
)
def test_a_failed_live_call_is_charged_by_what_is_known(
    make_api: MakeApi, billing: Any, usage: Usage | None, charged: str
) -> None:
    api = make_api(live_ai="armed")
    api.live.error = ProviderError("APIStatusError: HTTP 500", billing=billing, usage=usage)
    document = api.sample(api.workspace())
    job = api.extract(document["id"], "live", confirm_live=True)
    assert (job["status"], job["error"]["code"], job["cost_usd"]) == (
        "failed",
        "provider_error",
        charged,
    )
    assert job["result_id"] is None and len(api.live.calls) == 1


# --- jobs ---------------------------------------------------------------------------------------


def _queued_job(api: Api, document_id: int, status: str = "queued") -> int:
    with Session(api.engine) as session, session.begin():
        document = session.get_one(models.Document, document_id)
        job = models.Job(
            workspace_id=document.workspace_id,
            kind="extraction",
            target_id=document.id,
            mode="rules",
            status=status,
            attempt=1,
            cost_usd=Decimal("0"),
        )
        session.add(job)
        session.flush()
        return job.id


def test_a_second_submission_while_a_job_is_active_is_refused(api: Api) -> None:
    ws = api.workspace()
    document = api.sample(ws)
    active = _queued_job(api, document["id"])
    body = _problem(
        api.client.post(f"/api/documents/{document['id']}/extractions", json={"mode": "recorded"}),
        409,
        "job_in_progress",
    )
    assert body["job_id"] == active
    _problem(api.client.delete(f"/api/workspaces/{ws}"), 409, "job_in_progress")


def test_jobs_left_running_are_interrupted_at_startup_never_resumed(api: Api) -> None:
    document = api.sample(api.workspace())
    job_id = _queued_job(api, document["id"], status="running")
    with TestClient(create_app(api.services.settings, api.services)):
        pass  # the startup step
    job = api.json("GET", f"/api/jobs/{job_id}", 200)
    assert (job["status"], job["error"]["code"], job["result_id"]) == (
        "interrupted",
        "interrupted",
        None,
    )
    retry = api.extract(document["id"])  # a retry is a new, explicit request
    assert (retry["status"], retry["attempt"]) == ("succeeded", 2)


def test_ocr_unavailable_fails_the_job_with_a_clear_error(api: Api) -> None:
    manifest = json.loads((EXTRACTION / "manifest.json").read_text(encoding="utf-8"))
    scanned = next(d for d in manifest["documents"] if d["quality"] == "degraded_scan")

    def no_tesseract() -> Any:
        raise RuntimeError("not installed")

    api.services.tesseract = no_tesseract
    ws = api.workspace(f"dev-matching-v2/{scanned['id']}")
    job = api.extract(api.sample(ws)["id"])
    assert (job["status"], job["error"]["code"]) == ("failed", "ocr_unavailable")


# --- uploads and files ------------------------------------------------------------------------


def _pdf(pages: int) -> bytes:
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(595, 842)
    buffer = io.BytesIO()
    pdf.save(buffer)
    pdf.close()
    return buffer.getvalue()


def test_uploads_are_checked_before_anything_is_stored(api: Api) -> None:
    ws = api.workspace()
    url = f"/api/workspaces/{ws}/documents"

    def upload(data: bytes, name: str = "x.pdf", kind: str = "application/pdf") -> Any:
        return api.client.post(url, files={"file": (name, data, kind)})

    _problem(upload(b"hello", kind="text/plain"), 415, "unsupported_media")
    _problem(upload(b"PK\x03\x04 not a pdf"), 415, "unsupported_media")
    _problem(upload(b"%PDF-1.7 damaged"), 415, "unsupported_media")
    _problem(upload(b"%PDF-" + b"0" * MAX_BYTES), 413, "file_too_large")
    _problem(upload(_pdf(11)), 422, "too_many_pages")
    assert api.json("GET", f"/api/workspaces/{ws}", 200)["counts"]["documents"] == 0

    data = _pdf(2)
    document = upload(data, name="..\\..\\outside\\evil name.pdf").json()
    assert (document["filename"], document["pages"], document["origin"]) == (
        "evil name.pdf",
        2,
        "upload",
    )
    file = api.client.get(document["file_url"])
    assert file.status_code == 200 and file.content == data
    assert file.headers["content-type"] == "application/pdf"
    assert file.headers["x-content-type-options"] == "nosniff"
    assert (
        file.headers["content-disposition"] == f'inline; filename="document-{document["id"]}.pdf"'
    )


def test_a_stored_file_changed_on_disk_is_never_served_or_extracted(api: Api) -> None:
    document = api.sample(api.workspace())
    path = api.services.settings.storage_dir / f"{document['sha256']}.pdf"
    path.write_bytes(path.read_bytes() + b"%tampered")
    _problem(api.client.get(document["file_url"]), 500, "stored_file_damaged")
    job = api.extract(document["id"])
    assert (job["status"], job["error"]["code"]) == ("failed", "internal_error")


def test_deleting_a_workspace_removes_its_rows_and_unshared_files(api: Api) -> None:
    keep, remove = (
        api.workspace("dev-matching-v2/doc-0001"),
        api.workspace("dev-matching-v2/doc-0001"),
    )
    shared = api.sample(keep)
    api.sample(remove)  # the same file, in both
    only = api.json(
        "POST",
        f"/api/workspaces/{remove}/documents",
        201,
        files={"file": ("one.pdf", _pdf(1), "application/pdf")},
    )
    assert api.client.delete(f"/api/workspaces/{remove}").status_code == 204
    _problem(api.client.get(f"/api/workspaces/{remove}"), 404, "not_found")
    storage = api.services.settings.storage_dir
    assert (storage / f"{shared['sha256']}.pdf").exists()  # still used by `keep`
    assert not (storage / f"{only['sha256']}.pdf").exists()
    assert api.client.get(shared["file_url"]).status_code == 200


# --- errors -------------------------------------------------------------------------------------


def test_every_error_is_a_problem_document(api: Api) -> None:
    _problem(api.client.get("/api/jobs/999"), 404, "not_found")
    _problem(api.client.get("/api/documents/999"), 404, "not_found")
    _problem(api.client.get("/api/extractions/999"), 404, "not_found")
    _problem(api.client.get("/api/no-such-route"), 404, "not_found")
    _problem(api.client.put("/api/meta"), 405, "method_not_allowed")
    body = _problem(
        api.client.post("/api/workspaces", json={"demo_case_id": 7, "extra": 1}),
        422,
        "validation_failed",
    )
    assert {tuple(e["loc"]) for e in body["errors"]} == {
        ("body", "demo_case_id"),
        ("body", "extra"),
    }
    _problem(
        api.client.post("/api/documents/1/extractions", json={"mode": "auto"}),
        422,
        "validation_failed",
    )
