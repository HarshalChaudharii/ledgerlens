"""Series-level spending guard for a multi-run experiment (M2 step 7).

Each run already has its own cap (``Budget``). A series of runs also has one overall limit,
enforced per paid call by an append-only JSONL ledger that survives restarts:

    {"event": "series", "limit_usd": "1.00", "at": ...}                       first line only
    {"event": "reserve", "call_id": "<run>/<doc>", "estimate_usd": ..., "at": ...}  before a call
    {"event": "settle", "call_id": ..., "cost_usd": ..., "cost_basis": ..., "at": ...}  after it

Before each call: ``confirmed + unconfirmed + estimate_of_this_call <= limit``, or the call is
not made. After each call the total is checked again. *Confirmed* is cost from reported usage
(or a failure known not to be billed). *Unconfirmed* is every estimated charge: failures with an
unknown billing outcome, and reservations never settled (e.g. the process died mid-call), which
stay charged at their estimate. A call id can be reserved only once, so a restart can neither
count a call twice nor silently repeat it.

The ledger fails closed: an existing file that is empty, cut short or lacks its initial
``series`` event is refused, and a missing file is created only for a genuinely new series
(``new_series=True``); otherwise spending already made could silently reset to zero.

A ledger that parses can still be cut short at a line boundary (down to its header alone). The
ledger cannot detect that on its own; the series runner reconciles it against the run records
before any call (``series.reconcile``).

This is a local guard, not a provider-side ceiling: the provider bills what it bills, and one
call can still exceed its estimate. No database, queue or framework: one file, fsynced per line.
"""

import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any

CONFIRMED_BASES = frozenset({"actual", "none"})
UNCONFIRMED_BASES = frozenset({"estimated_upper_bound"})


class SeriesLimitExceeded(Exception):
    """A call would take the series past its limit (or already has)."""


class LedgerError(Exception):
    """The ledger file is inconsistent; nothing is trusted from it."""


@dataclass
class SeriesLedger:
    path: Path
    limit_usd: Decimal
    _reserved: dict[str, Decimal] = field(default_factory=dict)  # unsettled: call_id -> estimate
    _settled: dict[str, tuple[Decimal, str]] = field(default_factory=dict)

    @classmethod
    def open(cls, path: Path, limit_usd: Decimal, *, new_series: bool = False) -> "SeriesLedger":
        """Open a ledger, or create one only when ``new_series`` says nothing has run yet.
        An existing ledger must be non-empty, start with its series event and carry the
        same limit."""
        ledger = cls(path, limit_usd)
        if not path.exists():
            if not new_series:
                raise LedgerError(f"{path} is missing, but the series has already run")
            path.parent.mkdir(parents=True, exist_ok=True)
            ledger._append({"event": "series", "limit_usd": str(limit_usd)})
            return ledger
        lines = path.read_text(encoding="utf-8").splitlines()
        if not lines:
            raise LedgerError(f"{path} exists but is empty: spending would reset to zero")
        for number, line in enumerate(lines, start=1):
            try:
                entry = json.loads(line)
            except json.JSONDecodeError:  # e.g. a write cut short: a person must look
                raise LedgerError(f"{path}:{number}: not a JSON line") from None
            ledger._replay(number, entry)
        return ledger

    def _replay(self, number: int, entry: dict[str, Any]) -> None:
        event = entry.get("event")
        if number == 1:
            if event != "series" or "limit_usd" not in entry:
                raise LedgerError(f"{self.path}: does not start with a series event")
            if Decimal(entry["limit_usd"]) != self.limit_usd:
                raise LedgerError(f"{self.path}: written for a different series limit")
            return
        if event == "series":
            raise LedgerError(f"{self.path}:{number}: a second series event")
        call_id = entry.get("call_id")
        if not isinstance(call_id, str):
            raise LedgerError(f"{self.path}:{number}: no call id")
        if event == "reserve":
            if call_id in self._reserved or call_id in self._settled:
                raise LedgerError(f"{self.path}:{number}: {call_id} reserved twice")
            self._reserved[call_id] = Decimal(entry["estimate_usd"])
        elif event == "settle":
            if call_id not in self._reserved:
                raise LedgerError(f"{self.path}:{number}: {call_id} settled without reservation")
            basis = entry["cost_basis"]
            if basis not in CONFIRMED_BASES | UNCONFIRMED_BASES:
                raise LedgerError(f"{self.path}:{number}: unknown cost basis {basis!r}")
            del self._reserved[call_id]
            self._settled[call_id] = (Decimal(entry["cost_usd"]), basis)
        else:
            raise LedgerError(f"{self.path}:{number}: unknown event {event!r}")

    def _append(self, entry: dict[str, Any]) -> None:
        line = json.dumps({**entry, "at": datetime.now(UTC).isoformat()}, sort_keys=True) + "\n"
        with self.path.open("ab") as handle:
            handle.write(line.encode())
            handle.flush()
            os.fsync(handle.fileno())

    @property
    def confirmed_usd(self) -> Decimal:
        return sum(
            (c for c, basis in self._settled.values() if basis in CONFIRMED_BASES), Decimal("0")
        )

    @property
    def unconfirmed_usd(self) -> Decimal:
        settled = sum(
            (c for c, basis in self._settled.values() if basis in UNCONFIRMED_BASES),
            Decimal("0"),
        )
        return settled + sum(self._reserved.values(), Decimal("0"))

    @property
    def total_usd(self) -> Decimal:
        return self.confirmed_usd + self.unconfirmed_usd

    @property
    def calls(self) -> int:
        return len(self._settled) + len(self._reserved)

    @property
    def unsettled(self) -> tuple[str, ...]:
        return tuple(sorted(self._reserved))

    @property
    def settled(self) -> dict[str, tuple[Decimal, str]]:
        """Settled calls: call_id -> (cost, cost basis). A copy."""
        return dict(self._settled)

    @property
    def call_ids(self) -> frozenset[str]:
        """Every call the ledger knows of, settled or not."""
        return frozenset(self._settled) | frozenset(self._reserved)

    def reserve(self, call_id: str, estimate_usd: Decimal) -> None:
        """Record an intended call, or raise without recording if it could break the limit."""
        if call_id in self._reserved or call_id in self._settled:
            raise LedgerError(f"{call_id} was already called: calls are never repeated")
        projected = self.total_usd + estimate_usd
        if projected > self.limit_usd:
            raise SeriesLimitExceeded(
                f"series total {self.total_usd} USD + next call's estimate {estimate_usd} USD "
                f"exceeds the series limit of {self.limit_usd} USD"
            )
        self._append({"event": "reserve", "call_id": call_id, "estimate_usd": str(estimate_usd)})
        self._reserved[call_id] = estimate_usd

    def settle(self, call_id: str, cost_usd: Decimal, cost_basis: str) -> None:
        if call_id not in self._reserved:
            raise LedgerError(f"{call_id} was not reserved, or is already settled")
        if cost_basis not in CONFIRMED_BASES | UNCONFIRMED_BASES:
            raise LedgerError(f"unknown cost basis {cost_basis!r}")
        self._append(
            {
                "event": "settle",
                "call_id": call_id,
                "cost_usd": str(cost_usd),
                "cost_basis": cost_basis,
            }
        )
        del self._reserved[call_id]
        self._settled[call_id] = (cost_usd, cost_basis)

    def exceeded(self) -> bool:
        return self.total_usd > self.limit_usd

    def summary(self) -> dict[str, Any]:
        return {
            "limit_usd": str(self.limit_usd),
            "confirmed_usd": str(self.confirmed_usd),
            "unconfirmed_usd": str(self.unconfirmed_usd),
            "total_usd": str(self.total_usd),
            "calls": self.calls,
            "unsettled_calls": list(self.unsettled),
        }
