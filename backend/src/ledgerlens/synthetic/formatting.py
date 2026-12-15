"""How values are printed on rendered documents. Ground truth always keeps the normalised form."""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext


def _split(amount: Decimal) -> tuple[str, str]:
    whole, _, paise = f"{amount:.2f}".partition(".")
    return whole, paise


def format_indian(amount: Decimal) -> str:
    """Indian digit grouping (lakh, crore): 12345678.90 -> "1,23,45,678.90"."""
    whole, paise = _split(amount)
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        groups: list[str] = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        groups.insert(0, head)
        whole = ",".join(groups) + "," + tail
    return f"{whole}.{paise}"


def format_western(amount: Decimal) -> str:
    """Thousands grouping: 12345678.90 -> "12,345,678.90"."""
    whole, paise = _split(amount)
    return f"{int(whole):,}.{paise}"


def format_ungrouped(amount: Decimal) -> str:
    """No digit grouping: 12345678.90 -> "12345678.90"."""
    whole, paise = _split(amount)
    return f"{whole}.{paise}"


def format_rate(rate: Decimal) -> str:
    """A fraction as a percentage without trailing zeros: 0.18 -> "18%", 0.1825 -> "18.25%"."""
    with localcontext(prec=28, rounding=ROUND_HALF_UP):  # never the caller's precision
        percent = (rate * 100).normalize()
    return f"{percent:f}%"


def format_date_dmy(value: date) -> str:
    return value.strftime("%d-%m-%Y")


def format_date_slash(value: date) -> str:
    return value.strftime("%d/%m/%Y")


_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")


def format_date_long(value: date) -> str:
    # Not strftime("%b"): that depends on the process locale, which would break reproducibility.
    return f"{value.day:02d} {_MONTHS[value.month - 1]} {value.year}"


_FULL_MONTHS = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)


def format_date_month_first(value: date) -> str:
    """ "March 9, 2026": month first, full month name, no leading zero (locale-independent)."""
    return f"{_FULL_MONTHS[value.month - 1]} {value.day}, {value.year}"
