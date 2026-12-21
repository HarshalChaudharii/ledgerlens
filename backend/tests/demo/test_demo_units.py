"""Offline unit tests of the M7.1 demo services and API contract (no database, no network)."""

import ast
import io
import json
import shutil
from decimal import Decimal
from pathlib import Path
from typing import Any, cast, get_args

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from ledgerlens.api import problems, schemas
from ledgerlens.api.documents import display_name
from ledgerlens.api.export_openapi import render
from ledgerlens.core.config import Settings
from ledgerlens.db.models import LABELS
from ledgerlens.demo.catalogue import MATCHING, Catalogue, DemoCase
from ledgerlens.demo.errors import DemoError
from ledgerlens.demo.extraction import (
    RECORDED_RUN,
    ExtractionUnavailable,
    Outcome,
    Recordings,
    locate_fields,
)
from ledgerlens.demo.services import exact_cost
from ledgerlens.demo.storage import (
    MAX_PAGES,
    DocumentStore,
    InvalidPdf,
    StoredFileMismatch,
    inspect_pdf,
    sha256_hex,
)
from ledgerlens.demo.workspaces import edited_fields
from ledgerlens.evaluation.budget import Price
from ledgerlens.evaluation.harness import IntegrityError
from ledgerlens.evaluation.providers import Usage
from ledgerlens.extraction.schema import Invoice
from ledgerlens.main import create_app
from ledgerlens.synthetic import scenarios

BACKEND = Path(__file__).resolve().parents[2]
EVALUATIONS = BACKEND.parent / "evaluations"
OPENAPI = BACKEND.parent / "frontend" / "src" / "lib" / "api" / "openapi.json"
CATALOGUE = Catalogue()
RECORDINGS = Recordings(CATALOGUE)


def _pdf(pages: int) -> bytes:
    pdf = pdfium.PdfDocument.new()
    for _ in range(pages):
        pdf.new_page(595, 842)
    buffer = io.BytesIO()
    pdf.save(buffer)
    pdf.close()
    return buffer.getvalue()


def _sample(case: str = "doc-0001") -> bytes:
    found = CATALOGUE.get(f"{MATCHING.name}/{case}")
    assert found is not None
    data = CATALOGUE.sample_pdf(found)
    assert data is not None
    return data


# --- storage -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("data", "code"),
    [
        (b"", "unsupported_media"),
        (b"%PDF-1.7 not really", "unsupported_media"),
        (b"\x89PNG\r\n", "unsupported_media"),
        (_pdf(MAX_PAGES + 1), "too_many_pages"),
    ],
)
def test_only_acceptable_pdfs_pass_inspection(data: bytes, code: str) -> None:
    with pytest.raises(InvalidPdf) as raised:
        inspect_pdf(data)
    assert raised.value.code == code


def test_inspection_reports_pages_and_sizes() -> None:
    info = inspect_pdf(_pdf(3))
    assert (info.pages, info.page_sizes) == (3, ((595.0, 842.0),) * 3)


def test_the_store_is_content_addressed_and_checks_every_read(tmp_path: Path) -> None:
    store = DocumentStore(tmp_path)
    data = _pdf(1)
    digest = store.save(data)
    assert digest == sha256_hex(data) and store.save(data) == digest
    assert store.read(digest) == data
    assert sorted(p.name for p in tmp_path.iterdir()) == [f"{digest}.pdf"]  # no temporary left
    (tmp_path / f"{digest}.pdf").write_bytes(data + b"x")
    with pytest.raises(StoredFileMismatch):
        store.read(digest)
    with pytest.raises(StoredFileMismatch):
        store.save(data)  # an existing file must still match before it is reused
    with pytest.raises(ValueError, match="SHA-256"):
        store.read("../../etc/passwd")


@pytest.mark.parametrize(
    ("name", "shown"),
    [
        ("invoice.pdf", "invoice.pdf"),
        ("C:\\Users\\x\\invoice.pdf", "invoice.pdf"),
        ("../../etc/passwd", "passwd"),
        ("bad\x00\x07name\u202e.pdf", "badname.pdf"),
        ("", "document.pdf"),
        (None, "document.pdf"),
        ("a" * 300, "a" * 200),
    ],
)
def test_a_filename_is_display_text_only(name: str | None, shown: str) -> None:
    assert display_name(name, "document.pdf") == shown


# --- catalogue -----------------------------------------------------------------------------


def test_the_catalogue_holds_development_cases_only() -> None:
    cases = CATALOGUE.cases()
    assert len(cases) == 65
    assert {c.dataset for c in cases} == {"dev-matching-v2", "dev-investigation-v1"}
    assert CATALOGUE.get("heldout-investigation-v1/ho-001") is None
    assert CATALOGUE.get("prelim-investigation-v1/pr-001") is None


def test_a_world_file_that_does_not_match_its_manifest_is_refused(tmp_path: Path) -> None:
    for relative in (MATCHING / "manifest.json", MATCHING / "world" / "doc-0001.json"):
        (tmp_path / relative).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(EVALUATIONS / relative, tmp_path / relative)
    world = tmp_path / MATCHING / "world" / "doc-0001.json"
    world.write_bytes(world.read_bytes().replace(b'"as_of": "2026-', b'"as_of": "2027-'))
    case = DemoCase(
        f"{MATCHING.name}/doc-0001", "matching", MATCHING.name, "doc-0001", "x", "dataset"
    )
    with pytest.raises(IntegrityError, match="manifest hash"):
        Catalogue(tmp_path).load(case)


def test_a_case_loads_its_world_and_never_its_answer_key() -> None:
    case = CATALOGUE.get(f"{MATCHING.name}/doc-0001")
    assert case is not None
    loaded = CATALOGUE.load(case)
    assert (loaded.document, loaded.ingest_seq) == ("doc-0001", 100)
    assert loaded.world.purchase_orders


# --- recorded extraction -------------------------------------------------------------------


def test_every_development_pdf_has_a_verified_recording() -> None:
    documents = CATALOGUE.extraction_documents
    assert len(documents) == 50 and all(RECORDINGS.available(s) for s in documents.values())


def test_a_recording_replays_only_for_its_exact_document() -> None:
    pdf = _sample()
    outcome = RECORDINGS.replay(pdf, sha256_hex(pdf))
    invoice, result = outcome.parsed()
    assert invoice is not None and result.outcome == "valid"
    assert (outcome.extractor, outcome.amount_mode) == ("gpt-6-luna", "raw")
    with pytest.raises(ExtractionUnavailable) as mismatch:
        RECORDINGS.replay(_sample("doc-0002"), sha256_hex(pdf))  # bytes of another document
    assert mismatch.value.code == "recording_mismatch"
    with pytest.raises(ExtractionUnavailable) as missing:
        RECORDINGS.replay(_pdf(1), sha256_hex(_pdf(1)))
    assert missing.value.code == "recording_unavailable"


def test_a_recording_made_under_another_prompt_is_never_replayed(tmp_path: Path) -> None:
    run = tmp_path / RECORDED_RUN
    run.mkdir(parents=True)
    for name in ("manifest.json", "predictions.jsonl"):
        shutil.copyfile(EVALUATIONS / RECORDED_RUN / name, run / name)
    manifest = json.loads((run / "manifest.json").read_text(encoding="utf-8"))
    manifest["provider_settings"]["prompt_sha256"] = "0" * 64
    (run / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    recordings = Recordings(CATALOGUE, tmp_path)
    assert not any(recordings.available(s) for s in CATALOGUE.extraction_documents.values())


def _recording_copy(tmp_path: Path, predictions: bytes) -> Recordings:
    run = tmp_path / RECORDED_RUN
    run.mkdir(parents=True)
    shutil.copyfile(EVALUATIONS / RECORDED_RUN / "manifest.json", run / "manifest.json")
    (run / "predictions.jsonl").write_bytes(predictions)
    return Recordings(CATALOGUE, tmp_path)


def test_a_changed_recorded_output_is_never_replayed(tmp_path: Path) -> None:
    """The request hash names the input only: the outputs are pinned by their file digest."""
    original = (EVALUATIONS / RECORDED_RUN / "predictions.jsonl").read_bytes()
    rows = [json.loads(line) for line in original.decode("utf-8").splitlines()]
    replayable = next(r for r in rows if r["error"] is None and isinstance(r["raw"], dict))
    replayable["raw"]["invoice_number"] = "CHANGED-1"
    changed = "".join(json.dumps(r) + "\n" for r in rows).encode("utf-8")
    recordings = _recording_copy(tmp_path / "changed", changed)
    assert not any(recordings.available(s) for s in CATALOGUE.extraction_documents.values())
    # The same committed bytes with Windows line endings are still the committed recording.
    crlf = _recording_copy(tmp_path / "crlf", original.replace(b"\n", b"\r\n"))
    assert all(crlf.available(s) for s in CATALOGUE.extraction_documents.values())


def test_a_rejected_raw_amount_is_a_schema_failure() -> None:
    raw = RECORDINGS.replay(_sample(), sha256_hex(_sample())).raw
    outcome = Outcome("gpt-6-luna", "p", "0" * 64, {**raw, "total": "12,34,5.6.7"}, "raw")
    invoice, result = outcome.parsed()
    assert invoice is None and result.outcome == "invalid"
    assert [i.code for i in result.issues] == ["schema"] and "total" in result.issues[0].message


# --- field locations -----------------------------------------------------------------------


def test_fields_are_located_in_the_text_layer_and_never_guessed() -> None:
    pdf = _sample()
    invoice, _ = RECORDINGS.replay(pdf, sha256_hex(pdf)).parsed()
    assert invoice is not None
    located = locate_fields(pdf, invoice)
    assert {"invoice_number", "po_ref", "total"} <= set(located)
    width, height = inspect_pdf(pdf).page_sizes[0]
    for boxes in located.values():
        for box in boxes:
            x0, y0, x1, y1 = box["bbox"]
            assert box["page"] == 1 and 0 <= x0 < x1 <= width and 0 <= y0 < y1 <= height
    assert locate_fields(_pdf(1), invoice) == {}  # no text layer: nothing located


# --- money and costs -----------------------------------------------------------------------


def test_live_cost_is_exact_and_rounds_only_up() -> None:
    price = Price(Decimal("0.10"), Decimal("0.50"))
    assert exact_cost(Usage(1_000, 200), price) == Decimal("0.0002")
    assert exact_cost(Usage(1, 0), Price(Decimal("0.000003"), Decimal("0"))) == Decimal("1E-10")


@pytest.mark.parametrize("value", [0.25, "-1", "6", "NaN"])
def test_the_live_budget_is_a_bounded_decimal(value: Any) -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, live_budget_usd=value)


def test_live_ai_is_off_by_default() -> None:
    settings = Settings(_env_file=None)
    assert (settings.live_ai, settings.live_budget_usd) == ("off", Decimal("0.25"))


def test_edited_fields_name_exactly_what_changed() -> None:
    pdf = _sample()
    invoice, _ = RECORDINGS.replay(pdf, sha256_hex(pdf)).parsed()
    assert invoice is not None
    data = invoice.model_dump(mode="json")
    data["lines"][0]["unit_price"] = "1.00"
    data["po_ref"] = "PO-0"
    edited = Invoice.model_validate(data)
    assert edited_fields(invoice, edited) == ["lines[0].unit_price", "po_ref"]
    assert edited_fields(invoice, invoice) == []
    assert edited_fields(None, invoice) == ["*"]


# --- the API contract (no database) --------------------------------------------------------


def _client() -> TestClient:
    return TestClient(create_app(Settings(_env_file=None, environment="test", log_json=False)))


def test_validate_reports_schema_and_arithmetic_issues_without_a_database() -> None:
    pdf = _sample()
    invoice, _ = RECORDINGS.replay(pdf, sha256_hex(pdf)).parsed()
    assert invoice is not None
    data = invoice.model_dump(mode="json")
    client = _client()  # no lifespan, no connection: /validate is stateless
    valid = client.post("/api/validate", json={"invoice": data}).json()
    assert (valid["status"], valid["issues"]) == ("valid", [])
    data["lines"][0]["line_net"] = "1.00"
    invalid = client.post("/api/validate", json={"invoice": data}).json()
    assert invalid["status"] == "invalid"
    assert invalid["issues"][0] == {
        "code": "line_net_mismatch",
        "message": invalid["issues"][0]["message"],
        "line_index": 0,
    }
    assert isinstance(invalid["recomputed"]["total"], str)
    floats = client.post("/api/validate", json={"invoice": {**data, "total": 1.5}}).json()
    assert floats["status"] == "invalid" and floats["recomputed"] is None
    assert any("total" in i["message"] for i in floats["issues"])


def test_every_problem_code_has_a_status_and_documented_errors_are_problem_json() -> None:
    assert all(400 <= s < 600 for s, _ in problems.CODES.values())
    schema = json.loads(render())
    for path, operations in schema["paths"].items():
        for operation in operations.values():
            for status, response in operation["responses"].items():
                if status[0] in "45":
                    assert list(response["content"]) == ["application/problem+json"], path


def test_the_label_set_has_one_definition() -> None:
    # typing caches Literal[...] by its members, ignoring order: a second definition in another
    # order made the exported enum order depend on which module was imported first.
    assert schemas.Label is scenarios.Label
    assert set(get_args(scenarios.Label)) == set(LABELS)


def test_no_two_literals_list_the_same_members_in_another_order() -> None:
    """typing caches Literal[...] by its members, so a second definition in another order would
    make the contract's enum order depend on import order (found in M7.3)."""
    orders: dict[frozenset[object], set[tuple[object, ...]]] = {}
    for path in (BACKEND / "src" / "ledgerlens").rglob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Subscript) and getattr(node.value, "id", None) == "Literal":
                items = node.slice.elts if isinstance(node.slice, ast.Tuple) else [node.slice]
                if len(items) > 1 and all(isinstance(i, ast.Constant) for i in items):
                    values = tuple(cast(ast.Constant, i).value for i in items)
                    orders.setdefault(frozenset(values), set()).add(values)
    assert orders and all(len(found) == 1 for found in orders.values())


def test_no_amount_in_the_contract_is_a_json_number() -> None:
    schemas = json.loads(render())["components"]["schemas"]
    amounts = {
        "unit_price",
        "line_net",
        "line_tax",
        "subtotal",
        "tax_total",
        "total",
        "tax_rate",
        "cost_usd",
        "reserved_usd",
        "estimate_usd",
        "budget_usd",
        "spent_usd",
        "remaining_usd",
        # M7.2: comparison and exception evidence
        "approved_amount",
        "approver_limit",
        "difference",
        "limit",
        "invoice_unit_price",
        "po_unit_price",
        "po_gross",
        # M7.3: run costs and the deterministic impact
        "net_difference",
        "tax_difference",
        "gross_difference",
    }
    seen = 0
    for model in schemas.values():
        for name, prop in model.get("properties", {}).items():
            if name in amounts:
                seen += 1
                types = {o.get("type") for o in prop.get("anyOf", [prop])} - {"null"}
                assert types == {"string"}, name
    assert seen == 50  # scalar fields, including nullable amounts (M7.3: 5 run costs, 3 impact)
    candidate = schemas["DuplicateCandidate"]["properties"]
    for key in ("totals", "printed_totals"):
        pair = candidate[key]
        assert pair["type"] == "array" and pair["items"]["type"] == "string"
        assert pair["minItems"] == pair["maxItems"] == 2


def test_the_exported_schema_is_reproducible_and_committed() -> None:
    assert render() == render()
    assert OPENAPI.read_text(encoding="utf-8") == render(), (
        "frontend/src/lib/api/openapi.json is stale: run `pnpm run api:types`"
    )


def test_demo_errors_keep_their_code_and_job() -> None:
    error = DemoError("job_in_progress", "busy", job_id=4)
    assert (error.code, error.detail, error.job_id) == ("job_in_progress", "busy", 4)


def test_stored_exception_evidence_rejects_coercion() -> None:
    from ledgerlens.api.invoices import _exceptions_out
    from ledgerlens.db.models import ExceptionRecord

    row = ExceptionRecord(
        id=1,
        scenario="price_discrepancy",
        evidence={
            "purchase_order_id": "1",
            "po_number": "PO-X",
            "revision": 1,
            "lines": [
                {
                    "line_index": 0,
                    "item_code": "X",
                    "po_unit_price": "10.00",
                    "invoice_unit_price": "12.00",
                    "difference": "2.00",
                    "limit": "0.1000",
                }
            ],
        },
    )
    assert _exceptions_out([row])[0].scenario == "price_discrepancy"
    row.evidence["revision"] = True
    with pytest.raises(ValidationError):
        _exceptions_out([row])
    row.evidence["revision"] = 1
    row.scenario = "potential_duplicate"
    with pytest.raises(ValidationError):
        _exceptions_out([row])
