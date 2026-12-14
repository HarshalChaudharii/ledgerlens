"""Amount-format variants (M2 step 7): only the printed money may differ between variants."""

import json
from decimal import Decimal
from pathlib import Path

import pytest

from ledgerlens.synthetic.amount_variants import (
    PLACEHOLDER,
    RANGES,
    VARIANTS,
    amount_range,
    generate_development,
    mask_amounts,
    pdf_text,
    verify_variants,
    write_variant_datasets,
)
from ledgerlens.synthetic.dataset import write_dataset
from ledgerlens.synthetic.formatting import format_ungrouped
from ledgerlens.synthetic.generator import generate
from ledgerlens.synthetic.render import AmountFormat, printed_amounts, render_pdf

REPO = Path(__file__).resolve().parents[3]
DATASETS = REPO / "evaluations" / "datasets" / "synthetic-invoices"


def test_ungrouped_format() -> None:
    assert format_ungrouped(Decimal("12345678.9")) == "12345678.90"
    assert format_ungrouped(Decimal("0")) == "0.00"


def test_default_render_is_byte_identical_to_the_template_style() -> None:
    for item in generate(20260313, 8):
        default = render_pdf(item.invoice, item.template)
        assert render_pdf(item.invoice, item.template, amount_format="template") == default
        own: AmountFormat = "indian" if item.template == "T1" else "western"
        assert render_pdf(item.invoice, item.template, amount_format=own) == default


def test_prototype_dataset_is_unchanged(tmp_path: Path) -> None:
    committed = json.loads((DATASETS / "v0-prototype" / "manifest.json").read_text("utf-8"))
    manifest = write_dataset(tmp_path / "v0", seed=20260313, count=8)
    assert manifest["dataset_sha256"] == committed["dataset_sha256"]
    assert committed["dataset_sha256"].startswith("2c96cc65")


def test_printed_amounts_are_what_the_pdf_prints() -> None:
    item = next(i for i in generate(5, 4) if i.template == "T2")
    for variant in VARIANTS:
        amounts = printed_amounts(item.invoice, item.template, variant)
        _, text = pdf_text(render_pdf(item.invoice, item.template, amount_format=variant))
        for amount in amounts:
            assert amount.text in text
        # T2 prints no per-line tax and puts "Rs. " before the totals only.
        assert not any(a.field.endswith("line_tax") for a in amounts)
        assert {a.field for a in amounts if a.text != a.number} == {
            "subtotal",
            "tax_total",
            "total",
        }


def test_unknown_amount_format_is_rejected() -> None:
    item = generate(1, 1)[0]
    with pytest.raises(ValueError, match="amount format"):
        render_pdf(item.invoice, item.template, amount_format="swiss")  # type: ignore[arg-type]


def test_mask_replaces_only_whole_known_figures() -> None:
    item = generate(1, 1)[0]
    amounts = printed_amounts(item.invoice, item.template, "indian")
    figure = amounts[0].number
    text = f"{figure} 9{figure} {figure}5 Qty 12 {figure}"
    masked, count = mask_amounts(text, amounts[:1])
    assert masked == f"{PLACEHOLDER} 9{figure} {figure}5 Qty 12 {PLACEHOLDER}"
    assert count == 2


def test_development_generation_is_deterministic_balanced_and_covered() -> None:
    first = generate_development(20261214, 6)
    assert first == generate_development(20261214, 6)
    assert sorted(i.template for i in first.invoices) == ["T1"] * 3 + ["T2"] * 3
    for item in first.invoices:
        values = printed_amounts(item.invoice, item.template, "indian")
        western = printed_amounts(item.invoice, item.template, "western")
        assert {amount_range(a.value) for a in values} == set(RANGES)
        assert any(i.number != w.number for i, w in zip(values, western, strict=True))
        codes = [line.item_code for line in item.invoice.lines]
        assert len(codes) == len(set(codes))  # gold-anchored field ids stay unique
    with pytest.raises(ValueError, match="even"):
        generate_development(1, 3)


def test_amount_ranges() -> None:
    assert amount_range(Decimal("999.99")) == "below_1k"
    assert amount_range(Decimal("1000.00")) == "1k_to_below_1lakh"
    assert amount_range(Decimal("99999.99")) == "1k_to_below_1lakh"
    assert amount_range(Decimal("100000.00")) == "1lakh_and_above"


def test_variants_differ_only_in_the_printed_amounts() -> None:
    item = generate_development(7, 2).invoices[0]
    rendered = {v: render_pdf(item.invoice, item.template, amount_format=v) for v in VARIANTS}
    verify_variants(item, rendered)  # passes: one page, identical text once amounts are masked
    for variant in VARIANTS:
        assert pdf_text(rendered[variant])[0] == 1


def test_a_variant_that_changes_anything_else_is_refused() -> None:
    item = generate_development(7, 2).invoices[0]
    rendered = {v: render_pdf(item.invoice, item.template, amount_format=v) for v in VARIANTS}
    other_po = item.invoice.model_copy(update={"po_ref": "PO-9999"})
    rendered["western"] = render_pdf(other_po, item.template, amount_format="western")
    with pytest.raises(ValueError, match="differ outside the printed amounts"):
        verify_variants(item, rendered)
    # A changed amount is caught too: its figure is no longer the known printed string.
    line = item.invoice.lines[0].model_copy(update={"unit_price": Decimal("1.11")})
    changed = item.invoice.model_copy(update={"lines": (line, *item.invoice.lines[1:])})
    rendered["western"] = render_pdf(changed, item.template, amount_format="western")
    with pytest.raises(ValueError):
        verify_variants(item, rendered)


def test_variant_datasets_are_written_two_sided(tmp_path: Path) -> None:
    manifest = write_variant_datasets(tmp_path / "dev", seed=11, count=2)
    assert set(manifest["variants"]) == set(VARIANTS)
    assert len(set(manifest["variants"].values())) == 3
    for variant in VARIANTS:
        sub = json.loads((tmp_path / "dev" / variant / "manifest.json").read_text("utf-8"))
        assert sub["split"] == "development"
        assert [d["id"] for d in sub["documents"]] == manifest["base_ids"]  # stable base ids
        truth = json.loads(
            (tmp_path / "dev" / variant / "ground_truth" / "doc-0001.json").read_text("utf-8")
        )
        assert truth["amount_format"] == variant
        assert truth["printed_amounts"]
    with pytest.raises(FileExistsError):
        write_variant_datasets(tmp_path / "dev", seed=11, count=2)


def test_committed_development_dataset_reproduces(tmp_path: Path) -> None:
    committed = json.loads((DATASETS / "dev-amount-format-v1" / "manifest.json").read_text("utf-8"))
    manifest = write_variant_datasets(
        tmp_path / "dev", seed=committed["seed"], count=committed["count"]
    )
    assert manifest == committed
    assert committed["split"] == "development"
    assert committed["seed"] != 20260313  # not the prototype's seed
