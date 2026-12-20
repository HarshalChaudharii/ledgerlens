"""The comparison's displayed price check uses PRODUCT-SPEC §6.1 exactly (no database)."""

from decimal import Decimal

import pytest

from ledgerlens.api.invoices import _price_check


@pytest.mark.parametrize(
    ("po", "invoice", "difference", "limit", "exceeds"),
    [
        ("42.50", "43.20", "0.70", "0.4250", True),  # the spec's 1.65% example
        ("42.50", "42.80", "0.30", "0.4250", False),  # 0.71%
        ("50.00", "50.50", "0.50", "0.5000", False),  # exactly 1% is not more than 1%
        ("50.00", "49.49", "-0.51", "0.5000", True),  # underbilled: the sign is kept
        ("42.5", "42.50", "0.00", "0.4250", False),  # 42.5 and 42.50 are the same price
        ("0.00", "0.01", "0.01", "0.0000", True),
    ],
)
def test_price_check_matches_the_spec(
    po: str, invoice: str, difference: str, limit: str, exceeds: bool
) -> None:
    check = _price_check(Decimal(invoice), Decimal(po))
    assert (check.difference, check.limit, check.exceeds) == (difference, limit, exceeds)
