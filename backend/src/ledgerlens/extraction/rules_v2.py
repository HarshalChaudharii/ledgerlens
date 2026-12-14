"""Rule-based extraction baseline, version 2 (M2 step 8): text layer, or OCR when there is none.

Version 1 (``rules_baseline.py``) stays unchanged so that earlier results reproduce. Version 2
is the baseline the development comparison uses:

- **Text source**, decided from the document bytes only: the PDF text layer when any page has
  one, otherwise Tesseract OCR (``ocr.py``). No dataset metadata is ever consulted.
- **Layouts**: the label lexicon and row patterns cover the four development templates (T1-T4):
  code-first and description-first item rows, descriptions wrapped over several lines, and
  totals printed before or after the items. They were written for those templates and adjusted
  on the tuning set (``tuning-extraction-v1``) only, then frozen before the development set was
  evaluated. Held-out templates are expected to defeat them; that is part of what is measured.

The output is an untrusted raw dict in the extractor-output shape, validated by ``validate_raw``
like any other extractor output. As in version 1, a field whose label is not found is left out,
and the heuristics can produce wrong values as well as missing ones.

Known heuristics (deliberately simple):
- a line that follows an item row, matches no row and no label, and does not end with "." is a
  wrapped continuation of that row's description;
- a label is recognised at the start of a line or of a tab-separated OCR segment, ignoring case;
- the supplier name is the first segment that is not a document title.
"""

import re
from datetime import date
from typing import Any

from ledgerlens.extraction.ocr import Tesseract, ocr_pdf
from ledgerlens.extraction.rules_baseline import parse_amount, parse_rate, pdf_text

VERSION = "rules-v2"

_AMOUNT = r"\d[\d,]*\.\d{2}"
_CURRENCY = r"(?:Rs\.?|INR|₹)?\s*"
_RATE = r"(?P<rate>\d+(?:\.\d+)?)\s?%"
_CODE = r"(?P<code>[A-Za-z0-9][\w./-]*)"

TEXT_LABELS = {
    "invoice_number": (
        "Invoice No:",
        "Invoice No.",
        "Invoice Number:",
        "Bill No.",
        "Document No.",
        "Reference",
    ),
    "invoice_date": ("Invoice Date:", "Dated", "Date:", "Date of Issue", "Issue date"),
    "po_ref": ("PO Ref:", "Purchase Order", "PO No:", "Customer PO", "Order reference"),
    "supplier_tax_id": (
        "Tax ID:",
        "Supplier tax registration:",
        "GST Reg. No.",
        "Tax registration",
    ),
    "service_period": ("Period:", "Service period", "Billing period"),
}
AMOUNT_LABELS = {
    "subtotal": ("Subtotal", "Taxable value", "Taxable Amount", "Net value"),
    "tax_total": ("Tax", "Tax amount", "GST", "GST total"),
    "total": ("Total (INR)", "Total", "Amount payable", "Invoice Total", "Amount due"),
}
TITLES = ("TAX INVOICE", "SALES INVOICE", "INVOICE / BILL OF SUPPLY", "INVOICE")

_ALL_LABELS = sorted(
    {
        label
        for group in (TEXT_LABELS, AMOUNT_LABELS)
        for labels in group.values()
        for label in labels
    },
    key=len,
    reverse=True,
)
_PUNCTUATED = [label for label in _ALL_LABELS if label[-1] in ":."]
_SPLIT_RE = re.compile(r"\s+(?=(?:" + "|".join(map(re.escape, _PUNCTUATED)) + "))")

_TAIL = rf"(?P<net>{_AMOUNT})(?:\s+(?P<tax>{_AMOUNT}))?$"
ROW_PATTERNS = (
    # [row no.] code description qty unit_price rate% net [tax]          (T1, T2, T4)
    re.compile(
        rf"^(?:\d+\s+)?{_CODE}\s+(?P<description>.+?)\s+(?P<qty>\d+)\s+"
        rf"(?P<unit_price>{_AMOUNT})\s+{_RATE}\s+{_TAIL}"
    ),
    # [row no.] description code rate% qty unit_price net [tax]          (T3)
    re.compile(
        rf"^(?:\d+\s+)?(?P<description>.+?)\s+{_CODE}\s+{_RATE}\s+(?P<qty>\d+)\s+"
        rf"(?P<unit_price>{_AMOUNT})\s+{_TAIL}"
    ),
)

_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"),
        start=1,
    )
}


def parse_date(text: str) -> str | None:
    """DD-MM-YYYY (also / or .), "DD Mon YYYY" or "Month D, YYYY" -> ISO 8601, else None."""
    text = text.strip()
    if m := re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})", text, re.ASCII):
        day, month, year = int(m[1]), int(m[2]), int(m[3])
    elif m := re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3,9})\.?\s+(\d{4})", text, re.ASCII):
        day, year = int(m[1]), int(m[3])
        if (found := _MONTHS.get(m[2][:3].lower())) is None:
            return None
        month = found
    elif m := re.fullmatch(r"([A-Za-z]{3,9})\.?\s+(\d{1,2}),?\s+(\d{4})", text, re.ASCII):
        day, year = int(m[2]), int(m[3])
        if (found := _MONTHS.get(m[1][:3].lower())) is None:
            return None
        month = found
    else:
        return None
    try:
        return date(year, month, day).isoformat()
    except ValueError:
        return None


def _labelled(segment: str, labels: tuple[str, ...]) -> str | None:
    """The value after a label that starts ``segment`` (case ignored), longest label first."""
    lowered = segment.lower()
    for label in sorted(labels, key=len, reverse=True):
        key = label.lower()
        if lowered.startswith(key + " ") or (key[-1] in ":." and lowered.startswith(key)):
            return segment[len(label) :].strip() or None
    return None


def _is_label(segment: str) -> bool:
    return any(
        _labelled(segment, labels) is not None or segment.lower() == labels_item.lower()
        for group in (TEXT_LABELS, AMOUNT_LABELS)
        for labels in group.values()
        for labels_item in labels
    )


def _row(line: str) -> re.Match[str] | None:
    flat = " ".join(line.split())  # OCR column tabs are ordinary spaces inside a row
    for pattern in ROW_PATTERNS:
        if m := pattern.match(flat):
            return m
    return None


def _segments(line: str) -> list[str]:
    """A non-item line split at OCR column gaps (tabs) and before punctuated labels."""
    parts = []
    for column in line.split("\t"):
        parts += [p.strip() for p in _SPLIT_RE.split(column.strip()) if p.strip()]
    return parts


def _supplier_name(segments: list[str]) -> str | None:
    for segment in segments:
        upper = segment.upper()
        if upper in TITLES:
            continue
        for title in TITLES:
            if upper.endswith(" " + title):
                segment = segment[: -len(title) - 1].rstrip()
                break
        return segment or None
    return None


def _item(m: re.Match[str]) -> dict[str, Any]:
    item: dict[str, Any] = {
        "item_code": m["code"],
        "description": m["description"],
        "qty": int(m["qty"]),
        "unit_price": parse_amount(m["unit_price"]),
        "tax_rate": parse_rate(m["rate"] + "%"),
        "line_net": parse_amount(m["net"]),
    }
    if m["tax"]:
        item["line_tax"] = parse_amount(m["tax"])
    return item


def extract_fields(text: str) -> dict[str, Any]:
    """Apply the rules to text (a text layer or rebuilt OCR lines). Unvalidated raw output."""
    result: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    header_segments: list[str] = []
    continuing = False  # the previous line was an item row or its continuation
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _row(line):
            items.append(_item(m))
            continuing = True
            continue
        segments = _segments(line)
        if (
            continuing
            and not any(_is_label(s) for s in segments)
            and not line.rstrip().endswith(".")
        ):
            items[-1]["description"] += " " + " ".join(line.split())
            continue
        continuing = False
        if not items:
            header_segments += segments
        for segment in segments:
            _header_field(segment, result)
    if name := _supplier_name(header_segments):
        result["supplier_name"] = name
    if items:
        result["lines"] = items
    return result


def _header_field(segment: str, result: dict[str, Any]) -> None:
    for name, labels in TEXT_LABELS.items():
        if name in result or (value := _labelled(segment, labels)) is None:
            continue
        if name == "invoice_date":
            if (iso := parse_date(value)) is not None:
                result[name] = iso
        else:
            result[name] = value
        return
    for name, labels in AMOUNT_LABELS.items():
        value = _labelled(segment, labels)
        if name not in result and value and re.fullmatch(_CURRENCY + _AMOUNT, value):
            result[name] = parse_amount(value)
            return


def has_text_layer(pdf_bytes: bytes) -> bool:
    """True when any page has extractable text: decided from the document bytes alone."""
    return bool(pdf_text(pdf_bytes).strip())


def document_text(pdf_bytes: bytes, tesseract: Tesseract | None) -> tuple[str, str]:
    """(text, source): the text layer if present, else OCR. Source is "text_layer" or "ocr"."""
    if has_text_layer(pdf_bytes):
        return pdf_text(pdf_bytes), "text_layer"
    if tesseract is None:
        raise ValueError("the document has no text layer and no OCR engine is configured")
    return ocr_pdf(pdf_bytes, tesseract), "ocr"


def extract_invoice(pdf_bytes: bytes, tesseract: Tesseract | None) -> dict[str, Any]:
    """The v2 baseline: PDF bytes in, raw extractor output out. It sees nothing else."""
    text, _ = document_text(pdf_bytes, tesseract)
    return extract_fields(text)
