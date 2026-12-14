"""Cost accounting and the per-run budget cap (EVALUATION sections 5 and 9).

Prices come from a dated pricing table (``evaluations/configs/pricing.toml``). A model without a
price entry cannot be run, so no run is ever unpriced. Money is Decimal, computed in a fixed
context like every other amount in LedgerLens.
"""

import tomllib
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation, localcontext
from pathlib import Path

from ledgerlens.evaluation.providers import Usage

_MICRO_USD = Decimal("0.000001")
_PER_TOKENS = Decimal(1_000_000)


class BudgetExceeded(Exception):
    """Raised before a call whose projected cost would exceed the run's cap."""


@dataclass(frozen=True)
class Price:
    input_usd_per_mtok: Decimal
    output_usd_per_mtok: Decimal


@dataclass(frozen=True)
class PricingTable:
    version: str  # the date or tag the prices were recorded at
    models: dict[str, Price]

    def price(self, model: str) -> Price:
        if model not in self.models:
            raise KeyError(f"model {model!r} has no entry in pricing table {self.version}")
        return self.models[model]


def _usd(value: object, where: str) -> Decimal:
    if not isinstance(value, str):
        raise ValueError(f'{where}: prices are decimal strings, e.g. "3.00"')
    try:
        amount = Decimal(value)
    except InvalidOperation:
        raise ValueError(f"{where}: not a decimal: {value!r}") from None
    if not amount.is_finite() or amount < 0:
        raise ValueError(f"{where}: must be a finite non-negative amount")
    return amount


def load_pricing(path: Path) -> PricingTable:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    models = {
        name: Price(
            _usd(entry.get("input_usd_per_mtok"), f"{name}.input_usd_per_mtok"),
            _usd(entry.get("output_usd_per_mtok"), f"{name}.output_usd_per_mtok"),
        )
        for name, entry in data.get("models", {}).items()
    }
    return PricingTable(str(data["version"]), models)


def cost_usd(usage: Usage, price: Price) -> Decimal:
    """Token cost in USD, rounded half up to a millionth of a dollar."""
    with localcontext(prec=40, rounding=ROUND_HALF_UP):
        raw = (
            usage.input_tokens * price.input_usd_per_mtok
            + usage.output_tokens * price.output_usd_per_mtok
        ) / _PER_TOKENS
        return raw.quantize(_MICRO_USD)


@dataclass
class Budget:
    """Spending state for one run.

    Every call is checked against the cap *before* it is made, and spending is checked again
    *after* each charge, because a call's actual cost can exceed its estimate.
    """

    cap_usd: Decimal
    spent_usd: Decimal = Decimal("0")

    def check(self, projected_usd: Decimal) -> None:
        if self.spent_usd + projected_usd > self.cap_usd:
            raise BudgetExceeded(
                f"projected {self.spent_usd + projected_usd} USD exceeds the cap of "
                f"{self.cap_usd} USD"
            )

    def charge(self, amount_usd: Decimal) -> None:
        self.spent_usd += amount_usd

    def exceeded(self) -> bool:
        """Checked after every charge: actual spending can still exceed a pre-call estimate."""
        return self.spent_usd > self.cap_usd
