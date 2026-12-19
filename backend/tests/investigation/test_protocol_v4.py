"""The m5-v4 protocol (GPT's review of 3ff5701): investigate-v4, rules-v2, validator-v4.

Synthetic, general fixtures only. The historical m5-v3 behaviour stays the default and is
asserted beside each new rule, so the published runs remain reproducible.
"""

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation import investigation_eval as ev
from ledgerlens.investigation.decision import RULES_V2, Observations, decide
from ledgerlens.investigation.evidence import Citable, EvidenceLedger
from ledgerlens.investigation.prompts import (
    PROMPT_V4,
    PROMPT_VERSION,
    PROMPTS,
    SYSTEM_PROMPT,
    AgentRequest,
)
from ledgerlens.investigation.protocol import CURRENT, HISTORICAL, PROTOCOLS, protocol
from ledgerlens.investigation.providers import MockAgentProvider
from ledgerlens.investigation.runner import Limits, exceptions_for, investigate_case
from ledgerlens.investigation.schema import Claim, ExceptionCase, Proposal
from ledgerlens.investigation.search import ListSearch
from ledgerlens.investigation.tools import Toolbox
from ledgerlens.investigation.validator import VALIDATOR_V4, VALIDATOR_VERSION, validate
from ledgerlens.matching.records import GoodsReceipt, GrnLine, PriorInvoice
from tests.investigation.helpers import KONKAN, case, invoice
from tests.investigation.test_validator import proposal

CONFIGS = Path(__file__).resolve().parents[3] / "evaluations" / "configs"
V31_PROMPT_SHA256 = "360fc718f434f7c2f967fdb78d1fb696ea76221091c2224c4f9471c18267a0e9"


# --- the protocol and the historical default -------------------------------------------------


def test_the_protocols_version_each_component_separately() -> None:
    assert PROTOCOLS["m5-v3"] == HISTORICAL
    assert (HISTORICAL.prompt, HISTORICAL.rules, HISTORICAL.validator, HISTORICAL.scoring) == (
        "investigate-v3.1",
        "rules-v1",
        "validator-v3",
        "scoring-v1",
    )
    assert (CURRENT.prompt, CURRENT.rules, CURRENT.validator, CURRENT.scoring) == (
        "investigate-v4",
        "rules-v2",
        "validator-v4",
        "scoring-v2",
    )
    with pytest.raises(ValueError, match="unknown investigation protocol"):
        protocol("m5-v9")


@pytest.mark.parametrize(
    "name",
    [
        "m5-investigation-mock.toml",
        "m5-investigation-live.toml",
        "m5-investigation-preliminary.toml",
    ],
)
def test_historical_configs_keep_the_published_protocol(name: str) -> None:
    assert ev.load_config(CONFIGS / name).protocol == HISTORICAL


def test_historical_requests_are_unchanged_and_v4_offers_the_comparison_fields() -> None:
    assert PROMPTS[PROMPT_VERSION] == SYSTEM_PROMPT
    assert hashlib.sha256(SYSTEM_PROMPT.encode()).hexdigest() == V31_PROMPT_SHA256
    message = ({"role": "user", "content": "x"},)
    old = json.loads(AgentRequest(message, (), 100).canonical())
    new = json.loads(AgentRequest(message, (), 100, PROMPT_V4).canonical())
    old_fields = old["schema"]["properties"]["claims"]["items"]["properties"]["field"]["enum"]
    new_fields = new["schema"]["properties"]["claims"]["items"]["properties"]["field"]["enum"]
    assert "same_po" not in old_fields and "same_lines" not in old_fields
    assert new_fields == [*old_fields, "same_po", "same_lines"]


def test_the_v4_prompt_states_the_shared_instructions() -> None:
    text = " ".join(PROMPTS[PROMPT_V4].replace(" \\\n", " ").split())
    for phrase in (
        "apply the first row that matches",
        "the same normalised number and the same total: reject_duplicate, whatever the PO",
        "never request an invoice of another PO",
        "claimed as its bare approved amount",
        "the condition that fails",
        "po_qty from the PO line",
        "exception:<id>#item:<code>",
        "net_received for every receipt line of the item",
        "qty_rejected for every receipt line that rejected goods",
        "invoice_number and total for both invoices",
        "same_po and same_lines",
    ):
        assert phrase in text, phrase


# --- quantity: the receipts behind the explanation (validator-v4) ---------------------------


def _two_receipts(rejected: tuple[int, int] = (3, 0), second: int = 12) -> Any:
    """60 ordered and billed; two receipts of 48 and ``second``, with the given rejections."""
    receipts = (
        GoodsReceipt("GRN-A", "PO-1042", date(2026, 3, 15), (GrnLine("HAT-02", 48, rejected[0]),)),
        GoodsReceipt(
            "GRN-B", "PO-1042", date(2026, 3, 20), (GrnLine("HAT-02", second, rejected[1]),)
        ),
    )
    return case(qty=60, invoice_price="298.00", receipts=receipts)


def _ledger(case_: Any) -> Toolbox:
    (exc,) = exceptions_for(case_)
    assert exc.scenario == "quantity_discrepancy"
    box = Toolbox(case_, exc, ListSearch([]), "hybrid")
    for name, args in [
        ("get_exception", {"exception_id": exc.exception_id}),
        ("get_invoice", {"invoice_id": "inv-001"}),
        ("get_purchase_order", {"po_number": "PO-1042"}),
        ("get_goods_receipts", {"po_number": "PO-1042"}),
    ]:
        box.call(name, args)
    return box


def _without(p: Proposal, drop: tuple[str, str]) -> Proposal:
    claims = [c for c in p.claims if (c.field, c.evidence_id) != drop]
    return p.model_copy(update={"claims": tuple(claims)})


def _with(p: Proposal, claim: Claim) -> Proposal:
    return p.model_copy(update={"claims": (*p.claims, claim)})


def test_the_rules_credit_note_over_two_receipts_passes_v4() -> None:
    (rec,) = investigate_case(
        "A",
        _two_receipts(),
        search=ListSearch([]),
        provider=None,
        limits=Limits(),
        protocol=CURRENT,
    )
    assert rec.final_label == "hold_for_credit_note" and rec.validator_failures == []
    assert rec.validator_version == VALIDATOR_V4
    cited = {(c["field"], c["evidence_id"]) for c in rec.claim_checks}
    assert {("net_received", "grn:GRN-A#line:1"), ("net_received", "grn:GRN-B#line:1")} <= cited
    assert ("qty_rejected", "grn:GRN-A#line:1") in cited


def _credit_note(box: Toolbox) -> Proposal:
    return decide(box.exception.exception_id, Observations.from_results(box.results), RULES_V2)


def test_a_zero_rejection_cannot_stand_in_for_the_rejected_units() -> None:
    box = _ledger(_two_receipts())
    zero = Claim(
        field="qty_rejected", item_code="HAT-02", value="0", evidence_id="grn:GRN-B#line:1"
    )
    p = _with(_without(_credit_note(box), ("qty_rejected", "grn:GRN-A#line:1")), zero)
    assert validate(p, box.exception, box.ledger).passed  # the validator-v3 gap
    failures = validate(p, box.exception, box.ledger, VALIDATOR_V4).failures
    assert failures == ["missing_claim:qty_rejected:HAT-02:grn:GRN-A#line:1"]


def test_a_true_zero_on_another_line_is_still_allowed() -> None:
    box = _ledger(_two_receipts())
    zero = Claim(
        field="qty_rejected", item_code="HAT-02", value="0", evidence_id="grn:GRN-B#line:1"
    )
    assert validate(_with(_credit_note(box), zero), box.exception, box.ledger, VALIDATOR_V4).passed


def test_every_receipt_line_is_cited() -> None:
    box = _ledger(_two_receipts())
    p = _without(_credit_note(box), ("net_received", "grn:GRN-B#line:1"))
    assert validate(p, box.exception, box.ledger).passed  # the validator-v3 gap
    failures = validate(p, box.exception, box.ledger, VALIDATOR_V4).failures
    assert failures == ["missing_claim:net_received:HAT-02:grn:GRN-B#line:1"]


def test_a_credit_note_needs_a_receipt_that_rejected_goods() -> None:
    box = _ledger(_two_receipts(rejected=(0, 0), second=10))  # 58 received of 60
    p = _credit_note(box)
    assert p.label == "hold_pending_receipt"
    credit = p.model_copy(update={"label": "hold_for_credit_note"})
    failures = validate(credit, box.exception, box.ledger, VALIDATOR_V4).failures
    assert failures == ["missing_claim:qty_rejected:HAT-02", "missing_rejection_evidence:HAT-02"]


def test_the_empty_receipt_path_still_passes() -> None:
    (rec,) = investigate_case(
        "A",
        case(qty=60, invoice_price="298.00", receipts=()),
        search=ListSearch([]),
        provider=None,
        limits=Limits(),
        protocol=CURRENT,
    )
    assert rec.final_label == "hold_pending_receipt" and rec.validator_failures == []
    assert any(c["evidence_id"] == "grn:PO-1042#empty" for c in rec.claim_checks)


# --- duplicates: the evidence that decides (rules-v2, validator-v4) -------------------------


def _duplicate(same_number: bool, subject_period: str, prior_period: str, /, **same: bool) -> Any:
    """An exception, a ledger and the rules' observations for one M3 candidate."""
    facts = {"same_po": True, "same_lines": True, **same}
    number = "INV-7" if same_number else "INV-9"
    exc = ExceptionCase(
        "EX-now-dup",
        "potential_duplicate",
        "now",
        "acme",
        "P-1",
        {"candidates": [{"invoice_id": "old", "same_number": same_number}]},
    )
    ledger = EvidenceLedger()
    ledger.add(
        Citable(
            "invoice:now",
            "invoice",
            "acme",
            {"invoice_number": "inv-7", "total": "80", "service_period": subject_period},
        )
    )
    ledger.add(
        Citable(
            "similar:old",
            "similar_invoice",
            "acme",
            {
                "invoice_number": number.lower(),
                "total": "80",
                "service_period": prior_period,
                "same_po": str(facts["same_po"]).lower(),
                "same_lines": str(facts["same_lines"]).lower(),
            },
        )
    )
    obs = Observations(
        exception={"exception_id": exc.exception_id, "scenario": exc.scenario, "invoice_id": "now"},
        invoices={
            "now": {
                "evidence_id": "invoice:now",
                "invoice_number": "INV-7",
                "total": "80.00",
                "service_period": subject_period,
            }
        },
        similar={
            "candidates": [
                {
                    "evidence_id": "similar:old",
                    "invoice_number": number,
                    "total": "80.00",
                    "service_period": prior_period,
                    "same_number": same_number,
                    "same_total": True,
                    "same_service_period": subject_period == prior_period,
                    **facts,
                }
            ]
        },
    )
    return exc, ledger, obs


@pytest.mark.parametrize(
    ("same_number", "periods", "same", "label", "why"),
    [
        (True, ("2026-04", "2026-04"), {"same_po": False}, "reject_duplicate", "same number"),
        (False, ("2026-04", "2026-04"), {}, "reject_duplicate", "another number but the same PO"),
        (False, ("2026-05", "2026-04"), {}, "approve", "a different service period"),
        (False, ("2026-04", "2026-04"), {"same_lines": False}, "approve", "different lines"),
    ],
)
def test_each_duplicate_row_states_and_cites_what_decided_it(
    same_number: bool, periods: tuple[str, str], same: dict[str, bool], label: str, why: str
) -> None:
    exc, ledger, obs = _duplicate(same_number, *periods, **same)
    v2 = decide(exc.exception_id, obs, RULES_V2)
    assert v2.label == label and why in v2.rationale
    assert validate(v2, exc, ledger, VALIDATOR_V4).passed, validate(v2, exc, ledger, VALIDATOR_V4)
    v1 = decide(exc.exception_id, obs)
    assert v1.label == label  # same labels; rules-v1 kept its single explanation
    if not same_number and label == "reject_duplicate":
        assert "same number" in v1.rationale  # the false explanation rules-v2 corrects
        assert not validate(v1, exc, ledger, VALIDATOR_V4).passed


def _claims(*rows: tuple[str, str, str]) -> list[tuple[str, str | None, str, str]]:
    return [(f, None, v, e) for f, v, e in rows]


NUMBERS_AND_TOTALS = _claims(
    ("invoice_number", "INV-7", "invoice:now"),
    ("total", "80.00", "invoice:now"),
    ("invoice_number", "INV-9", "similar:old"),
    ("total", "80.00", "similar:old"),
)
PERIODS = _claims(
    ("service_period", "2026-05", "invoice:now"), ("service_period", "2026-04", "similar:old")
)


def _check(claims: list[Any], label: str, exc: ExceptionCase, ledger: EvidenceLedger) -> Any:
    p = proposal(claims, label=label, exception_id=exc.exception_id)
    return validate(p, exc, ledger), validate(p, exc, ledger, VALIDATOR_V4)


def test_an_approval_without_its_distinguishing_evidence_fails_v4() -> None:
    exc, ledger, _ = _duplicate(False, "2026-05", "2026-04")
    v3, v4 = _check(NUMBERS_AND_TOTALS, "approve", exc, ledger)
    assert v3.passed  # the validator-v3 gap: both periods removed still passed
    assert v4.failures == ["missing_claim:difference_evidence:old"]
    assert _check(NUMBERS_AND_TOTALS + PERIODS, "approve", exc, ledger)[1].passed


def test_an_approval_may_cite_the_comparison_record_instead() -> None:
    exc, ledger, _ = _duplicate(False, "2026-04", "2026-04", same_lines=False)
    lines = _claims(("same_lines", "false", "similar:old"))
    assert _check(NUMBERS_AND_TOTALS + lines, "approve", exc, ledger)[1].passed
    wrong = _claims(("same_lines", "true", "similar:old"))
    assert not _check(NUMBERS_AND_TOTALS + wrong, "approve", exc, ledger)[1].passed


def test_a_changed_number_rejection_needs_the_period_po_and_lines() -> None:
    exc, ledger, _ = _duplicate(False, "2026-04", "2026-04")
    v3, v4 = _check(NUMBERS_AND_TOTALS, "reject_duplicate", exc, ledger)
    assert v3.passed
    assert v4.failures == ["missing_claim:duplicate_evidence"]
    full = NUMBERS_AND_TOTALS + _claims(
        ("service_period", "2026-04", "invoice:now"),
        ("service_period", "2026-04", "similar:old"),
        ("same_po", "true", "similar:old"),
        ("same_lines", "true", "similar:old"),
    )
    assert _check(full, "reject_duplicate", exc, ledger)[1].passed


def test_the_same_number_rule_stays_simple_but_needs_both_totals() -> None:
    exc, ledger, _ = _duplicate(True, "2026-04", "2026-04", same_po=False)
    same = [(f, i, "INV-7" if f == "invoice_number" else v, e) for f, i, v, e in NUMBERS_AND_TOTALS]
    assert _check(same, "reject_duplicate", exc, ledger)[1].passed
    one_total = [c for c in same if c[3] != "invoice:now" or c[0] != "total"]
    v3, v4 = _check(one_total, "reject_duplicate", exc, ledger)
    assert v3.passed and v4.failures == ["missing_claim:total:subject"]


def test_validator_versions_are_closed() -> None:
    exc, ledger, obs = _duplicate(True, "2026-04", "2026-04")
    with pytest.raises(ValueError, match="unknown validator version"):
        validate(decide(exc.exception_id, obs), exc, ledger, "validator-v9")
    assert VALIDATOR_VERSION == "validator-v3"


def test_the_mock_dev_run_agrees_across_protocols() -> None:
    """rules-v2 answers pass validator-v4 and keep every rules-v1 label on the dev set."""
    from tests.evaluation.test_investigation_eval import memory_index
    from tests.synthetic.test_investigations import DATASET

    manifest = ev.verify(DATASET)
    runs = {}
    for proto in (HISTORICAL, CURRENT):
        runs[proto.name], _, _ = ev.run_phase(
            DATASET,
            manifest,
            index=memory_index,
            provider=MockAgentProvider(),
            limits=Limits(),
            protocol=proto,
        )
    old, new = runs["m5-v3"], runs["m5-v4"]
    assert [p["final_label"] for p in new] == [p["final_label"] for p in old]
    assert all(p["validator_failures"] == [] for p in new if not p["superseded"])
    assert {p["validator_version"] for p in new if not p["superseded"]} == {VALIDATOR_V4}


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        (("EARLY-1", "EARLY-2"), "approve"),
        (("EARLY-1", "HH/26/0412"), "reject_duplicate"),
        (tuple(f"EARLY-{n}" for n in range(13)), "abstain"),
    ],
)
def test_duplicate_approval_accounts_for_every_prior(
    numbers: tuple[str, ...], expected: str
) -> None:
    priors = tuple(
        PriorInvoice(
            f"prior-{i}",
            KONKAN.id,
            invoice(
                [("HAT-02", 200, "298.00", "0.18")],
                number=number,
                on=date(2026, 3, 29),
                po_ref=f"OTHER-{i}",
            ),
            "approved",
            i,
        )
        for i, number in enumerate(numbers, start=1)
    )
    world = case(extra_priors=priors, invoice_price="298.00")
    result = investigate_case(
        "A", world, search=ListSearch([]), provider=None, limits=Limits(), protocol=CURRENT
    )[0]
    assert result.final_label == expected
    assert not result.validator_failures
    if expected == "approve":
        assert {c["evidence_id"] for c in result.claim_checks if c["field"] == "same_po"} == {
            "similar:prior-1",
            "similar:prior-2",
        }
