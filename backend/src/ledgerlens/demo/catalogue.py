"""The demo case library: development datasets only, runtime files only (M7.1, ADR-0012).

Two sources, both frozen and both development splits:
- ``dev-matching-v2``: 50 matching scenarios. Each loads its ``world/<doc>.json`` (suppliers, PO
  revisions, receipts, authorizations, prior invoices); its sample PDF is the ``dev-extraction-v1``
  document with the same id.
- ``dev-investigation-v1``: 15 investigation cases. Each loads its world; its sample PDF is the
  case invoice rendered with ``synthetic.render.render_pdf`` (template T1). That rendering is a
  demo convenience, not a dataset file, so no recorded extraction exists for it. A case whose
  invoice the templates cannot lay out (inv-015: a long injected note) has no sample PDF; its
  workspace still loads, and a PDF can be uploaded to it. Its contracts (M7.3) are the corpus
  versions of the world's own suppliers: the versions an investigation of the case may see.

Never read: ``expected/`` (the answer keys), ``specs/``, ground truth, and the held-out and
preliminary sets. Every file read is checked against its manifest hash first.
"""

import json
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path
from typing import Any, Literal

from ledgerlens.core.config import BACKEND_DIR
from ledgerlens.evaluation.harness import IntegrityError, load_dataset, read_verified
from ledgerlens.extraction.schema import Invoice
from ledgerlens.matching.records import World
from ledgerlens.retrieval.store import ContractRecord
from ledgerlens.synthetic.render import LayoutError, render_pdf
from ledgerlens.synthetic.scenarios import load_world_file

EVALUATIONS_DIR = BACKEND_DIR.parent / "evaluations"
MATCHING = Path("datasets/scenarios/dev-matching-v2")
EXTRACTION = Path("datasets/synthetic-invoices/dev-extraction-v1")
INVESTIGATION = Path("datasets/investigation/dev-investigation-v1")
RENDER_TEMPLATE = "T1"

Source = Literal["matching", "investigation"]
SampleKind = Literal["dataset", "rendered", "none"]


@dataclass(frozen=True)
class DemoCase:
    id: str  # "<dataset>/<case>"
    source: Source
    dataset: str
    case: str
    tag: str  # the dataset author's scenario tag
    sample: SampleKind

    @property
    def title(self) -> str:
        return self.tag.replace("-", " ").capitalize()


@dataclass(frozen=True)
class CaseContract:
    supplier_id: str  # the world's supplier id
    record: ContractRecord


@dataclass(frozen=True)
class LoadedCase:
    case: DemoCase
    document: str  # the case's subject document id
    ingest_seq: int  # the subject's ingest_seq: priors come before it
    world: World


class Catalogue:
    def __init__(self, evaluations_dir: Path = EVALUATIONS_DIR) -> None:
        self.root = evaluations_dir

    def _manifest(self, dataset: Path) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(
            (self.root / dataset / "manifest.json").read_text(encoding="utf-8")
        )
        return data

    @cached_property
    def _matching(self) -> dict[str, tuple[str, str]]:
        """case -> (tag, world sha256)."""
        manifest = self._manifest(MATCHING)
        if manifest["name"] != MATCHING.name:
            raise IntegrityError("unexpected matching dataset")
        return {s["id"]: (s["scenario"], s["world_sha256"]) for s in manifest["scenarios"]}

    @cached_property
    def _investigation(self) -> dict[str, tuple[str, str]]:
        manifest = self._manifest(INVESTIGATION)
        if manifest["name"] != INVESTIGATION.name:
            raise IntegrityError("unexpected investigation dataset")
        files: dict[str, str] = manifest["files"]
        return {c["case"]: (c["tag"], files[f"world/{c['case']}.json"]) for c in manifest["cases"]}

    @cached_property
    def extraction_documents(self) -> dict[str, str]:
        """dev-extraction-v1: document id -> PDF sha256 (the manifest's fingerprint checked)."""
        dataset = load_dataset(self.root / EXTRACTION)
        return {d.doc_id: d.sha256 for d in dataset.documents}

    @cached_property
    def extraction_dataset_sha256(self) -> str:
        return load_dataset(self.root / EXTRACTION).sha256

    def investigation_invoice(self, case: str) -> Invoice:
        """The original runtime input, including fields absent from C's first request."""
        path = self.root / INVESTIGATION / "world" / f"{case}.json"
        data = json.loads(read_verified(path, self._investigation[case][1]))
        return Invoice.model_validate(data["invoice"])

    def _rendered(self, case: str) -> bytes | None:
        try:
            return render_pdf(self.investigation_invoice(case), RENDER_TEMPLATE)
        except LayoutError:
            return None

    @cached_property
    def _renderable(self) -> frozenset[str]:
        return frozenset(c for c in self._investigation if self._rendered(c) is not None)

    def cases(self) -> list[DemoCase]:
        matching = [
            DemoCase(f"{MATCHING.name}/{case}", "matching", MATCHING.name, case, tag, "dataset")
            for case, (tag, _) in sorted(self._matching.items())
        ]
        investigation = [
            DemoCase(
                f"{INVESTIGATION.name}/{case}",
                "investigation",
                INVESTIGATION.name,
                case,
                tag,
                "rendered" if case in self._renderable else "none",
            )
            for case, (tag, _) in sorted(self._investigation.items())
        ]
        return matching + investigation

    def get(self, case_id: str) -> DemoCase | None:
        return next((c for c in self.cases() if c.id == case_id), None)

    def _world_path(self, case: DemoCase) -> tuple[Path, str]:
        if case.source == "matching":
            return self.root / MATCHING / "world" / f"{case.case}.json", self._matching[case.case][
                1
            ]
        sha = self._investigation[case.case][1]
        return self.root / INVESTIGATION / "world" / f"{case.case}.json", sha

    def load(self, case: DemoCase) -> LoadedCase:
        path, sha256 = self._world_path(case)
        read_verified(path, sha256)
        document, ingest_seq, world = load_world_file(path)
        if document != case.case:
            raise IntegrityError(f"{path.name} describes {document!r}, not {case.case!r}")
        return LoadedCase(case, document, ingest_seq, world)

    @cached_property
    def investigation_fingerprint(self) -> str:
        return str(self._manifest(INVESTIGATION)["fingerprint"])

    @cached_property
    def _corpus(self) -> list[dict[str, Any]]:
        path = self.root / INVESTIGATION / "corpus" / "contracts.json"
        sha256 = self._manifest(INVESTIGATION)["files"]["corpus/contracts.json"]
        rows: list[dict[str, Any]] = json.loads(read_verified(path, sha256))
        return rows

    def contracts(self, case: DemoCase, world: World) -> list[CaseContract]:
        """The contract versions of the world's suppliers (investigation cases only), in corpus
        order. A matching case has no corpus."""
        if case.source != "investigation":
            return []
        suppliers = {s.id for s in world.suppliers}
        return [
            CaseContract(
                r["supplier_id"],
                ContractRecord(
                    r["contract_id"],
                    r["supplier_name"],
                    r["version"],
                    date.fromisoformat(r["effective_from"]),
                    date.fromisoformat(r["signed_date"]),
                    r["text"],
                ),
            )
            for r in self._corpus
            if r["supplier_id"] in suppliers
        ]

    def sample_pdf(self, case: DemoCase) -> bytes | None:
        """The case's sample PDF, verified (dataset) or rendered; None if it has none."""
        if case.source == "matching":
            sha256 = self.extraction_documents[case.case]
            return read_verified(self.root / EXTRACTION / "documents" / f"{case.case}.pdf", sha256)
        return self._rendered(case.case)
