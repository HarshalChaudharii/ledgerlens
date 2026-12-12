"""Render a ground-truth invoice to a digital PDF (with a text layer) in one of two templates.

Rendering is byte-reproducible: the creation date is fixed and no other varying metadata is
written. Core PDF fonts are Latin-1 only, so amounts are labelled "INR" / "Rs." rather than with
the rupee sign.
"""

from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from ledgerlens.extraction.schema import Invoice
from ledgerlens.synthetic.formatting import (
    format_date_dmy,
    format_date_long,
    format_indian,
    format_rate,
    format_western,
)

_FIXED_DATE = datetime(2026, 1, 1, tzinfo=UTC)
_ROW = 6.0
Border = Literal[0, 1]


def _new_pdf(compress: bool) -> FPDF:
    pdf = FPDF(orientation="P", unit="mm", format="A4")
    pdf.set_creation_date(_FIXED_DATE)
    pdf.set_compression(compress)
    pdf.set_margins(15, 15, 15)
    pdf.set_auto_page_break(auto=False)
    pdf.add_page()
    return pdf


def _cell(pdf: FPDF, width: float, text: str, *, align: str = "L", border: Border = 0) -> None:
    # The ground truth must equal what is printed, so text that would overflow is an error,
    # never silently clipped.
    if pdf.get_string_width(text) > width - 2:
        raise ValueError(f"text does not fit a {width} mm cell: {text!r}")
    pdf.cell(width, _ROW, text, border=border, align=align)


def _row(
    pdf: FPDF, widths: Sequence[float], cells: Sequence[str], aligns: str, border: Border
) -> None:
    for width, text, align in zip(widths, cells, aligns, strict=True):
        _cell(pdf, width, text, align=align, border=border)
    pdf.ln(_ROW)


def _label_value(pdf: FPDF, x: float, label: str, value: str) -> None:
    pdf.set_x(x)
    pdf.set_font("Helvetica", "B", 9)
    _cell(pdf, 32, label)
    pdf.set_font("Helvetica", "", 9)
    _cell(pdf, 55, value)
    pdf.ln(_ROW)


def _render_t1(pdf: FPDF, inv: Invoice) -> None:
    """Classic layout: Indian digit grouping, DD-MM-YYYY dates, a per-line tax column."""
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, "TAX INVOICE", align="C", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)

    top = pdf.get_y()
    pdf.set_font("Helvetica", "B", 11)
    _cell(pdf, 95, inv.supplier_name)
    pdf.ln(_ROW)
    pdf.set_font("Helvetica", "", 9)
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
    pdf.set_font("Helvetica", "B", 8)
    _row(
        pdf,
        widths,
        ("#", "Item Code", "Description", "Qty", "Rate", "Tax %", "Net", "Tax"),
        aligns,
        1,
    )
    pdf.set_font("Helvetica", "", 8)
    for number, line in enumerate(inv.lines, start=1):
        tax = format_indian(line.line_tax) if line.line_tax is not None else ""
        cells = (
            str(number),
            line.item_code,
            line.description,
            str(line.qty),
            format_indian(line.unit_price),
            format_rate(line.tax_rate),
            format_indian(line.line_net),
            tax,
        )
        _row(pdf, widths, cells, aligns, 1)

    pdf.ln(3)
    _totals(pdf, inv, ("Subtotal", "Tax", "Total (INR)"), format_indian)
    _notes(pdf, inv)


def _render_t2(pdf: FPDF, inv: Invoice) -> None:
    """Modern layout: western grouping with "Rs.", long dates, no per-line tax."""
    pdf.set_font("Helvetica", "B", 14)
    _cell(pdf, 120, inv.supplier_name)
    pdf.set_font("Helvetica", "B", 20)
    _cell(pdf, 60, "Invoice", align="R")
    pdf.ln(9)
    pdf.set_font("Helvetica", "", 9)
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
    pdf.set_font("Helvetica", "B", 8)
    _row(pdf, widths, ("Code", "Item", "Quantity", "Unit Price", "Tax", "Amount"), aligns, 0)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())
    pdf.set_font("Helvetica", "", 8)
    for line in inv.lines:
        cells = (
            line.item_code,
            line.description,
            str(line.qty),
            format_western(line.unit_price),
            format_rate(line.tax_rate),
            format_western(line.line_net),
        )
        _row(pdf, widths, cells, aligns, 0)
    pdf.line(15, pdf.get_y(), 195, pdf.get_y())

    pdf.ln(3)
    _totals(
        pdf,
        inv,
        ("Taxable value", "Tax amount", "Amount payable"),
        lambda amount: f"Rs. {format_western(amount)}",
    )
    _notes(pdf, inv)


def _totals(
    pdf: FPDF,
    inv: Invoice,
    labels: tuple[str, str, str],
    fmt: Callable[[Decimal], str],
) -> None:
    for label, amount, bold in zip(
        labels, (inv.subtotal, inv.tax_total, inv.total), (False, False, True), strict=True
    ):
        pdf.set_x(120)
        pdf.set_font("Helvetica", "B" if bold else "", 9)
        _cell(pdf, 40, label)
        _cell(pdf, 35, fmt(amount), align="R")
        pdf.ln(_ROW)


def _notes(pdf: FPDF, inv: Invoice) -> None:
    if inv.notes:
        pdf.ln(6)
        pdf.set_font("Helvetica", "I", 8)
        _cell(pdf, 180, inv.notes)
        pdf.ln(_ROW)


_RENDERERS = {"T1": _render_t1, "T2": _render_t2}


def render_pdf(invoice: Invoice, template: str, *, compress: bool = True) -> bytes:
    """Render to PDF bytes. ``compress=False`` keeps content streams readable for tests."""
    try:
        renderer = _RENDERERS[template]
    except KeyError:
        raise ValueError(f"unknown template {template!r}") from None
    pdf = _new_pdf(compress)
    renderer(pdf, invoice)
    return bytes(pdf.output())
