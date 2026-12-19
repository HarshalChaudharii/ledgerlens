"""Each PRODUCT-SPEC §7 validator check, failing on its own."""

import json
from datetime import date

import pytest

from ledgerlens.investigation.decision import Observations, decide
from ledgerlens.investigation.evidence import Citable, EvidenceLedger
from ledgerlens.investigation.runner import exceptions_for
from ledgerlens.investigation.schema import ExceptionCase, Proposal
from ledgerlens.investigation.search import ListSearch
from ledgerlens.investigation.tools import Toolbox
from ledgerlens.investigation.validator import validate
from tests.investigation.helpers import SAHYADRI, case, contract, hard_hat, price_chunks

GOOD = [
    ("invoice_unit_price", "HAT-02", "315.00", "invoice:inv-001#line:1"),
    ("po_unit_price", "HAT-02", "298.00", "po:PO-1042#line:1"),
    ("po_order_date", None, "2026-03-10", "po:PO-1042"),
    ("contract_unit_price", "HAT-02", "298.00", "contract:C-77/A2#chunk:2"),
]


def proposal(
    claims: list[tuple[str, str | None, str, str]],
    label: str = "hold_for_credit_note",
    **kw: object,
) -> Proposal:
    return Proposal.model_validate_json(
        json.dumps(
            {
                "exception_id": kw.get("exception_id", "EX-inv-001-price"),
                "label": label,
                "rationale": "r",
                "claims": [
                    {"field": f, "item_code": i, "value": v, "evidence_id": e}
                    for f, i, v, e in claims
                ],
                "confidence": "high",
                "abstained": label == "abstain",
                "abstain_reason": kw.get("reason"),
            }
        )
    )


def investigated(**kwargs: object) -> Toolbox:
    case_, search = hard_hat(**kwargs)
    (exc,) = exceptions_for(case_)
    box = Toolbox(case_, exc, search, "hybrid")
    for name, args in [
        ("get_exception", {"exception_id": exc.exception_id}),
        ("get_invoice", {"invoice_id": "inv-001"}),
        ("get_purchase_order", {"po_number": "PO-1042"}),
        ("search_contracts", {"query": "HAT-02 price", "k": 5}),
    ]:
        box.call(name, args)
    return box


def check(box: Toolbox, p: Proposal) -> list[str]:
    return validate(p, box.exception, box.ledger).failures


def test_the_hard_hat_citations_pass() -> None:
    box = investigated()
    assert check(box, proposal(GOOD)) == []


@pytest.mark.parametrize(
    ("index", "replacement", "failure"),
    [
        (
            3,
            ("contract_unit_price", "HAT-02", "298.00", "contract:C-77/A9#chunk:2"),
            "unknown_evidence",
        ),  # invented
        (
            1,
            ("po_unit_price", "HAT-02", "298.00", "po:PO-1042r0#line:1"),
            "unknown_evidence",
        ),  # stale revision
        (
            0,
            ("invoice_unit_price", "HAT-02", "315.00", "invoice:inv-002#line:1"),
            "unknown_evidence",
        ),  # other case
        (
            0,
            ("invoice_unit_price", "HAT-02", "316.00", "invoice:inv-001#line:1"),
            "value_not_found",
        ),
        (
            3,
            ("contract_unit_price", "HAT-02", "297.00", "contract:C-77/A2#chunk:2"),
            "value_not_found",
        ),
        (
            3,
            ("contract_unit_price", "HAT-02", "315.00", "contract:C-77/A1#chunk:2"),
            "not_applicable_version",
        ),
        (
            3,
            ("contract_unit_price", "GLV-01", "298.00", "contract:C-77/A2#chunk:2"),
            "item_not_found",
        ),
        (
            0,
            ("invoice_unit_price", "VEST-05", "315.00", "invoice:inv-001#line:1"),
            "item_not_found",
        ),
        (1, ("po_unit_price", "HAT-02", "298.00", "po:PO-1042"), "wrong_record"),
    ],
)
def test_each_claim_check_fails_alone(
    index: int, replacement: tuple[str, str | None, str, str], failure: str
) -> None:
    box = investigated()
    claims = list(GOOD)
    claims[index] = replacement
    failures = check(box, proposal(claims))
    assert any(f.startswith(failure) for f in failures)
    # every other failure concerns the replaced claim, or the claim it no longer provides
    assert all(f.endswith("@" + replacement[3]) or f.startswith("missing") for f in failures)


def test_missing_required_claims() -> None:
    box = investigated()
    assert check(box, proposal(GOOD[:3])) == [
        "missing_claim:contract_unit_price:HAT-02",
        "missing_version_citation:HAT-02:A2",
    ]
    assert check(box, proposal([GOOD[0], GOOD[1], GOOD[3]])) == ["missing_claim:po_order_date"]


def test_wrong_exception_and_a_label_outside_the_scenario() -> None:
    box = investigated()
    assert check(box, proposal(GOOD, exception_id="EX-inv-002-price")) == ["wrong_exception_id"]
    assert check(box, proposal(GOOD, label="reject_duplicate")) == [
        "label_not_applicable:reject_duplicate"
    ]


def test_a_wrong_supplier_contract_never_reaches_the_ledger() -> None:
    case_, _ = hard_hat()
    _, foreign = contract("C-77X", SAHYADRI)
    _, own = contract()
    (exc,) = exceptions_for(case_)
    box = Toolbox(case_, exc, ListSearch(price_chunks(foreign) + price_chunks(own)), "hybrid")
    box.call("search_contracts", {"query": "HAT-02", "k": 5})
    claims = list(GOOD)
    claims[3] = ("contract_unit_price", "HAT-02", "298.00", "contract:C-77X/A2#chunk:2")
    assert check(box, proposal(claims))[0].startswith("unknown_evidence")


TIE = (
    ("base", date(2025, 4, 1), date(2025, 3, 18), "300.00"),
    ("A2", date(2026, 2, 1), date(2026, 1, 20), "298.00"),
    ("A3", date(2026, 2, 1), date(2026, 1, 22), "305.00"),
)


def tied(prices: tuple[str, str]) -> Toolbox:
    versions = (TIE[0], (*TIE[1][:3], prices[0]), (*TIE[2][:3], prices[1]))
    meta, chunks = contract(versions=versions)
    case_ = case(meta=meta)
    (exc,) = exceptions_for(case_)
    box = Toolbox(case_, exc, ListSearch(price_chunks(chunks)), "hybrid")
    for name, args in [
        ("get_exception", {"exception_id": exc.exception_id}),
        ("get_invoice", {"invoice_id": "inv-001"}),
        ("get_purchase_order", {"po_number": "PO-1042"}),
        ("search_contracts", {"query": "HAT-02", "k": 5}),
    ]:
        box.call(name, args)
    return box


def test_a_tie_needs_a_price_citation_from_each_version() -> None:
    box = tied(("298.00", "298.00"))
    only_a2 = check(box, proposal(GOOD))
    assert only_a2 == ["missing_version_citation:HAT-02:A3"]
    both = [*GOOD, ("contract_unit_price", "HAT-02", "298.00", "contract:C-77/A3#chunk:2")]
    assert check(box, proposal(both)) == []


def test_tied_versions_with_different_prices_are_rejected_for_a_decision() -> None:
    box = tied(("298.00", "305.00"))
    both = [*GOOD, ("contract_unit_price", "HAT-02", "305.00", "contract:C-77/A3#chunk:2")]
    assert check(box, proposal(both)) == ["tie_prices_differ:HAT-02"]
    # abstaining on that conflict, citing both, passes
    decided = decide(
        box.exception.exception_id,
        Observations.from_results(
            [
                (
                    "get_exception",
                    box.call("get_exception", {"exception_id": box.exception.exception_id}),
                ),
                ("get_invoice", box.call("get_invoice", {"invoice_id": "inv-001"})),
                ("get_purchase_order", box.call("get_purchase_order", {"po_number": "PO-1042"})),
                ("search_contracts", box.call("search_contracts", {"query": "HAT-02", "k": 5})),
            ]
        ),
    )
    assert decided.label == "abstain" and decided.abstain_reason == "conflicting_evidence"
    assert check(box, decided) == []


def test_a_conflict_abstention_needs_a_citation() -> None:
    box = investigated()
    bare = proposal([], label="abstain", reason="conflicting_evidence")
    assert check(box, bare) == ["missing_claim:conflict_support"]
    # §7: citations are optional for missing evidence; support is recorded, not enforced
    assert check(box, proposal([], label="abstain", reason="missing_evidence")) == []


def test_structural_validity_is_not_correctness() -> None:
    """A chunk stating 315 (old) and 298 (new) passes the check for a wrong claim of 315."""
    from ledgerlens.investigation.evidence import Citable

    box = investigated()
    box.ledger.add(
        Citable(
            "contract:C-77/A2#chunk:9",
            "contract_chunk",
            "konkan",
            text="HAT-02 previously cost INR 315.00; the revised price is INR 298.00.",
            contract_id="C-77",
            version="A2",
        )
    )
    claims = list(GOOD)
    claims[3] = ("contract_unit_price", "HAT-02", "315.00", "contract:C-77/A2#chunk:9")
    assert check(box, proposal(claims)) == []


@pytest.mark.parametrize(
    ("first", "second", "total", "failure"),
    [
        ("invoice:now", "invoice:old", "invoice:old", None),
        ("invoice:now", "similar:old", "invoice:now", None),
        ("invoice:old", "similar:old", "invoice:old", "missing_claim:invoice_number:subject"),
        ("invoice:now", "invoice:now", "invoice:now", "missing_claim:invoice_number:candidate"),
        ("invoice:now", "invoice:other", "invoice:now", "missing_claim:invoice_number:candidate"),
        ("invoice:now", "similar:old", "invoice:other", "missing_claim:total"),
        (
            "invoice:now",
            "invoice:unseen",
            "invoice:now",
            "unknown_evidence:invoice_number@invoice:unseen",
        ),
    ],
)
def test_duplicate_evidence_identifies_the_pair(
    first: str, second: str, total: str, failure: str | None
) -> None:
    exc = ExceptionCase(
        "EX-now",
        "potential_duplicate",
        "now",
        "acme",
        "P-1",
        {"candidates": [{"invoice_id": "old"}, {"invoice_id": "unseen"}]},
    )
    ledger = EvidenceLedger()
    fields = {"invoice_number": "ref42", "total": "80"}
    for uid in ("now", "old", "other"):
        ledger.add(Citable(f"invoice:{uid}", "invoice", "acme", fields))
    ledger.add(Citable("similar:old", "similar_invoice", "acme", fields))
    p = proposal(
        [
            ("invoice_number", None, "REF42", first),
            ("invoice_number", None, "REF42", second),
            ("total", None, "80.00", total),
        ],
        label="reject_duplicate",
        exception_id=exc.exception_id,
    )
    result = validate(p, exc, ledger)
    if failure is None:
        assert result.passed, result.failures
    else:
        assert not result.passed and failure in result.failures
