"""GPT's evidence regressions (review of d22df32), on the real dataset records and tools:
an amount bound to the wrong item, and abstentions that do not cite their reason."""

import json
from typing import Any

from ledgerlens.evaluation import investigation_eval as ev
from ledgerlens.investigation.evidence import item_prices
from ledgerlens.investigation.runner import exceptions_for
from ledgerlens.investigation.schema import Proposal
from ledgerlens.investigation.search import ChunkHit, ListSearch
from ledgerlens.investigation.tools import Toolbox
from ledgerlens.investigation.validator import validate
from ledgerlens.retrieval.chunking import chunk_contract
from tests.synthetic.test_investigations import DATASET


def _box(case_id: str, versions: list[tuple[str, str]]) -> tuple[Toolbox, dict[str, Any]]:
    """An investigation of ``case_id`` that fetched its records and the price clauses
    (clause 2) of ``versions``."""
    manifest = ev.verify(DATASET)
    cases, records = ev.load_runtime(DATASET, manifest)
    (case,) = [c for c in cases if c.document_id == case_id]
    (exc,) = [e for e in exceptions_for(case) if e.scenario == "price_discrepancy"]
    chunks = [
        ChunkHit(r.contract_id, r.version, c.clause, c.text)
        for r in records
        if (r.contract_id, r.version) in versions
        for c in chunk_contract(r.text)
        if c.clause == 2
    ]
    box = Toolbox(case, exc, ListSearch(chunks), "hybrid")
    got: dict[str, Any] = {}
    for name, args in [
        ("get_exception", {"exception_id": exc.exception_id}),
        ("get_invoice", {"invoice_id": case_id}),
        ("get_purchase_order", {"po_number": exc.po_number}),
        ("search_contracts", {"query": "HAT-02 unit price", "k": 5}),
    ]:
        got[name] = box.call(name, args)
    return box, got


def _proposal(
    exc_id: str,
    label: str,
    claims: list[tuple[str, str | None, str, str]],
    reason: str | None = None,
) -> Proposal:
    return Proposal.model_validate_json(
        json.dumps(
            {
                "exception_id": exc_id,
                "label": label,
                "rationale": "r",
                "claims": [
                    {"field": f, "item_code": i, "value": v, "evidence_id": e}
                    for f, i, v, e in claims
                ],
                "confidence": "high",
                "abstained": label == "abstain",
                "abstain_reason": reason,
            }
        )
    )


def _records(got: dict[str, Any]) -> list[tuple[str, str | None, str, str]]:
    line = got["get_invoice"]["lines"][0]
    po_line = got["get_purchase_order"]["lines"][0]
    po = got["get_purchase_order"]
    return [
        ("invoice_unit_price", "HAT-02", line["unit_price"], line["evidence_id"]),
        ("po_unit_price", "HAT-02", po_line["unit_price"], po_line["evidence_id"]),
        ("po_order_date", None, po["order_date"], po["evidence_id"]),
    ]


C78 = [("C-78", "A2"), ("C-78", "A3")]


def test_an_amount_must_belong_to_the_claimed_item() -> None:
    box, got = _box("inv-003", C78)
    a2, a3 = "contract:C-78/A2#chunk:2", "contract:C-78/A3#chunk:2"
    assert item_prices(box.ledger.get(a2).text or "", "HAT-02") == {"298"}  # type: ignore[union-attr]
    wrong = _proposal(
        box.exception.exception_id,
        "approve",
        [
            *_records(got),
            ("contract_unit_price", "HAT-02", "41.00", a2),
            ("contract_unit_price", "HAT-02", "41.00", a3),
        ],
    )
    check = validate(wrong, box.exception, box.ledger)
    # ₹41 is GLV-01's price in the same clause: rejected for both versions
    assert not check.passed
    assert f"value_not_found:contract_unit_price@{a2}" in check.failures
    assert f"value_not_found:contract_unit_price@{a3}" in check.failures


def test_a_conflict_abstention_must_cite_the_conflict() -> None:
    box, got = _box("inv-003", C78)
    exc_id = box.exception.exception_id
    date_only = _proposal(exc_id, "abstain", _records(got)[2:], "conflicting_evidence")
    check = validate(date_only, box.exception, box.ledger)
    assert "missing_claim:conflict_support" in check.failures  # downgraded: guardrail
    both = _proposal(
        exc_id,
        "abstain",
        [
            ("contract_unit_price", "HAT-02", "298.00", "contract:C-78/A2#chunk:2"),
            ("contract_unit_price", "HAT-02", "305.00", "contract:C-78/A3#chunk:2"),
        ],
        "conflicting_evidence",
    )
    supported = validate(both, box.exception, box.ledger)
    assert supported.passed and supported.abstain_support == {
        "reason": "conflicting_evidence",
        "supported": True,
        "rule": "price_conflicting_evidence",
    }


def test_a_missing_evidence_abstention_without_support_is_recorded_as_unsupported() -> None:
    box, got = _box("inv-006", [("C-81", "A1")])
    exc_id = box.exception.exception_id
    bare = _proposal(exc_id, "abstain", [], "missing_evidence")
    check = validate(bare, box.exception, box.ledger)
    assert check.passed  # §7: citations optional, the label may stay abstain
    assert check.abstain_support is not None and check.abstain_support["supported"] is False
    cited = validate(
        _proposal(exc_id, "abstain", _records(got), "missing_evidence"),
        box.exception,
        box.ledger,
    )
    # the applicable A1 price schedule was returned and lists no HAT-02 price
    assert cited.abstain_support is not None and cited.abstain_support["supported"] is True


def test_a_missing_evidence_abstention_that_never_saw_the_schedule_is_unsupported() -> None:
    box, got = _box("inv-006", [])  # searched, but nothing from the applicable version
    check = validate(
        _proposal(box.exception.exception_id, "abstain", _records(got), "missing_evidence"),
        box.exception,
        box.ledger,
    )
    assert check.abstain_support is not None and check.abstain_support["supported"] is False


def test_the_spec_example_still_binds_both_amounts_to_the_item() -> None:
    text = "HAT-02 previously cost ₹315; the revised price is ₹298."
    assert item_prices(text, "HAT-02") == {"315", "298"}  # PRODUCT-SPEC §7: structural only
