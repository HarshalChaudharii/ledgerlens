"""Series-level spending ledger: the limit is checked per call and survives restarts."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from ledgerlens.evaluation.series_budget import LedgerError, SeriesLedger, SeriesLimitExceeded

D = Decimal


def test_reserve_checks_confirmed_plus_unconfirmed_plus_next_estimate(tmp_path: Path) -> None:
    ledger = SeriesLedger.open(tmp_path / "ledger.jsonl", D("1.00"), new_series=True)
    ledger.reserve("r1/doc-1", D("0.40"))
    ledger.settle("r1/doc-1", D("0.30"), "actual")
    ledger.reserve("r1/doc-2", D("0.40"))
    ledger.settle("r1/doc-2", D("0.40"), "estimated_upper_bound")  # unknown billing
    assert (ledger.confirmed_usd, ledger.unconfirmed_usd) == (D("0.30"), D("0.40"))
    ledger.reserve("r1/doc-3", D("0.30"))  # 0.30 + 0.40 + 0.30 = 1.00: allowed (not above)
    ledger.settle("r1/doc-3", D("0.20"), "actual")
    with pytest.raises(SeriesLimitExceeded):
        ledger.reserve("r1/doc-4", D("0.11"))  # 0.90 + 0.11 > 1.00
    assert "r1/doc-4" not in (tmp_path / "ledger.jsonl").read_text("utf-8")  # nothing recorded
    ledger.reserve("r1/doc-4", D("0.10"))


def test_actual_cost_above_the_estimate_is_caught_after_the_call(tmp_path: Path) -> None:
    ledger = SeriesLedger.open(tmp_path / "ledger.jsonl", D("0.10"), new_series=True)
    ledger.reserve("r/a", D("0.05"))
    assert not ledger.exceeded()
    ledger.settle("r/a", D("0.12"), "actual")
    assert ledger.exceeded()


def test_restart_restores_spending_without_double_counting(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = SeriesLedger.open(path, D("1.00"), new_series=True)
    ledger.reserve("r/a", D("0.20"))
    ledger.settle("r/a", D("0.05"), "actual")
    ledger.reserve("r/b", D("0.20"))
    ledger.settle("r/b", D("0"), "none")  # known not billed
    ledger.reserve("r/c", D("0.25"))  # the process dies during this call

    again = SeriesLedger.open(path, D("1.00"))
    assert again.confirmed_usd == D("0.05")
    assert again.unconfirmed_usd == D("0.25")  # the unsettled call stays charged at its estimate
    assert again.unsettled == ("r/c",)
    assert again.calls == 3
    with pytest.raises(LedgerError, match="never repeated"):
        again.reserve("r/a", D("0.01"))  # a call is never made twice
    again.settle("r/c", D("0.07"), "actual")  # a late settlement replaces the estimate
    assert SeriesLedger.open(path, D("1.00")).total_usd == D("0.12")


def test_settlement_rules(tmp_path: Path) -> None:
    ledger = SeriesLedger.open(tmp_path / "ledger.jsonl", D("1.00"), new_series=True)
    with pytest.raises(LedgerError):
        ledger.settle("r/never", D("0.01"), "actual")
    ledger.reserve("r/a", D("0.01"))
    with pytest.raises(LedgerError, match="cost basis"):
        ledger.settle("r/a", D("0.01"), "guessed")
    ledger.settle("r/a", D("0.01"), "actual")
    with pytest.raises(LedgerError):
        ledger.settle("r/a", D("0.01"), "actual")


def test_a_ledger_for_another_limit_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    SeriesLedger.open(path, D("1.00"), new_series=True)
    with pytest.raises(LedgerError, match="different series limit"):
        SeriesLedger.open(path, D("2.00"))


@pytest.mark.parametrize(
    "line",
    [
        '{"event": "settle", "call_id": "r/x", "cost_usd": "0.01", "cost_basis": "actual"}',
        '{"event": "reserve", "call_id": "r/a", "estimate_usd": "0.01"}',  # reserved twice
        '{"event": "refund", "call_id": "r/a"}',
        '{"event": "reserve", "call_id": "r/b", "estim',  # cut short
    ],
)
def test_an_inconsistent_ledger_is_refused(tmp_path: Path, line: str) -> None:
    path = tmp_path / "ledger.jsonl"
    SeriesLedger.open(path, D("1.00"), new_series=True).reserve("r/a", D("0.01"))
    with path.open("a", encoding="utf-8") as handle:
        handle.write(line + "\n")
    with pytest.raises(LedgerError):
        SeriesLedger.open(path, D("1.00"))


def test_every_entry_is_a_timestamped_json_line(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = SeriesLedger.open(path, D("1.00"), new_series=True)
    ledger.reserve("r/a", D("0.02"))
    ledger.settle("r/a", D("0.01"), "actual")
    entries = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
    assert [e["event"] for e in entries] == ["series", "reserve", "settle"]
    assert all("at" in e for e in entries)
    assert ledger.summary()["total_usd"] == "0.01"


# --- fail closed (GPT review of 5d4a6f2) ----------------------------------------------------


def test_an_existing_empty_ledger_is_refused_not_reset(tmp_path: Path) -> None:
    path = tmp_path / "ledger.jsonl"
    ledger = SeriesLedger.open(path, D("1.00"), new_series=True)
    ledger.reserve("r/a", D("0.10"))
    ledger.settle("r/a", D("0.10"), "actual")
    path.write_bytes(b"")  # e.g. truncated by accident
    with pytest.raises(LedgerError, match="empty"):
        SeriesLedger.open(path, D("1.00"))
    with pytest.raises(LedgerError, match="empty"):
        SeriesLedger.open(path, D("1.00"), new_series=True)  # even when told it is new


def test_a_missing_ledger_is_created_only_for_a_new_series(tmp_path: Path) -> None:
    with pytest.raises(LedgerError, match="missing"):
        SeriesLedger.open(tmp_path / "ledger.jsonl", D("1.00"))
    assert not (tmp_path / "ledger.jsonl").exists()


@pytest.mark.parametrize(
    "first_line",
    [
        '{"event": "reserve", "call_id": "r/a", "estimate_usd": "0.01"}',
        '{"event": "series"}',
        "not json",
    ],
)
def test_a_ledger_without_a_valid_series_event_is_refused(tmp_path: Path, first_line: str) -> None:
    path = tmp_path / "ledger.jsonl"
    path.write_text(first_line + "\n", encoding="utf-8")
    with pytest.raises(LedgerError):
        SeriesLedger.open(path, D("1.00"))
