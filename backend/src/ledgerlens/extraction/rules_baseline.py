"""Rule-based extraction baseline: the PDF text layer plus regular expressions (no model).

This is the baseline the multimodal LLM is compared against (EVALUATION section 7). Its label
lexicon was written for the development templates T1-T2, so it is expected to degrade on unseen
layouts and on scans without a text layer; that gap is what the comparison measures.

The output is an untrusted raw dict in the extractor-output shape. Callers parse it with
``validate_raw`` like any other extractor output. A field whose label is not found is left out:
an optional field is then simply missing, while a missing required field fails the whole document
at the schema.

The rules are heuristics, so they can also produce *wrong* values, not only missing ones:
- supplier name: the first line that is not a document title, minus a trailing title word;
- header fields: the first line starting with a known label wins;
- line items: one row regex. An optional leading row number is ambiguous with a numeric item
  code: "1234 Steel bolt 1 100.00 18% 100.00" is read as row 1234 with item code "Steel".
These are known limitations, deliberately not engineered away: the baseline should stay simple.
"""

import re
from datetime import date
from decimal import ROUND_HALF_UP, Decimal, localcontext
from typing import Any

import pypdfium2 as pdfium

_AMOUNT = r"\d[\d,]*\.\d{2}"
_CURRENCY = r"(?:Rs\.?|INR|₹)?\s*"

# label synonyms -> extractor field (header fields printed as "label value" on one line)
_TEXT_LABELS = {
    "invoice_number": ("Invoice No:", "Invoice No.", "Invoice Number:", "Bill No."),
    "invoice_date": ("Invoice Date:", "Dated", "Date:"),
    "po_ref": ("PO Ref:", "Purchase Order", "PO No:"),
    "supplier_tax_id": ("Tax ID:", "Supplier tax registration:"),
    "service_period": ("Period:", "Service period"),
}
_AMOUNT_LABELS = {
    "subtotal": ("Subtotal", "Taxable value"),
    "tax_total": ("Tax", "Tax amount"),
    "total": ("Total (INR)", "Total", "Amount payable"),
}
_TITLES = ("TAX INVOICE", "INVOICE")
_PUNCTUATED_LABELS = sorted(
    {label for labels in _TEXT_LABELS.values() for label in labels if label[-1] in ":."},
    key=len,
    reverse=True,
)
_SPLIT_RE = re.compile(r"\s+(?=(?:" + "|".join(map(re.escape, _PUNCTUATED_LABELS)) + "))")

# [row number] code description qty unit_price rate% net [tax]
_LINE_RE = re.compile(
    rf"^(?:\d+\s+)?(?P<code>[A-Za-z0-9][\w./-]*)\s+(?P<description>.+?)\s+(?P<qty>\d+)\s+"
    rf"(?P<unit_price>{_AMOUNT})\s+(?P<rate>\d+(?:\.\d+)?)%\s+(?P<net>{_AMOUNT})"
    rf"(?:\s+(?P<tax>{_AMOUNT}))?$"
)

_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        start=1,
    )
}


def pdf_text(pdf_bytes: bytes) -> str:
    """The text layer of every page, in reading order. Empty for an image-only (scanned) PDF."""
    document = pdfium.PdfDocument(pdf_bytes)
    try:
        pages = []
        for page in document:
            textpage = page.get_textpage()
            pages.append(textpage.get_text_range())
            textpage.close()
            page.close()
        return "\n".join(pages)
    finally:
        document.close()


def parse_amount(text: str) -> str:
    """ "Rs. 3,07,814.64" -> "307814.64" (any digit grouping)."""
    return re.sub(rf"^{_CURRENCY}", "", text.strip()).replace(",", "")


_PERCENT_RE = re.compile(r"\d{1,3}(\.\d{1,2})?")  # a fraction with at most 4 decimals


def parse_rate(text: str) -> str:
    """ "18%" -> "0.18", "18.25%" -> "0.1825".

    Bounded and context-independent: scaleb rounds to the *current* Decimal precision, so it runs
    in a fixed local context. A percentage outside the bound is passed through unchanged, so the
    schema rejects it rather than the baseline silently rounding it.
    """
    percent = text.strip().removesuffix("%")
    if not _PERCENT_RE.fullmatch(percent):
        return percent
    with localcontext(prec=28, rounding=ROUND_HALF_UP):
        return format(Decimal(percent).scaleb(-2), "f")


def parse_date(text: str) -> str | None:
    """ "21-11-2026" or "29 Jun 2026" -> ISO 8601; None when the format is not recognised."""
    text = text.strip()
    if m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", text):
        day, month, year = int(m[1]), int(m[2]), int(m[3])
    elif m := re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3})[a-z]*\.?\s+(\d{4})", text):
        day, year = int(m[1]), int(m[3])
        if (month_or_none := _MONTHS.get(m[2].lower())) is None:
            return None
        month = month_or_none
    else:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _labelled(line: str, labels: tuple[str, ...]) -> str | None:
    for label in sorted(labels, key=len, reverse=True):  # "Tax amount" before "Tax"
        if line.startswith(label + " ") or (label.endswith(":") and line.startswith(label)):
            return line[len(label) :].strip() or None
    return None


def _supplier_name(lines: list[str]) -> str | None:
    """Heuristic: the first line that is not a document title, minus a trailing title word."""
    for line in lines:
        if line.upper() in _TITLES:
            continue
        for title in _TITLES:
            if line.upper().endswith(" " + title):
                line = line[: -len(title) - 1].rstrip()
        return line or None
    return None


def _segments(text: str) -> list[str]:
    """Non-empty lines, with two-column lines split before each punctuated label.

    Text on the same baseline is merged into one line by the text layer, e.g.
    "Sahyadri Packaging Works Invoice No: SPW/2026/2001". A label ending in ":" or "." is
    distinctive enough to start a new segment. Item rows are never split.
    """
    segments = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if _LINE_RE.match(line):
            segments.append(line)
            continue
        segments += [part.strip() for part in _SPLIT_RE.split(line) if part.strip()]
    return segments


def extract_fields(text: str) -> dict[str, Any]:
    """Apply the rules to text. Returns the raw extractor-output dict (unvalidated)."""
    lines = _segments(text)
    result: dict[str, Any] = {}
    if name := _supplier_name(lines):
        result["supplier_name"] = name

    items = []
    for line in lines:
        if m := _LINE_RE.match(line):
            item: dict[str, Any] = {
                "item_code": m["code"],
                "description": m["description"],
                "qty": int(m["qty"]),
                "unit_price": parse_amount(m["unit_price"]),
                "tax_rate": parse_rate(m["rate"]),
                "line_net": parse_amount(m["net"]),
            }
            if m["tax"]:
                item["line_tax"] = parse_amount(m["tax"])
            items.append(item)
            continue
        for name, labels in _TEXT_LABELS.items():
            if name not in result and (value := _labelled(line, labels)) is not None:
                if name == "invoice_date":
                    if (iso := parse_date(value)) is not None:
                        result[name] = iso
                else:
                    result[name] = value
        for name, labels in _AMOUNT_LABELS.items():
            value = _labelled(line, labels)
            if name not in result and value and re.fullmatch(_CURRENCY + _AMOUNT, value):
                result[name] = parse_amount(value)
    if items:
        result["lines"] = items
    return result


def extract_invoice(pdf_bytes: bytes) -> dict[str, Any]:
    """The baseline extractor: PDF bytes in, raw extractor output out. It sees nothing else."""
    return extract_fields(pdf_text(pdf_bytes))
