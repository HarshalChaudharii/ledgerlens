"""Render a ground-truth invoice to a digital PDF (with a text layer) in one of four templates.

T1 and T2 are the prototype-stage layouts. T3 (M2 step 8) orders its columns differently and uses
other labels and a slash date; T4 wraps long descriptions over several lines and prints its
totals above the line items.

Rendering is byte-reproducible: the creation date is fixed and no other varying metadata is
written. Core PDF fonts are Latin-1 only, so amounts are labelled "INR" / "Rs." rather than with
the rupee sign.

Fonts (ADR-0007): ``fonts="core-helvetica"`` (the default, used by every v1 dataset) writes the
non-embedded core Helvetica, which a PDF renderer replaces with a host font. Such a PDF's pixels
therefore depend on the host. ``fonts="embedded-liberation-sans"`` embeds subsets of the pinned
Liberation Sans files in ``fonts/``, so the document carries its own glyphs. Each file's hash is
verified before every render, and a mismatch raises ``FontIntegrityError``, which is deliberately
not a ``ValueError``: it must stop generation, never be taken for a layout overflow and redrawn.

``amount_format`` (M2 step 7) overrides how *money* is printed (Indian, Western or no digit
grouping) and nothing else; the default, ``"template"``, keeps each template's own style and the
exact bytes rendered before the override existed. ``printed_amounts`` is the single source of the
printed money strings: the renderer prints exactly what it returns.
"""

import hashlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path
from typing import Literal, get_args

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from ledgerlens.extraction.schema import Invoice
from ledgerlens.synthetic.formatting import (
    format_date_dmy,
    format_date_long,
    format_date_month_first,
    format_date_slash,
    format_indian,
    format_rate,
    format_ungrouped,
    format_western,
)

_FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)
_ROW = 6.0
Border = Literal[0, 1]

FontSet = Literal["core-helvetica", "embedded-liberation-sans"]
FONT_SETS: tuple[FontSet, ...] = get_args(FontSet)
FONT_DIR = Path(__file__).resolve().parent / "fonts"
EMBEDDED_FAMILY = "LiberationSans"
# style -> (file in FONT_DIR, sha256). Liberation Sans 2.1.5, official release (fonts/README.md).
EMBEDDED_FONTS: dict[str, tuple[str, str]] = {
    "": (
        "LiberationSans-Regular.ttf",
        "76d04c18ea243f426b7de1f3ad208e927008f961dc5945e5aad352d0dfde8ee8",
    ),
    "B": (
        "LiberationSans-Bold.ttf",
        "788abee4c806d660e8aee46689dd8540cd4bb98da03dcc9d171ce3efd99a9173",
    ),
    "I": (
        "LiberationSans-Italic.ttf",
        "e5bae5c4cde31f22142753855f4f8fb86da6ff39955ed3c0a11248b0d16948b0",
    ),
}


class LayoutError(ValueError):
    """The invoice does not fit its template: a cell overflow or a second page. Redrawable."""


class FontIntegrityError(RuntimeError):
    """A pinned font file is missing or differs from its hash. Never redrawable."""


def verify_embedded_fonts(directory: Path | None = None) -> dict[str, Path]:
    """Check every pinned font file against its hash; return the paths by style."""
    directory = FONT_DIR if directory is None else directory
    paths = {}
    for style, (name, expected) in EMBEDDED_FONTS.items():
        path = directory / name
        try:
            data = path.read_bytes()
        except OSError as error:
            raise FontIntegrityError(f"cannot read pinned font {name}: {error}") from error
        if hashlib.sha256(data).hexdigest() != expected:
            raise FontIntegrityError(f"{name} does not match its pinned sha256")
        paths[style] = path
    return paths


class _Pdf(FPDF):
    """An FPDF that remembers which family the templates' text is set in."""

    family_name = "Helvetica"

    def text_font(self, style: str, size: float) -> None:
        self.set_font(self.family_name, style, size)


AmountFormat = Literal["template", "indian", "western", "ungrouped"]
AMOUNT_FORMATS: tuple[AmountFormat, ...] = get_args(AmountFormat)

_GROUPING: dict[str, Callable[[Decimal], str]] = {
    "indian": format_indian,
    "western": format_western,
    "ungrouped": format_ungrouped,
}
_TEMPLATE_GROUPING = {"T1": "indian", "T2": "western", "T3": "indian", "T4": "western"}
# Printed before the totals' figures; part of the template, never varied by amount_format.
_TOTALS_PREFIX = {"T1": "", "T2": "Rs. ", "T3": "INR ", "T4": ""}
_PER_LINE_TAX = frozenset({"T1", "T3"})  # templates with a line tax column
_TOTALS_FIRST = frozenset({"T4"})  # templates that print the totals before the line items
_TOTAL_NAMES = ("subtotal", "tax_total", "total")  # the default printing order
_PAGE_BOTTOM = 282.0  # mm: A4 height minus the 15 mm margin


@dataclass(frozen=True)
class PrintedAmount:
    field: str  # stable path, e.g. "subtotal" or "lines[2].unit_price" (printed line order)
    value: Decimal  # the ground-truth amount
    number: str  # the figure as printed, e.g. "1,15,967.18"
    text: str  # the whole printed string, with any currency prefix, e.g. "Rs. 1,15,967.18"


def _grouping(template: str, amount_format: AmountFormat) -> Callable[[Decimal], str]:
    if template not in _RENDERERS:
        raise ValueError(f"unknown template {template!r}")
    if amount_format not in AMOUNT_FORMATS:
        raise ValueError(f"unknown amount format {amount_format!r}")
    name = _TEMPLATE_GROUPING[template] if amount_format == "template" else amount_format
    return _GROUPING[name]


def printed_amounts(
    invoice: Invoice, template: str, amount_format: AmountFormat = "template"
) -> tuple[PrintedAmount, ...]:
    """Every money value the rendered document prints, in printing order.

    Only T1 and T3 print a per-line tax column, so a line's ``line_tax`` appears only there (when
    present). T4 prints its totals (total first) before the line items.
    """
    fmt = _grouping(template, amount_format)
    prefix = _TOTALS_PREFIX[template]
    lines = []
    for index, line in enumerate(invoice.lines):
        values = [("unit_price", line.unit_price), ("line_net", line.line_net)]
        if template in _PER_LINE_TAX and line.line_tax is not None:
            values.append(("line_tax", line.line_tax))
        for name, value in values:
            number = fmt(value)
            lines.append(PrintedAmount(f"lines[{index}].{name}", value, number, number))
    totals = []
    order = ("total", "subtotal", "tax_total") if template in _TOTALS_FIRST else _TOTAL_NAMES
    for name in order:
        value = getattr(invoice, name)
        number = fmt(value)
        totals.append(PrintedAmount(name, value, number, prefix + number))
    return tuple(totals + lines) if template in _TOTALS_FIRST else tuple(lines + totals)


def _new_pdf(compress: bool, fonts: FontSet) -> _Pdf:
    if fonts not in FONT_SETS:
        raise ValueError(f"unknown font set {fonts!r}")
    pdf = _Pdf(orientation="P", unit="mm", format="A4")
    if fonts == "embedded-liberation-sans":
        for style, path in verify_embedded_fonts().items():
            pdf.add_font(EMBEDDED_FAMILY, style=style, fname=path)
        pdf.family_name = EMBEDDED_FAMILY
    pdf.set_creation_date(_FIXED_DATE)
    pdf.set_compression(compress)
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()
    return pdf


def _cell(pdf: _Pdf, width: float, text: str, *, align: str = "L", border: Border = 0) -> None:
    # The ground truth must equal what is printed, so text that would overflow is an error,
    # never silently clipped.
    if pdf.get_string_width(text) > width - 2:
        raise LayoutError(f"text does not fit a {width} mm cell: {text!r}")
    pdf.cell(width, _ROW, text, border=border, align=align)


def _row(
    pdf: _Pdf, widths: Sequence[float], cells: Sequence[str], aligns: str, border: Border
) -> None:
    for width, text, align in zip(widths, cells, aligns, strict=True):
        _cell(pdf, width, text, align=align, border=border)
    pdf.ln(_ROW)
    _check_page(pdf)


def _check_page(pdf: _Pdf) -> None:
    # Auto page breaks are off, so running past the bottom margin would print off the page.
    if pdf.get_y() > _PAGE_BOTTOM:
        raise LayoutError("the invoice does not fit on one page")


def wrap_words(pdf: FPDF, text: str, width: float) -> list[str]:
    """Greedy word wrap with the current font: lines that fit ``width - 2`` mm.

    Words are split on single spaces only, so ``" ".join(lines) == text`` for text without
    repeated whitespace: what is printed across the lines is exactly the ground truth.
    """
    if text != " ".join(text.split()):
        raise ValueError(f"text to wrap must use single spaces: {text!r}")
    lines: list[str] = []
    for word in text.split(" "):
        candidate = f"{lines[-1]} {word}" if lines else word
        if lines and pdf.get_string_width(candidate) <= width - 2:
            lines[-1] = candidate
        else:
            lines.append(word)  # _cell raises later if a single word is too wide
    return lines


def _label_value(pdf: _Pdf, x: float, label: str, value: str) -> None:
    pdf.set_x(x)
    pdf.text_font("B", 9)
    _cell(pdf, 32, label)
    pdf.text_font("", 9)
    _cell(pdf, 55, value)
    pdf.ln(_ROW)


def _render_t1(pdf: _Pdf, inv: Invoice, money: dict[str, str]) -> None:
    """Classic layout: Indian digit grouping, DD-MM-YYYY dates, a per-line tax column."""
    pdf.text_font("B", 16)
    pdf.cell(0, 10, "TAX INVOICE", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    top = pdf.get_y()
    pdf.text_font("B", 11)
    _cell(pdf, 95, inv.supplier_name)
    pdf.ln(_ROW)
    pdf.text_font("", 9)
    if inv.supplier_tax_id:
        _cell(pdf, 95, f"Tax ID: {inv.supplier_tax_id}")
        pdf.ln(_ROW)

    pdf.set_y(top)
    _label_value(pdf, 110, "Invoice No:", inv.invoice_number)
    _label_value(pdf, 110, "Invoice Date:", format_date_dmy(inv.invoice_date))
    _label_value(pdf, 110, "PO Ref:", inv.po_ref)
    if inv.service_period:
        _label_value(pdf, 110, "Period:", inv.service_period)
    pdf.ln(4)

    widths = (8, 20, 62, 14, 22, 14, 22, 18)
    aligns = "LLLRRRRR"
    pdf.text_font("B", 8)
    _row(
        pdf,
        widths,
        ("#", "Item Code", "Description", "Qty", "Rate", "Tax %", "Net", "Tax"),
        aligns,
        1,
    )
    pdf.text_font("", 8)
    for index, line in enumerate(inv.lines):
        cells = (
            str(index + 1),
            line.item_code,
            line.description,
            str(line.qty),
            money[f"lines[{index}].unit_price"],
            format_rate(line.tax_rate),
            money[f"lines[{index}].line_net"],
            money.get(f"lines[{index}].line_tax", ""),
        )
        _row(pdf, widths, cells, aligns, 1)

    pdf.ln(3)
    _totals(pdf, ("Subtotal", "Tax", "Total (INR)"), money)
    _notes(pdf, inv)


def _render_t2(pdf: _Pdf, inv: Invoice, money: dict[str, str]) -> None:
    """Modern layout: western grouping with "Rs.", long dates, no per-line tax."""
    pdf.text_font("B", 14)
    _cell(pdf, 120, inv.supplier_name)
    pdf.text_font("B", 20)
    _cell(pdf, 60, "Invoice", align="R")
    pdf.ln(9)
    pdf.text_font("", 9)
    if inv.supplier_tax_id:
        _cell(pdf, 120, f"Supplier tax registration: {inv.supplier_tax_id}")
        pdf.ln(_ROW)
    pdf.ln(4)

    _label_value(pdf, 15, "Bill No.", inv.invoice_number)
    _label_value(pdf, 15, "Dated", format_date_long(inv.invoice_date))
    _label_value(pdf, 15, "Purchase Order", inv.po_ref)
    if inv.service_period:
        _label_value(pdf, 15, "Service period", inv.service_period)
    pdf.ln(4)

    widths = (22, 74, 18, 26, 16, 24)
    aligns = "LLRRRR"
    pdf.text_font("B", 8)
    _row(pdf, widths, ("Code", "Item", "Quantity", "Unit Price", "Tax", "Amount"), aligns, 0)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.text_font("", 8)
    for index, line in enumerate(inv.lines):
        cells = (
            line.item_code,
            line.description,
            str(line.qty),
            money[f"lines[{index}].unit_price"],
            format_rate(line.tax_rate),
            money[f"lines[{index}].line_net"],
        )
        _row(pdf, widths, cells, aligns, 0)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())

    pdf.ln(3)
    _totals(pdf, ("Taxable value", "Tax amount", "Amount payable"), money)
    _notes(pdf, inv)


def _render_t3(pdf: _Pdf, inv: Invoice, money: dict[str, str]) -> None:
    """GST-style layout: description before code, rate before quantity, other labels, and
    DD/MM/YYYY dates. Prints a per-line tax column."""
    pdf.text_font("B", 15)
    pdf.cell(0, 9, "SALES INVOICE", align="R", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.text_font("B", 12)
    _cell(pdf, 180, inv.supplier_name)
    pdf.ln(_ROW)
    pdf.text_font("", 9)
    if inv.supplier_tax_id:
        _cell(pdf, 180, f"GST Reg. No. {inv.supplier_tax_id}")
        pdf.ln(_ROW)
    pdf.ln(3)

    _label_value(pdf, 15, "Document No.", inv.invoice_number)
    _label_value(pdf, 15, "Date of Issue", format_date_slash(inv.invoice_date))
    _label_value(pdf, 15, "Customer PO", inv.po_ref)
    if inv.service_period:
        _label_value(pdf, 15, "Billing Period", inv.service_period)
    pdf.ln(4)

    widths = (9, 60, 20, 13, 13, 23, 24, 18)
    aligns = "LLLRRRRR"
    pdf.text_font("B", 8)
    headers = ("S.No", "Description", "Code", "Rate %", "Qty", "Unit Rate", "Taxable", "GST Amt")
    _row(pdf, widths, headers, aligns, 1)
    pdf.text_font("", 8)
    for index, line in enumerate(inv.lines):
        cells = (
            str(index + 1),
            line.description,
            line.item_code,
            format_rate(line.tax_rate),
            str(line.qty),
            money[f"lines[{index}].unit_price"],
            money[f"lines[{index}].line_net"],
            money.get(f"lines[{index}].line_tax", ""),
        )
        _row(pdf, widths, cells, aligns, 1)

    pdf.ln(3)
    _totals(pdf, ("Taxable Amount", "GST", "Invoice Total"), money)
    _notes(pdf, inv)


def _render_t4(pdf: _Pdf, inv: Invoice, money: dict[str, str]) -> None:
    """Statement layout: a totals box (total first) above the line items, descriptions wrapped
    over several lines, month-first dates, and no per-line tax."""
    pdf.text_font("B", 13)
    _cell(pdf, 120, inv.supplier_name)
    pdf.text_font("B", 11)
    _cell(pdf, 60, "Invoice / Bill of Supply", align="R")
    pdf.ln(8)
    pdf.text_font("", 9)
    if inv.supplier_tax_id:
        _cell(pdf, 120, f"Tax registration {inv.supplier_tax_id}")
        pdf.ln(_ROW)
    pdf.ln(3)

    top = pdf.get_y()
    _label_value(pdf, 15, "Reference", inv.invoice_number)
    _label_value(pdf, 15, "Issue date", format_date_month_first(inv.invoice_date))
    _label_value(pdf, 15, "Order reference", inv.po_ref)
    if inv.service_period:
        _label_value(pdf, 15, "Billing period", inv.service_period)
    bottom = pdf.get_y()

    pdf.set_y(top)
    labels = (("Amount due", "total", True), ("Net value", "subtotal", False))
    for label, name, bold in (*labels, ("GST total", "tax_total", False)):
        pdf.set_x(120)
        pdf.text_font("B" if bold else "", 9)
        _cell(pdf, 40, label, border=1)
        _cell(pdf, 35, money[name], align="R", border=1)
        pdf.ln(_ROW)
    pdf.set_y(max(bottom, pdf.get_y()))
    pdf.ln(5)

    widths = (22, 74, 14, 26, 14, 30)
    aligns = "LLRRRR"
    pdf.text_font("B", 8)
    _row(pdf, widths, ("Item", "Details", "Units", "Price", "GST", "Net amount"), aligns, 0)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.text_font("", 8)
    for index, line in enumerate(inv.lines):
        wrapped = wrap_words(pdf, line.description, widths[1])
        cells = (
            line.item_code,
            wrapped[0],
            str(line.qty),
            money[f"lines[{index}].unit_price"],
            format_rate(line.tax_rate),
            money[f"lines[{index}].line_net"],
        )
        _row(pdf, widths, cells, aligns, 0)
        for continuation in wrapped[1:]:
            pdf.set_x(15 + widths[0])
            _cell(pdf, widths[1], continuation)
            pdf.ln(_ROW)
            _check_page(pdf)
        pdf.ln(1)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    _notes(pdf, inv)


def _totals(pdf: _Pdf, labels: tuple[str, str, str], money: dict[str, str]) -> None:
    for label, name, bold in zip(
        labels, ("subtotal", "tax_total", "total"), (False, False, True), strict=True
    ):
        pdf.set_x(120)
        pdf.text_font("B" if bold else "", 9)
        _cell(pdf, 40, label)
        _cell(pdf, 35, money[name], align="R")
        pdf.ln(_ROW)


def _notes(pdf: _Pdf, inv: Invoice) -> None:
    if inv.notes:
        pdf.ln(6)
        pdf.text_font("I", 8)
        _cell(pdf, 180, inv.notes)
        pdf.ln(_ROW)
    _check_page(pdf)


_RENDERERS: dict[str, Callable[[_Pdf, Invoice, dict[str, str]], None]] = {
    "T1": _render_t1,
    "T2": _render_t2,
    "T3": _render_t3,
    "T4": _render_t4,
}


def render_pdf(
    invoice: Invoice,
    template: str,
    *,
    compress: bool = True,
    amount_format: AmountFormat = "template",
    fonts: FontSet = "core-helvetica",
) -> bytes:
    """Render to PDF bytes. ``compress=False`` keeps content streams readable for tests."""
    money = {a.field: a.text for a in printed_amounts(invoice, template, amount_format)}
    pdf = _new_pdf(compress, fonts)
    _RENDERERS[template](pdf, invoice, money)
    return bytes(pdf.output())
