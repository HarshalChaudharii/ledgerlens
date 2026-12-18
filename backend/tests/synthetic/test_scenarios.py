"""Frozen matching scenarios (M3 step 5): the specs, the builder and the committed dataset."""

import json
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import validate_invoice
from ledgerlens.matching.match import detect, po_gross, route
from ledgerlens.synthetic import scenarios
from ledgerlens.synthetic.dataset import json_bytes
from ledgerlens.synthetic.scenarios import (
    RULES,
    ScenarioSpec,
    build,
    check,
    load_world_file,
    world_document,
)

REPO = Path(__file__).resolve().parents[3]
SCENARIOS = REPO / "evaluations" / "datasets" / "scenarios" / "dev-matching-v1"
SOURCE = REPO / "evaluations" / "datasets" / "synthetic-invoices" / "dev-extraction-v1"
SOURCE_SHA = "10dd64f48ef0f97841fca0b405fe980c853dcd30a33fc26a5062e5311bf58c09"
# Pinned: changing any spec, the supplier master or the builder's output changes this value.
FINGERPRINT = "45f15c506b61f40708ea167341acae6091f74e9bf928e26323fa11752b01188d"
EXPECTATION_KEYS = {"expected", "flag", "label", "row", "rules", "route", "status"}


def _manifest() -> dict[str, Any]:
    data: dict[str, Any] = json.loads((SCENARIOS / "manifest.json").read_text(encoding="utf-8"))
    return data


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {k for v in value.values() for k in _keys(v)}
    if isinstance(value, list):
        return {k for v in value for k in _keys(v)}
    return set()


def _spec(document: str) -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load(
        (SCENARIOS / "specs" / f"{document}.yaml").read_text(encoding="utf-8")
    )
    return data


def _ground_truth(document: str) -> Invoice:
    raw = json.loads((SOURCE / "ground_truth" / f"{document}.json").read_text(encoding="utf-8"))
    return Invoice.model_validate(raw["invoice"])


# --- the committed dataset ---------------------------------------------------------------------


def test_committed_dataset_rebuilds_byte_exactly() -> None:
    assert check(SCENARIOS, SOURCE) == []


def test_fingerprint_and_source_are_pinned() -> None:
    manifest = _manifest()
    assert manifest["fingerprint"] == FINGERPRINT
    assert manifest["source_dataset"] == {"name": "dev-extraction-v1", "sha256": SOURCE_SHA}
    assert manifest["count"] == 50
    assert [e["id"] for e in manifest["scenarios"]] == [f"doc-{i:04d}" for i in range(1, 51)]


def test_world_files_carry_no_expectations() -> None:
    """Leakage: the runtime side never sees what the scorer expects."""
    for path in sorted((SCENARIOS / "world").glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        assert not _keys(data) & EXPECTATION_KEYS, path.name
        assert set(data) == {"document", "ingest_seq", "world"}


def test_world_files_round_trip_through_the_loader() -> None:
    for path in sorted((SCENARIOS / "world").glob("*.json")):
        document, _, world = load_world_file(path)
        assert json_bytes(world_document(document, world)) == path.read_bytes()


def test_every_prior_invoice_is_arithmetically_valid() -> None:
    for path in sorted((SCENARIOS / "world").glob("*.json")):
        _, _, world = load_world_file(path)
        for prior in world.invoices:
            assert validate_invoice(prior.invoice).outcome == "valid", prior.id


def test_clean_input_meets_every_frozen_expectation() -> None:
    """The matcher on ground truth agrees with every hand-written status, route and flag."""
    for path in sorted((SCENARIOS / "world").glob("*.json")):
        document, seq, world = load_world_file(path)
        expected = json.loads((SCENARIOS / "expected" / path.name).read_text(encoding="utf-8"))
        result = detect(_ground_truth(document), document_id=document, ingest_seq=seq, world=world)
        assert result.status == expected["status"], document
        assert route(result).route == expected["route"], document
        assert {r: r in result.flags for r in RULES} == {
            r: v["flag"] for r, v in expected["rules"].items()
        }, document


def test_coverage_has_positives_and_negatives_for_every_rule() -> None:
    expected = [
        json.loads(p.read_text(encoding="utf-8")) for p in (SCENARIOS / "expected").glob("*.json")
    ]
    matched = [e for e in expected if e["status"] == "matched"]
    for rule in RULES:
        flags = [e["rules"][rule]["flag"] for e in matched]
        assert flags.count(True) >= 5 and flags.count(False) >= 5, rule
    assert {e["status"] for e in expected} == {
        "matched",
        "unknown_supplier",
        "supplier_conflict",
        "unmatched_po",
    }


# --- what the builder derives ------------------------------------------------------------------


def test_default_records_mirror_the_invoice() -> None:
    world = load_world_file(SCENARIOS / "world" / "doc-0002.json")[2]
    invoice = _ground_truth("doc-0002")
    (order,) = world.purchase_orders
    assert (order.id, order.po_number, order.revision, order.supplier_id) == (
        "PO-1558r1",
        "PO-1558",
        1,
        "sahyadri",
    )
    assert [(ln.item_code, ln.qty, ln.unit_price) for ln in order.lines] == [
        (ln.item_code, ln.qty, ln.unit_price) for ln in invoice.lines
    ]
    assert po_gross(order) == invoice.total
    (receipt,) = world.goods_receipts
    assert [(ln.item_code, ln.qty_received, ln.qty_rejected) for ln in receipt.lines] == [
        (ln.item_code, ln.qty, 0) for ln in invoice.lines
    ]
    (authorization,) = world.authorizations
    assert authorization.po_revision == 1
    assert str(authorization.approved_amount) == scenarios.UNLIMITED
    assert world.invoices == ()


def test_prior_invoice_overrides_and_recomputed_totals() -> None:
    world = load_world_file(SCENARIOS / "world" / "doc-0035.json")[2]
    (prior,) = world.invoices
    assert (prior.id, prior.ingest_seq, prior.disposition) == ("doc-0035-P1", 1, "pending")
    ppr = next(ln for ln in prior.invoice.lines if ln.item_code == "PPR-06")
    assert ppr.qty == 200
    assert prior.invoice.total != _ground_truth("doc-0035").total


# --- spec validation ---------------------------------------------------------------------------


def _valid_spec() -> dict[str, Any]:
    return _spec("doc-0005")


def test_a_valid_spec_parses() -> None:
    ScenarioSpec.model_validate(_valid_spec())


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (lambda s: s.update(unexpected=1), "Extra inputs"),
        (lambda s: s["expected"]["rules"]["price_discrepancy"].pop("label"), "label is required"),
        (
            lambda s: s["expected"]["rules"]["quantity_discrepancy"].update(label="approve"),
            "label is required",
        ),
        (lambda s: s["expected"]["rules"].pop("potential_duplicate"), "exactly the rules"),
        (lambda s: s["expected"].update(status="cleared"), "status"),
        (lambda s: s.update(no_purchase_order=True), "no_purchase_order excludes"),
        (
            lambda s: s.update(goods_receipts=[], receipt_patch={"HAT-02": [1, 0]}),
            "default receipt only",
        ),
        (lambda s: s.update(spec_version=2), "spec_version"),
    ],
)
def test_invalid_specs_are_refused(change: Any, message: str) -> None:
    spec = _valid_spec()
    change(spec)
    with pytest.raises(ValidationError, match=message):
        ScenarioSpec.model_validate(spec)


def _copy(tmp_path: Path) -> Path:
    target = tmp_path / "dev-matching-v1"
    shutil.copytree(SCENARIOS / "specs", target / "specs")
    shutil.copy(SCENARIOS / "suppliers.yaml", target / "suppliers.yaml")
    return target


def _rewrite(target: Path, document: str, change: Any) -> None:
    path = target / "specs" / f"{document}.yaml"
    spec = yaml.safe_load(path.read_text(encoding="utf-8"))
    change(spec)
    path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")


def test_a_ground_truth_hash_mismatch_is_refused(tmp_path: Path) -> None:
    target = _copy(tmp_path)
    _rewrite(target, "doc-0005", lambda s: s.update(ground_truth_sha256="0" * 64))
    with pytest.raises(ValueError, match="ground-truth hash"):
        build(target, SOURCE)


def test_a_change_to_an_item_not_on_the_invoice_is_refused(tmp_path: Path) -> None:
    target = _copy(tmp_path)
    _rewrite(
        target,
        "doc-0005",
        lambda s: s["purchase_order"]["revisions"][0]["prices"].update({"NOPE-99": "1.00"}),
    )
    with pytest.raises(ValueError, match="not on the invoice"):
        build(target, SOURCE)


def test_an_unknown_supplier_key_is_refused(tmp_path: Path) -> None:
    target = _copy(tmp_path)
    _rewrite(target, "doc-0005", lambda s: s.update(suppliers={"omit": ["nobody"]}))
    with pytest.raises(ValueError, match="unknown supplier key"):
        build(target, SOURCE)


def test_a_spec_file_must_be_named_after_its_document(tmp_path: Path) -> None:
    target = _copy(tmp_path)
    (target / "specs" / "doc-0005.yaml").rename(target / "specs" / "doc-9999.yaml")
    with pytest.raises(ValueError, match="file name must be the document id"):
        build(target, SOURCE)


def test_check_reports_an_edited_generated_file(tmp_path: Path) -> None:
    target = _copy(tmp_path)
    scenarios.write(target, SOURCE)
    assert check(target, SOURCE) == []
    (target / "world" / "doc-0001.json").write_bytes(b"{}\n")
    (target / "world" / "doc-0999.json").write_bytes(b"{}\n")
    assert check(target, SOURCE) == ["world/doc-0001.json", "world/doc-0999.json"]
