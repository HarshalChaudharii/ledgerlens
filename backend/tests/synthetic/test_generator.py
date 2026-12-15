"""Seeded generator, renderer and dataset layout."""

import json
from datetime import date
from decimal import ROUND_FLOOR, Decimal, localcontext
from pathlib import Path

import pytest

from ledgerlens.extraction.validation import validate_raw
from ledgerlens.synthetic.dataset import write_dataset
from ledgerlens.synthetic.formatting import (
    format_date_dmy,
    format_date_long,
    format_indian,
    format_rate,
    format_western,
)
from ledgerlens.synthetic.generator import generate
from ledgerlens.synthetic.render import render_pdf


@pytest.mark.parametrize(
    ("amount", "indian", "western"),
    [
        ("0.00", "0.00", "0.00"),
        ("999.50", "999.50", "999.50"),
        ("1000.00", "1,000.00", "1,000.00"),
        ("100000.00", "1,00,000.00", "100,000.00"),
        ("12345678.90", "1,23,45,678.90", "12,345,678.90"),
        ("25", "25.00", "25.00"),
    ],
)
def test_amount_formats(amount: str, indian: str, western: str) -> None:
    assert format_indian(Decimal(amount)) == indian
    assert format_western(Decimal(amount)) == western


@pytest.mark.parametrize(
    ("rate", "text"), [("0", "0%"), ("0.05", "5%"), ("0.18", "18%"), ("0.1825", "18.25%")]
)
def test_rate_format(rate: str, text: str) -> None:
    assert format_rate(Decimal(rate)) == text


def test_date_formats() -> None:
    assert format_date_dmy(date(2026, 3, 9)) == "09-03-2026"
    assert format_date_long(date(2026, 3, 9)) == "09 Mar 2026"


def test_generation_is_deterministic_per_seed() -> None:
    first = [(g.doc_id, g.template, g.invoice) for g in generate(7, 6)]
    again = [(g.doc_id, g.template, g.invoice) for g in generate(7, 6)]
    other = [(g.doc_id, g.template, g.invoice) for g in generate(8, 6)]

    assert first == again
    assert first != other


def test_generation_ignores_the_callers_decimal_context(tmp_path: Path) -> None:
    # Regression (GPT review of M2 step 2): seed 7 differed under precision 9 vs 28, because
    # half-paisa detection changed how many random draws were consumed.
    baseline = generate(seed=7, count=8)
    with localcontext() as ctx:
        ctx.prec = 9
        ctx.rounding = ROUND_FLOOR
        altered = generate(seed=7, count=8)
        manifest = write_dataset(tmp_path / "altered", seed=7, count=8)

    assert altered == baseline
    assert manifest == write_dataset(tmp_path / "default", seed=7, count=8)


def test_generator_expectations_agree_with_the_independent_validator() -> None:
    # The generator's arithmetic and the validator's are separate code; they must agree.
    items = generate(seed=1, count=200)
    for item in items:
        data = item.invoice.model_dump(mode="json", exclude_none=True)
        parsed, result = validate_raw(data)  # ground truth round-trips the strict schema
        assert parsed == item.invoice
        assert result.recomputed is not None
        assert result.outcome == item.expected.validation_outcome, (item.doc_id, result.issues)
        assert result.recomputed.subtotal == item.expected.subtotal
        assert result.recomputed.tax_total == item.expected.tax_total
        assert result.recomputed.total == item.expected.total

    # The data must actually exercise the rounding cases, not just allow them.
    outcomes = {g.expected.validation_outcome for g in items}
    assert outcomes == {"valid", "rounding_warning"}
    assert sum(1 for g in items if g.expected.half_paisa_lines) >= 50
    assert {g.expected.tax_method for g in items if g.template == "T1"} == {"per_line"}


def test_half_paisa_lines_round_up() -> None:
    for item in generate(seed=2, count=50):
        for index in item.expected.half_paisa_lines:
            line = item.invoice.lines[index]
            unrounded = line.line_net * line.tax_rate
            mils = unrounded * 1000  # e.g. 1039.6350 -> 1039635
            assert mils == mils.to_integral_value() and mils % 10 == 5
            if line.line_tax is not None:
                assert line.line_tax == unrounded + Decimal("0.005")  # half up, not half even


def test_optional_fields_vary() -> None:
    items = generate(seed=4, count=60)

    for field in ("supplier_tax_id", "service_period", "notes"):
        present = {getattr(g.invoice, field) is not None for g in items}
        assert present == {True, False}, field
    assert {len(g.invoice.lines) for g in items} == {1, 2, 3, 4, 5, 6}
    assert {line.tax_rate for g in items for line in g.invoice.lines} == {
        Decimal(r) for r in ("0", "0.05", "0.12", "0.18")
    }


def test_templates_alternate_and_only_t1_prints_line_tax() -> None:
    items = generate(seed=3, count=20)

    assert [g.template for g in items[:4]] == ["T1", "T2", "T1", "T2"]
    for g in items:
        has_line_tax = {line.line_tax is not None for line in g.invoice.lines}
        assert has_line_tax == ({True} if g.template == "T1" else {False})


def test_rendered_pdf_prints_the_ground_truth_values() -> None:
    for item in generate(seed=5, count=10):
        inv = item.invoice
        content = render_pdf(inv, item.template, compress=False)
        fmt = format_indian if item.template == "T1" else format_western
        date_text = (format_date_dmy if item.template == "T1" else format_date_long)(
            inv.invoice_date
        )

        total_text = fmt(inv.total) if item.template == "T1" else f"Rs. {fmt(inv.total)}"

        assert content.startswith(b"%PDF-")
        for expected in (inv.invoice_number, inv.po_ref, date_text, total_text):
            assert f"({expected})".encode() in content, (item.doc_id, expected)
        for line in inv.lines:
            assert f"({line.item_code})".encode() in content
            assert f"({fmt(line.line_net)})".encode() in content


def test_render_rejects_unknown_template() -> None:
    with pytest.raises(ValueError, match="unknown template"):
        render_pdf(generate(seed=1, count=1)[0].invoice, "T9")


def test_dataset_is_byte_reproducible_and_two_sided(tmp_path: Path) -> None:
    first = write_dataset(tmp_path / "a", seed=11, count=4)
    second = write_dataset(tmp_path / "b", seed=11, count=4)
    third = write_dataset(tmp_path / "c", seed=12, count=4)

    assert first == second
    assert first["dataset_sha256"] != third["dataset_sha256"]
    assert (tmp_path / "a/documents/doc-0001.pdf").read_bytes() == (
        tmp_path / "b/documents/doc-0001.pdf"
    ).read_bytes()

    documents = sorted(p.name for p in (tmp_path / "a/documents").iterdir())
    truths = sorted(p.name for p in (tmp_path / "a/ground_truth").iterdir())
    assert documents == [f"doc-000{i}.pdf" for i in range(1, 5)]  # neutral names only
    assert truths == [f"doc-000{i}.json" for i in range(1, 5)]

    manifest = json.loads((tmp_path / "a/manifest.json").read_text(encoding="utf-8"))
    assert manifest == first
    for entry in manifest["documents"]:
        truth = json.loads((tmp_path / "a" / entry["ground_truth"]).read_text(encoding="utf-8"))
        assert set(truth) == {"invoice", "expected"}
        assert validate_raw(truth["invoice"])[1].outcome == truth["expected"]["validation_outcome"]


def test_dataset_refuses_to_overwrite(tmp_path: Path) -> None:
    write_dataset(tmp_path, seed=1, count=1)

    with pytest.raises(FileExistsError):
        write_dataset(tmp_path, seed=1, count=1)


@pytest.mark.parametrize("count", [0, 1001])
def test_count_is_bounded(count: int) -> None:
    with pytest.raises(ValueError, match="count"):
        generate(seed=1, count=count)


def test_rate_format_ignores_the_callers_decimal_context() -> None:
    with localcontext() as ctx:
        ctx.prec = 3
        assert format_rate(Decimal("0.1825")) == "18.25%"
