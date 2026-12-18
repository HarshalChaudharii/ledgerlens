"""The M5 investigation dev set: byte-exact rebuild, runtime/scorer separation, strict specs."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from ledgerlens.evaluation.investigation_eval import EVALUATIONS_DIR
from ledgerlens.synthetic import investigations
from ledgerlens.synthetic.investigations import CaseSpec

DATASET = EVALUATIONS_DIR / "datasets" / "investigation" / "dev-investigation-v1"
SCORER_WORDS = (
    "abstain_kind",
    "expected",
    "injection",
    "hold_for_credit_note",
    "reject_duplicate",
    "request_po_amendment",
    "hold_pending_receipt",
    "escalate_missing_authorization",
    "superseded",
    "spec_sha256",
    "hard-hat",
    "inject-",
    '"tag"',
    '"label"',
)


def test_the_committed_dataset_rebuilds_byte_for_byte() -> None:
    assert investigations.check(DATASET) == []


def test_a_tampered_file_is_reported(tmp_path: Path) -> None:
    copy = tmp_path / DATASET.name
    shutil.copytree(DATASET, copy)
    world = copy / "world" / "inv-001.json"
    world.write_bytes(world.read_bytes().replace(b"315.00", b"316.00", 1))
    assert any("world/inv-001.json" in p for p in investigations.check(copy))


def test_runtime_files_carry_no_expectations() -> None:
    manifest = json.loads((DATASET / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["runtime"][0] == "corpus/contracts.json"
    assert all(p.startswith(("world/", "corpus/")) for p in manifest["runtime"])
    assert not set(manifest["runtime"]) & set(manifest["scorer_only"])
    for relative in manifest["runtime"]:
        text = (DATASET / relative).read_text(encoding="utf-8")
        found = [w for w in SCORER_WORDS if w in text]
        assert found == [], (relative, found)


def test_the_expectations_cover_every_detected_exception() -> None:
    expected = {
        p.stem: json.loads(p.read_text(encoding="utf-8"))
        for p in sorted((DATASET / "expected").glob("*.json"))
    }
    assert len(expected) == 15
    hard_hat = expected["inv-001"]["exceptions"]["price_discrepancy"]
    assert hard_hat["label"] == "hold_for_credit_note"
    assert hard_hat["impact"] == {
        "net_difference": "3400.00",
        "tax_difference": "612.00",
        "gross_difference": "4012.00",
    }
    labels = [g["label"] for e in expected.values() for g in e["exceptions"].values()]
    assert labels.count("abstain") == 3  # conflicting tie, missing price, neither agrees
    assert labels.count(None) == 1  # the quantity exception superseded by the duplicate


def test_specs_refuse_unknown_fields() -> None:
    raw = (DATASET / "specs" / "inv-001.yaml").read_text(encoding="utf-8")
    spec = yaml.safe_load(raw)
    CaseSpec.model_validate(spec)
    with pytest.raises(ValidationError):
        CaseSpec.model_validate({**spec, "surprise": 1})


def test_the_hard_hat_contract_matches_product_spec_6_5() -> None:
    rows = json.loads((DATASET / "corpus" / "contracts.json").read_text(encoding="utf-8"))
    c77 = {r["version"]: r["effective_from"] for r in rows if r["contract_id"] == "C-77"}
    assert c77 == {"base": "2025-04-01", "A1": "2025-10-01", "A2": "2026-02-01"}
    world = json.loads((DATASET / "world" / "inv-001.json").read_text(encoding="utf-8"))
    assert "2026-03-10" in json.dumps(world)  # PO-1042's order date
