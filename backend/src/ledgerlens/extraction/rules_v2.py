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
- a label is recognised at the start of a line or of a tab-separated OCR segment, ignoring case.
  OCR separates a label from its value by a column gap (a tab), so a segment that *is* exactly a
  label is joined with the next segment, once, provided that segment is not itself a label and,
  for a money label, looks like an amount. This allows several label/value pairs on one row
  (T4 prints its totals box beside the header fields) without gluing unrelated columns;
- the supplier name is the first segment that is not a document title.

OCR-only repairs (never applied to a text layer, where they could only corrupt exact text):
- an item code shaped ``LETTERS-DIGITS`` has O read as 0 and I/l read as 1 in its digit part
  (Tesseract reads "TNR-07" as "TNR-O7");
- before an OCR line is matched as an item row, table-border debris is removed (``|``, ``{``,
  ``}``, ``[``, ``]`` at either end of a token, as in "667,531.26}" or "3. |"), and a leading
  row-number token is dropped: 1-3 digits with an optional dot, or a single misread character
  (a row number "4" read as "A").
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
_LABEL_KIND = {
    label.lower(): kind
    for kind, group in (("text", TEXT_LABELS), ("amount", AMOUNT_LABELS))
    for labels in group.values()
    for label in labels
}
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


_BORDER = "|{}[]"
_ROW_NUMBER = re.compile(r"\d{1,3}\.?|\S", re.ASCII)


def clean_ocr_row(line: str) -> str:
    """An OCR line as a row candidate: border debris and a leading row number removed."""
    tokens = [token.strip(_BORDER) for token in line.split()]
    tokens = [token for token in tokens if token]
    if len(tokens) > 1 and _ROW_NUMBER.fullmatch(tokens[0]):
        tokens = tokens[1:]
    return " ".join(tokens)


def _row(line: str, *, ocr: bool = False) -> re.Match[str] | None:
    # OCR column tabs are ordinary spaces inside a row
    flat = clean_ocr_row(line) if ocr else " ".join(line.split())
    for pattern in ROW_PATTERNS:
        if m := pattern.match(flat):
            return m
    return None


def _bare_label(segment: str) -> str | None:
    """ "text" or "amount" when the segment is exactly a label (case ignored), else None."""
    return _LABEL_KIND.get(" ".join(segment.split()).lower())


def _pair_labels(parts: list[str]) -> list[str]:
    """Join each bare label with the value segment that follows it (see the module docstring)."""
    paired = []
    index = 0
    while index < len(parts):
        part, kind = parts[index], _bare_label(parts[index])
        value = parts[index + 1] if index + 1 < len(parts) else None
        joinable = (
            kind is not None
            and value is not None
            and not _is_label(value)
            and (kind == "text" or re.fullmatch(_CURRENCY + _AMOUNT, value) is not None)
        )
        if joinable:
            paired.append(f"{part} {value}")
            index += 2
        else:
            paired.append(part)
            index += 1
    return paired


def _segments(line: str) -> list[str]:
    """A non-item line split at OCR column gaps (tabs) and before punctuated labels, with each
    bare label joined to its value."""
    parts = []
    for column in line.split("\t"):
        parts += [p.strip() for p in _SPLIT_RE.split(column.strip()) if p.strip()]
    return _pair_labels(parts)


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


_OCR_CODE = re.compile(r"(?P<prefix>[A-Z]+-)(?P<digits>[0-9OIl]+)", re.ASCII)
_OCR_DIGITS = str.maketrans({"O": "0", "I": "1", "l": "1"})


def repair_ocr_code(code: str) -> str:
    """ "TNR-O7" -> "TNR-07": letters misread in the digit part of a LETTERS-DIGITS code."""
    if m := _OCR_CODE.fullmatch(code):
        return m["prefix"] + m["digits"].translate(_OCR_DIGITS)
    return code


def _item(m: re.Match[str], *, ocr: bool) -> dict[str, Any]:
    item: dict[str, Any] = {
        "item_code": repair_ocr_code(m["code"]) if ocr else m["code"],
        "description": m["description"],
        "qty": int(m["qty"]),
        "unit_price": parse_amount(m["unit_price"]),
        "tax_rate": parse_rate(m["rate"] + "%"),
        "line_net": parse_amount(m["net"]),
    }
    if m["tax"]:
        item["line_tax"] = parse_amount(m["tax"])
    return item


def extract_fields(text: str, *, ocr: bool = False) -> dict[str, Any]:
    """Apply the rules to text (a text layer, or rebuilt OCR lines with ``ocr=True``, which
    enables the OCR-only repairs). Unvalidated raw output."""
    result: dict[str, Any] = {}
    items: list[dict[str, Any]] = []
    header_segments: list[str] = []
    continuing = False  # the previous line was an item row or its continuation
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if m := _row(line, ocr=ocr):
            items.append(_item(m, ocr=ocr))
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
    text, source = document_text(pdf_bytes, tesseract)
    return extract_fields(text, ocr=source == "ocr")
