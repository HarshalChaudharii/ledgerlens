"""investigate-v3 (now v3.1): the citation-value contract (GPT review of 8af85f4).

The one live gpt-6-luna run (investigate-v2) wrote contract prices as "INR 298.00 per piece",
"298.00 per piece" or "INR 298.00 per piece (A2)", and one empty receipt as "none". The
validator correctly refused all of them: it is not loosened. investigate-v3 asks for canonical
values instead. These tests replay the saved live proposals offline, against the same records
rebuilt from the frozen dataset. The saved run itself is never rewritten.
"""

import json
import re
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation import investigation_eval as ev
from ledgerlens.investigation.prompts import PROMPT_VERSION, SYSTEM_PROMPT
from ledgerlens.investigation.runner import exceptions_for
from ledgerlens.investigation.schema import Proposal
from ledgerlens.investigation.search import ChunkHit, ListSearch
from ledgerlens.investigation.tools import Toolbox
from ledgerlens.investigation.validator import validate
from ledgerlens.retrieval.chunking import chunk_contract
from tests.synthetic.test_investigations import DATASET

LIVE = ev.EVALUATIONS_DIR / "results/2026-12-18-m5-investigation-live-luna-dev"
CONTRACT_ID = re.compile(r"^contract:(C-\d+)/(\w+)#chunk:(\d+)$")
# the exact non-canonical shapes the live run produced: test-side only, never production parsing
OBSERVED_PRICE = re.compile(r"^(?:INR )?(\d+\.\d{2}) per piece(?: \((?:A\d|base)\))?$")
LOOKUPS = {
    "price_discrepancy": ["get_invoice", "get_purchase_order"],
    "quantity_discrepancy": ["get_invoice", "get_purchase_order", "get_goods_receipts"],
    "missing_authorization": ["get_po_authorizations"],
}


def _live() -> list[dict[str, Any]]:
    path = Path(LIVE / "predictions.jsonl")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _gold() -> dict[tuple[str, str], str]:
    results = json.loads((LIVE / "results.json").read_text(encoding="utf-8"))
    return {(i["case"], i["scenario"]): i["gold"] for i in results["items"]["B"] if "gold" in i}


def _replay(prediction: dict[str, Any], proposal: dict[str, Any]) -> Any:
    """Rebuild the records the proposal cites, with the run's own tools, and validate it."""
    manifest = ev.verify(DATASET)
    cases, records = ev.load_runtime(DATASET, manifest)
    (case,) = [c for c in cases if c.document_id == prediction["case"]]
    (exc,) = [e for e in exceptions_for(case) if e.scenario == prediction["scenario"]]
    cited = {
        (m[1], m[2], int(m[3]))
        for c in proposal["claims"]
        if (m := CONTRACT_ID.match(c["evidence_id"]))
    }
    chunks = [
        ChunkHit(r.contract_id, r.version, c.clause, c.text)
        for r in records
        for c in chunk_contract(r.text)
        if (r.contract_id, r.version, c.clause) in cited
    ]
    box = Toolbox(case, exc, ListSearch(chunks), "hybrid")
    box.call("get_exception", {"exception_id": exc.exception_id})
    for name in LOOKUPS[exc.scenario]:
        if name == "get_invoice":
            box.call(name, {"invoice_id": case.document_id})
        else:
            box.call(name, {"po_number": exc.po_number})
    if chunks:
        box.call("search_contracts", {"query": "unit price", "k": 5})
    return validate(Proposal.model_validate_json(json.dumps(proposal)), box.exception, box.ledger)


def _canonical_prices(proposal: dict[str, Any]) -> dict[str, Any]:
    claims = []
    for claim in proposal["claims"]:
        if claim["field"] == "contract_unit_price" and (m := OBSERVED_PRICE.match(claim["value"])):
            claim = {**claim, "value": m[1]}
        claims.append(claim)
    return {**proposal, "claims": claims}


def _downgraded() -> list[dict[str, Any]]:
    return [
        p
        for p in _live()
        if p["config"] in ("B", "C") and not p["superseded"] and p["validator_failures"]
    ]


def test_the_prompt_states_the_canonical_value_contract() -> None:
    assert PROMPT_VERSION == "investigate-v3.1"
    for rule in (
        'a clause stating "INR 1,234.50 per unit (rev. 2)" is claimed as "1234.50"',
        "no currency symbol or code, no grouping separators, no unit or per-item wording "
        "and no version or amendment annotation",
        'a quantity is a bare number ("12")',
        'An empty goods-receipt record has net_received "0"',
        'an empty authorization record has authorization "none"',
        "every claim cites an evidence_id exactly as a tool returned it",
        "null for every other claim (PO dates, totals, invoice numbers, authorization records)",
        "never in a claim value",
    ):
        assert rule in SYSTEM_PROMPT
    # v3.1: the example is neutral, not a development-set answer
    assert "298.00" not in SYSTEM_PROMPT and '"400"' not in SYSTEM_PROMPT


def test_every_observed_live_value_shape_is_still_refused() -> None:
    """validator-v2 is unchanged: none of the live non-canonical values passes."""
    downgraded = _downgraded()
    assert len(downgraded) == 14  # B 6 + C 8 in the reported run
    refused = {
        c["value"]
        for p in downgraded
        for c in p["claim_checks"]
        if any(f.startswith("value_not_found") for f in c["failures"])
    }
    assert refused == {
        "INR 298.00 per piece",
        "INR 305.00 per piece",
        "298.00 per piece",
        "315.00 per piece",
        "INR 298.00 per piece (A2)",
        "INR 305.00 per piece (A3)",
        "none",
    }
    for p in downgraded:
        assert not _replay(p, p["raw_proposal"]).passed  # the replay reproduces the refusal


def test_canonical_prices_clear_13_of_the_14_downgrades_and_inv010_stays_refused() -> None:
    gold = _gold()
    outcomes = {}
    for p in _downgraded():
        check = _replay(p, _canonical_prices(p["raw_proposal"]))
        outcomes[(p["config"], p["case"])] = check.passed
        if check.passed:
            assert p["raw_label"] == gold[(p["case"], p["scenario"])]
            if p["raw_label"] == "abstain":
                assert check.abstain_support is not None and check.abstain_support["supported"]
    assert sum(outcomes.values()) == 13
    assert [k for k, ok in outcomes.items() if not ok] == [("C", "inv-010")]


def test_an_empty_receipt_is_cited_as_zero() -> None:
    (p,) = [x for x in _live() if (x["config"], x["case"]) == ("C", "inv-010")]
    proposal = p["raw_proposal"]
    assert not _replay(p, proposal).passed  # "none" is not what the #empty record states
    fixed = {
        **proposal,
        "claims": [
            {**c, "value": "0"} if c["field"] == "net_received" else c for c in proposal["claims"]
        ],
    }
    check = _replay(p, fixed)
    assert check.passed, check.failures


@pytest.mark.parametrize(("value", "ok"), [("none", True), ("0", False), ("None.", False)])
def test_an_empty_authorization_is_cited_as_none(value: str, ok: bool) -> None:
    (p,) = [x for x in _live() if (x["config"], x["case"]) == ("C", "inv-012")]
    proposal = p["raw_proposal"]
    claims = [
        {**c, "value": value} if c["field"] == "authorization" else c for c in proposal["claims"]
    ]
    assert _replay(p, {**proposal, "claims": claims}).passed is ok


@pytest.mark.parametrize(
    ("change", "failure"),
    [
        ("wrong_amount", "value_not_found:contract_unit_price@contract:C-77/A2#chunk:2"),
        ("wrong_item", "item_not_found:contract_unit_price@contract:C-77/A2#chunk:2"),
        ("wrong_version", "missing_version_citation:HAT-02:A2"),
        ("unsupported", "missing_claim:contract_unit_price:HAT-02"),
    ],
)
def test_canonical_values_do_not_admit_wrong_evidence(change: str, failure: str) -> None:
    (p,) = [x for x in _live() if (x["config"], x["case"]) == ("B", "inv-001")]
    proposal = _canonical_prices(p["raw_proposal"])
    assert _replay(p, proposal).passed  # the canonical answer itself passes
    claims = []
    for c in proposal["claims"]:
        if c["field"] == "contract_unit_price":
            if change == "wrong_amount":
                c = {**c, "value": "315.00"}  # the invoice price, not the clause's
            elif change == "wrong_item":
                c = {**c, "item_code": "GLV-01"}
            elif change == "wrong_version":
                c = {**c, "evidence_id": "contract:C-77/base#chunk:2", "value": "300.00"}
            else:
                continue  # dropped: the required contract claim is missing
        claims.append(c)
    check = _replay(p, {**proposal, "claims": claims})
    assert not check.passed and failure in check.failures, check.failures
