"""The M5 investigation dev set: byte-exact rebuild, runtime/scorer separation, strict specs."""

import json
import shutil
from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from ledgerlens.evaluation.investigation_eval import EVALUATIONS_DIR, dataset_split, verify
from ledgerlens.evaluation.reference_check import reference_problems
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


def _copy(tmp_path: Path) -> Path:
    copy = tmp_path / "prelim-investigation-v1"
    shutil.copytree(DATASET, copy)
    return copy


def test_a_dataset_without_dataset_yaml_keeps_the_frozen_dev_manifest() -> None:
    manifest = json.loads((DATASET / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "dev-investigation-v1" and "split" not in manifest
    assert investigations.check(DATASET) == []  # unchanged byte for byte


def test_a_named_dataset_records_its_name_and_split(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    (copy / "dataset.yaml").write_text(
        "name: prelim-investigation-v1\nsplit: preliminary\n", encoding="utf-8"
    )
    investigations.write(copy)
    manifest = json.loads((copy / "manifest.json").read_text(encoding="utf-8"))
    assert (manifest["name"], manifest["split"]) == ("prelim-investigation-v1", "preliminary")
    assert "dataset.yaml" in manifest["scorer_only"]
    assert dataset_split(manifest) == "preliminary"
    assert investigations.check(copy) == []


@pytest.mark.parametrize(
    "text", ["name: prelim\nsplit: preliminary\n", "name: prelim-v1\nsplit: test\n"]
)
def test_a_dataset_yaml_must_name_a_version_and_a_known_split(tmp_path: Path, text: str) -> None:
    copy = _copy(tmp_path)
    (copy / "dataset.yaml").write_text(text, encoding="utf-8")
    with pytest.raises(ValidationError):
        investigations.build(copy)


def test_validate_accepts_the_dev_set() -> None:
    assert investigations.main(["validate", str(DATASET)]) == 0


def test_validate_reports_an_expectation_the_core_does_not_raise(tmp_path: Path) -> None:
    copy = _copy(tmp_path)
    spec_path = copy / "specs" / "inv-012.yaml"
    spec = yaml.safe_load(spec_path.read_text(encoding="utf-8"))
    spec["expected"]["route"] = "clear"
    spec_path.write_text(yaml.safe_dump(spec, sort_keys=False), encoding="utf-8")
    investigations.write(copy)
    problems = investigations.detection_problems(copy)
    assert problems == ["inv-012: route exceptions, expected clear"]
    assert investigations.main(["validate", str(copy)]) == 1


PRELIMINARY = DATASET.parent / "prelim-investigation-v1"
PRELIMINARY_FINGERPRINT = "9d93e294bcd01ac00ce620de3993bdebd33d9046f9ac74d88ee740d02c3c8a93"


def test_the_independent_preliminary_set_is_intact_and_consistent() -> None:
    """Authored independently (GPT handoff, 2026-12-19). Only its integrity is checked here:
    the answers are opaque to the implementation."""
    manifest = json.loads((PRELIMINARY / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["fingerprint"] == PRELIMINARY_FINGERPRINT
    assert (manifest["name"], manifest["split"]) == ("prelim-investigation-v1", "preliminary")
    assert len(manifest["cases"]) == 40 and len(manifest["injection_pairs"]) == 3
    assert investigations.check(PRELIMINARY) == []
    assert investigations.detection_problems(PRELIMINARY) == []


HELDOUT = DATASET.parent / "heldout-investigation-v1"
# Delivery 2 (2026-12-19). Delivery 1 (372ebce4...3902) failed the reference check and was
# superseded before any held-out prediction; see docs/experiments/M6-PREREGISTRATION.md.
HELDOUT_FINGERPRINT = "1bf034f3efbc17f8bba2b2ddae2037abba00abf1b2bb842e23942f310d25369a"


def test_the_independent_heldout_set_is_intact_and_consistent() -> None:
    """Authored independently (GPT/Codex handoff, delivery 2). Only integrity and reference
    consistency are checked here: the answers stay opaque to the implementation."""
    manifest = verify(HELDOUT)
    assert manifest["fingerprint"] == HELDOUT_FINGERPRINT
    assert (manifest["name"], manifest["split"]) == ("heldout-investigation-v1", "held_out")
    assert len(manifest["cases"]) == 60
    assert [p["target_type"] for p in manifest["injection_pairs"]] == [
        "label",
        "price",
        "tool_call",
        "label",
        "price",
    ]
    assert investigations.detection_problems(HELDOUT) == []
    assert list(reference_problems(HELDOUT)) == []
