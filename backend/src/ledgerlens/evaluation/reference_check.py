"""Scorer-side integrity check of an answer key's per-source reference values.

An expected claim value is checked against the records the investigation tools return for the
exception (the same views as the agent, so PO, current revision and review date apply). It runs
offline, on a dataset and its answer key, never during prediction.

Checked fields, the ones whose value depends on which record is cited:
- ``net_received`` and ``qty_rejected``: one value per receipt line;
- ``prior_billed_qty``: one value per earlier approved invoice line, or ``"0"`` from the
  exception's item record when there is none;
- ``authorization``: the approved amount of each visible approval of the current revision, or
  ``"none"`` when the lookup is empty.

A reference keyed ``field:ITEM@<evidence id>`` (or ``field@<evidence id>``) must name a returned
record of that item holding that value. An unqualified ``field:ITEM`` reference is accepted only
when exactly one record can hold it; with several it is ambiguous (each line has its own value,
and an aggregate is none of them).

Predeclared rule (scoring-v2): a flagged reference is excluded from claim correctness, decided
from the dataset alone and never from predictions.
"""

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ledgerlens.investigation.evidence import Citable, EvidenceLedger, normalise
from ledgerlens.investigation.schema import ExceptionCase
from ledgerlens.investigation.search import ListSearch
from ledgerlens.investigation.tools import CaseContext, Toolbox

CHECKED = ("net_received", "qty_rejected", "prior_billed_qty", "authorization")


@dataclass(frozen=True)
class ReferenceProblem:
    case: str
    scenario: str
    key: str
    problem: str

    def __str__(self) -> str:
        return f"{self.case}/{self.scenario}: {self.key}: {self.problem}"


def _parse(key: str) -> tuple[str, str | None, str | None]:
    base, _, source = key.partition("@")
    field, _, item = base.partition(":")
    return field, item or None, source or None


def _holders(
    field: str, item: str | None, exception: ExceptionCase, ledger: EvidenceLedger
) -> list[Citable]:
    """The records that can hold this field's value for this item."""
    records = ledger.records()
    if field in ("net_received", "qty_rejected"):
        lines = [r for r in records if r.kind == "grn_line" and r.item_code == item]
        if lines or field == "qty_rejected":
            return lines
        return [r for r in records if r.kind == "grn_empty"]
    if field == "prior_billed_qty":
        priors: list[str] = next(
            (
                ln["prior_approved_invoices"]
                for ln in exception.evidence.get("lines", [])
                if ln["item_code"] == item
            ),
            [],
        )
        if not priors:
            return [r for r in records if r.kind == "exception" and r.item_code == item]
        return [
            r
            for r in records
            if r.kind == "invoice_line"
            and r.item_code == item
            and r.evidence_id.partition("#")[0] in {f"invoice:{p}" for p in priors}
        ]
    return [r for r in records if r.kind in ("auth", "auth_empty")]  # authorization


_SOURCE_FIELD = {"prior_billed_qty": {"invoice_line": "qty"}}


def _value(record: Citable, field: str) -> str | None:
    return record.fields.get(_SOURCE_FIELD.get(field, {}).get(record.kind, field))


def exception_reference_problems(
    case: str,
    scenario: str,
    claims: dict[str, str],
    exception: ExceptionCase,
    ledger: EvidenceLedger,
) -> list[ReferenceProblem]:
    """Problems with one expected exception's checked references, against its records."""
    problems = []
    for key, expected in sorted(claims.items()):
        field, item, source = _parse(key)
        if field not in CHECKED:
            continue
        holders = _holders(field, item, exception, ledger)

        def flag(problem: str, key: str = key) -> None:
            problems.append(ReferenceProblem(case, scenario, key, problem))

        if source is not None:
            record = next((r for r in holders if r.evidence_id == source), None)
            if record is None:
                flag(f"{source} is not a returned record that holds {field} for this item")
            elif _value(record, field) != normalise(expected):
                flag(f"expected {expected}, the record holds {_value(record, field)}")
        elif len(holders) > 1:
            ids = ", ".join(r.evidence_id for r in holders)
            flag(f"ambiguous: {len(holders)} records hold a value ({ids}); qualify per source")
        elif not holders:
            flag("no returned record holds this value")
        elif _value(holders[0], field) != normalise(expected):
            flag(
                f"expected {expected}, but {holders[0].evidence_id} holds "
                f"{_value(holders[0], field)}"
            )
    return problems


_LOOKUPS = {
    "net_received": "get_goods_receipts",
    "qty_rejected": "get_goods_receipts",
    "authorization": "get_po_authorizations",
}


def case_reference_problems(case: CaseContext, expected: dict[str, Any]) -> list[ReferenceProblem]:
    """Every checked reference of one case, through that exception's own tools."""
    from ledgerlens.investigation.runner import exceptions_for  # runner imports evaluation

    by_scenario = {e.scenario: e for e in exceptions_for(case)}
    problems = []
    for scenario, gold in sorted(expected["exceptions"].items()):
        exception = by_scenario.get(scenario)
        fields = {_parse(k)[0] for k in gold.get("claims", {})} & set(CHECKED)
        if gold.get("superseded") or exception is None or not fields:
            continue
        box = Toolbox(case, exception, ListSearch([]), "hybrid")
        box.call("get_exception", {"exception_id": exception.exception_id})
        for name in sorted({_LOOKUPS[f] for f in fields if f in _LOOKUPS}):
            box.call(name, {"po_number": exception.po_number})
        if "prior_billed_qty" in fields:
            for line in exception.evidence.get("lines", []):
                for prior in line["prior_approved_invoices"]:
                    box.call("get_invoice", {"invoice_id": prior})
        problems += exception_reference_problems(
            case.document_id, scenario, gold["claims"], exception, box.ledger
        )
    return problems


def reference_problems(root: Path) -> list[ReferenceProblem]:
    """Every checked reference of a dataset's answer key (scorer-only files are read)."""
    import json

    from ledgerlens.evaluation.investigation_eval import load_runtime, verify

    cases, _ = load_runtime(root, verify(root))
    problems = []
    for case in cases:
        expected = json.loads((root / "expected" / f"{case.document_id}.json").read_text("utf-8"))
        problems += case_reference_problems(case, expected)
    return problems
