"""Harness support for M2 step 7: raw-amount parsing, invoice order, and the series ledger."""

from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from ledgerlens.evaluation.budget import Budget, Price, PricingTable
from ledgerlens.evaluation.compare import Run, parsed
from ledgerlens.evaluation.harness import (
    Prediction,
    PredictionRun,
    load_dataset,
    normalisation_rows,
    parse_output,
    predict,
)
from ledgerlens.evaluation.providers import ReplayProvider, Usage
from ledgerlens.evaluation.series_budget import SeriesLedger
from ledgerlens.synthetic.dataset import write_dataset


def _raw(**overrides: Any) -> dict[str, Any]:
    data: dict[str, Any] = {
        "invoice_number": "INV-1",
        "invoice_date": "2026-03-12",
        "supplier_name": "Acme Tools",
        "po_ref": "PO-1",
        "lines": [
            {
                "item_code": "A1",
                "description": "Hex bolt",
                "qty": 1000,
                "unit_price": "1,150.00",
                "tax_rate": "0.18",
                "line_net": "11,50,000.00",
            }
        ],
        "subtotal": "Rs. 1,150,000.00",
        "tax_total": "2,07,000.00",
        "total": "INR 13,57,000",
    }
    return {**data, **overrides}


def test_raw_mode_normalises_before_the_schema() -> None:
    invoice = parse_output(_raw(), None, "raw")
    assert invoice is not None
    assert invoice.total == Decimal("1357000.00")
    assert invoice.lines[0].line_net == Decimal("1150000.00")


def test_pipeline_a_never_normalises() -> None:
    assert parse_output(_raw(), None, "normalised") is None  # commas fail the strict schema


def test_any_rejected_amount_is_a_schema_failure() -> None:
    assert parse_output(_raw(tax_total="2,0700.00"), None, "raw") is None
    assert parse_output(_raw(), "ProviderError('x')", "raw") is None


def _dataset(tmp_path: Path) -> Any:
    write_dataset(tmp_path / "ds" / "v0", seed=3, count=3)
    return load_dataset(tmp_path / "ds" / "v0")


def test_predict_follows_the_given_order_and_stamps_each_call(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path)
    responses = {d.sha256: {"doc": d.doc_id} for d in dataset.documents}
    provider = ReplayProvider(responses)
    pricing = PricingTable("t", {"replay": Price(Decimal("0"), Decimal("0"))})
    order = ["doc-0003", "doc-0001", "doc-0002"]
    run = predict(dataset, provider, pricing, Budget(Decimal("1")), order=order)
    assert [p.doc_id for p in run.predictions] == order
    assert all(p.started_at for p in run.predictions)
    with pytest.raises(ValueError, match="exactly once"):
        predict(dataset, provider, pricing, Budget(Decimal("1")), order=["doc-0001"] * 3)


def test_predict_reserves_and_settles_every_call_in_the_series_ledger(tmp_path: Path) -> None:
    dataset = _dataset(tmp_path)
    responses: dict[str, Any] = {d.sha256: {} for d in dataset.documents}
    provider = ReplayProvider(responses, usage_per_call=Usage(1_000_000, 0))
    pricing = PricingTable("t", {"replay": Price(Decimal("0.10"), Decimal("0"))})
    ledger = SeriesLedger.open(tmp_path / "ledger.jsonl", Decimal("0.25"), new_series=True)
    run = predict(dataset, provider, pricing, Budget(Decimal("1")), ledger=ledger, run_id="r1")
    # Each call costs 0.10: two fit under 0.25, the third would not, so it is never made.
    assert len(run.predictions) == 2
    assert run.status == "aborted_budget" and run.series_limit_reached
    assert ledger.calls == 2 and ledger.total_usd == Decimal("0.200000")
    assert ledger.unsettled == ()


def test_normalisation_trace_rows() -> None:
    run = PredictionRun(
        predictions=[
            Prediction("doc-1", _raw(total="12O0"), None, None, 0.1, Usage(), Decimal(0), "none"),
            Prediction("doc-2", None, "error", None, 0.1, Usage(), Decimal(0), "none"),
        ]
    )
    rows = normalisation_rows(run, "raw")
    assert {r["doc_id"] for r in rows} == {"doc-1"}  # a failed call has nothing to normalise
    rejected = [r for r in rows if r["status"] == "rejected"]
    assert rejected == [
        {
            "doc_id": "doc-1",
            "field": "total",
            "original": "12O0",
            "normalised": None,
            "status": "rejected",
            "reason": "invalid_characters",
        }
    ]
    assert normalisation_rows(run, "normalised") == []


def test_compare_parses_a_raw_run_exactly_as_the_harness() -> None:
    def run(prompt_version: str) -> Run:
        return Run(
            label=prompt_version,
            manifest={"prompt_version": prompt_version},
            metrics={},
            predictions={"doc-1": {"doc_id": "doc-1", "raw": _raw(), "error": None}},
            scores={},
        )

    assert parsed(run("openai-extract-raw-v1"), "doc-1") is not None
    assert parsed(run("openai-extract-v1"), "doc-1") is None
