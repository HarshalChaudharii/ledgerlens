"""M2 step 8 data: templates T3/T4, seeded scans, and the tuning/development datasets."""

import hashlib
import io
import json
import random
import subprocess
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from fpdf import FPDF
from PIL import Image

from ledgerlens.evaluation.harness import load_dataset
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import validate_raw
from ledgerlens.synthetic.amount_variants import pdf_text
from ledgerlens.synthetic.extraction_dataset import DESIGNS, allocate, build, write
from ledgerlens.synthetic.formatting import format_date_month_first, format_date_slash
from ledgerlens.synthetic.generator import ALL_TEMPLATES, Expected, draw_invoice
from ledgerlens.synthetic.render import printed_amounts, render_pdf, wrap_words
from ledgerlens.synthetic.scan import (
    BLUR_RADIUS,
    CONTRAST,
    DEGRADED_JPEG_QUALITY,
    NOISE_AMPLITUDE,
    ROTATION_DEGREES,
    ScanParams,
    draw_params,
    jpeg_bytes,
    rasterise,
    scan_image,
    scan_pdf,
)

REPO = Path(__file__).resolve().parents[3]
DATASETS = REPO / "evaluations" / "datasets" / "synthetic-invoices"

DEGRADED = ScanParams(
    quality="degraded_scan",
    dpi=200,
    jpeg_quality=55,
    rotation_degrees=-1.2,
    blur_radius=0.7,
    contrast=0.8,
    noise_amplitude=30,
    noise_seed=12345,
)


def _rng(seed: int) -> random.Random:
    return random.Random(seed)  # noqa: S311 - synthetic test data, not security-sensitive


def _invoice(template: str, seed: int = 4, min_lines: int = 1) -> tuple[Invoice, Expected]:
    rng = _rng(seed)
    while True:
        invoice, expected = draw_invoice(rng, template)
        if len(invoice.lines) >= min_lines:
            return invoice, expected


# --- templates ------------------------------------------------------------------------------


def test_dates_are_formatted_locale_independently() -> None:
    assert format_date_slash(date(2026, 3, 9)) == "09/03/2026"
    assert format_date_month_first(date(2026, 3, 9)) == "March 9, 2026"


def test_per_line_tax_and_long_descriptions_follow_the_template() -> None:
    rng = _rng(8)
    for _ in range(30):
        for template in ALL_TEMPLATES:
            invoice, expected = draw_invoice(rng, template)
            has_line_tax = {line.line_tax is not None for line in invoice.lines}
            assert has_line_tax == ({True} if template in ("T1", "T3") else {False})
            if template in ("T1", "T3"):
                assert expected.tax_method == "per_line"
            longest = max(len(line.description) for line in invoice.lines)
            assert (longest > 60) == (template == "T4"), (template, longest)


def test_unknown_template_is_rejected_by_the_generator() -> None:
    with pytest.raises(ValueError, match="unknown template"):
        draw_invoice(_rng(1), "T9")


@pytest.mark.parametrize("template", ["T3", "T4"])
@pytest.mark.parametrize("amount_format", ["indian", "western"])
def test_new_templates_print_exactly_the_ground_truth(template: str, amount_format: str) -> None:
    invoice, _ = _invoice(template, min_lines=4)
    document = render_pdf(invoice, template, amount_format=amount_format)  # type: ignore[arg-type]
    pages, text = pdf_text(document)

    assert pages == 1
    for amount in printed_amounts(invoice, template, amount_format):  # type: ignore[arg-type]
        assert amount.text in text, amount
    flat = " ".join(text.split())
    for line in invoice.lines:
        assert line.item_code in text
        if template == "T3":
            assert line.description in text
    assert invoice.invoice_number in text and invoice.po_ref in text
    if template == "T3":
        assert format_date_slash(invoice.invoice_date) in text
    else:
        assert format_date_month_first(invoice.invoice_date) in text
        # every word of each wrapped description is printed, in order
        for line in invoice.lines:
            assert all(word in flat for word in line.description.split())


def test_t4_wraps_descriptions_without_changing_them() -> None:
    invoice, _ = _invoice("T4", min_lines=3)
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", "", 8)
    for line in invoice.lines:
        wrapped = wrap_words(pdf, line.description, 74)
        assert " ".join(wrapped) == line.description
        assert len(wrapped) >= 2
        assert all(pdf.get_string_width(part) <= 72 for part in wrapped)
    with pytest.raises(ValueError, match="single spaces"):
        wrap_words(pdf, "two  spaces", 74)


def test_t4_prints_its_totals_before_the_lines() -> None:
    invoice, _ = _invoice("T4")
    fields = [a.field for a in printed_amounts(invoice, "T4", "western")]
    assert fields[:3] == ["total", "subtotal", "tax_total"]
    assert all(f.startswith("lines[") for f in fields[3:])


# --- scans ----------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def digital() -> bytes:
    invoice, _ = _invoice("T1", min_lines=5)
    return render_pdf(invoice, "T1", amount_format="indian")


def test_scan_pdf_has_no_text_layer_and_embeds_only_the_jpeg(digital: bytes) -> None:
    for params in (draw_params("clean_scan", _rng(1)), DEGRADED):
        document = scan_pdf(digital, params)
        pages, text = pdf_text(document)
        assert pages == 1
        assert text.strip() == ""
        assert b"/Font" not in document
        image = scan_image(digital, params)
        assert jpeg_bytes(image, params.jpeg_quality, params.dpi) in document


def test_rotation_never_clips_the_page(digital: bytes) -> None:
    def dark(image: Image.Image) -> tuple[int, tuple[int, int, int, int]]:
        mask = image.point(lambda v: 255 if v < 100 else 0)
        box = mask.getbbox()
        assert box is not None
        return sum(mask.histogram()[255:]), box

    clean_count, _ = dark(rasterise(digital, 200))
    steepest = ScanParams("degraded_scan", 200, 95, rotation_degrees=-ROTATION_DEGREES[1])
    for params in (steepest, DEGRADED):
        scanned = scan_image(digital, params)
        count, (left, top, right, bottom) = dark(scanned)
        width, height = scanned.size
        assert scanned.size > rasterise(digital, 200).size  # the canvas grew for the rotation
        margin = 50  # px at 200 dpi: the 15 mm page margin minus what the rotation moves
        assert left > margin and top > margin
        assert right < width - margin and bottom < height - margin
        if params is steepest:  # rotation alone keeps the ink (blur and contrast thin it)
            assert 0.85 < count / clean_count < 1.15


def test_degradation_parameters_are_drawn_within_their_ranges() -> None:
    rng = _rng(3)
    assert draw_params("clean_scan", rng) == ScanParams("clean_scan", 200, 90)
    assert rng.random() == _rng(3).random()  # a clean scan consumes no randomness
    for seed in range(40):
        p = draw_params("degraded_scan", _rng(seed))
        assert ROTATION_DEGREES[0] - 0.01 <= abs(p.rotation_degrees) <= ROTATION_DEGREES[1]
        assert BLUR_RADIUS[0] - 0.01 <= p.blur_radius <= BLUR_RADIUS[1] + 0.01
        assert CONTRAST[0] - 0.01 <= p.contrast <= CONTRAST[1] + 0.01
        assert NOISE_AMPLITUDE[0] <= p.noise_amplitude <= NOISE_AMPLITUDE[1]
        assert DEGRADED_JPEG_QUALITY[0] <= p.jpeg_quality <= DEGRADED_JPEG_QUALITY[1]


def test_noise_depends_only_on_its_seed(digital: bytes) -> None:
    random.seed(1)
    first = scan_pdf(digital, DEGRADED)
    random.seed(2)  # global random state must not matter
    assert scan_pdf(digital, DEGRADED) == first
    other = ScanParams(**{**DEGRADED.to_json(), "noise_seed": 54321})
    assert scan_pdf(digital, other) != first


_CHILD = """
import hashlib, random, sys
from ledgerlens.synthetic.generator import draw_invoice
from ledgerlens.synthetic.render import render_pdf
from ledgerlens.synthetic.scan import ScanParams, scan_pdf
rng = random.Random(4)
while True:
    invoice, _ = draw_invoice(rng, "T1")
    if len(invoice.lines) >= 5:
        break
params = ScanParams("degraded_scan", 200, 55, -1.2, 0.7, 0.8, 30, 12345)
digital = render_pdf(invoice, "T1", amount_format="indian")
print(hashlib.sha256(scan_pdf(digital, params)).hexdigest())
"""


def test_scans_reproduce_in_a_separate_process(digital: bytes) -> None:
    here = hashlib.sha256(scan_pdf(digital, DEGRADED)).hexdigest()
    child = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-c", _CHILD],
        capture_output=True,
        text=True,
        check=True,
        env=None,
        timeout=120,
    )
    assert child.stdout.strip() == here


# --- datasets -------------------------------------------------------------------------------


def test_designs_match_the_approved_distribution() -> None:
    dev = allocate(DESIGNS["development"])
    assert Counter(c.template for c in dev) == {"T1": 13, "T2": 13, "T3": 12, "T4": 12}
    assert Counter(c.amount_format for c in dev) == {"indian": 25, "western": 25}
    assert Counter(c.quality for c in dev) == {
        "digital": 30,
        "clean_scan": 10,
        "degraded_scan": 10,
    }
    assert Counter((c.template, c.amount_format) for c in dev) == {
        ("T1", "indian"): 7,
        ("T1", "western"): 6,
        ("T2", "indian"): 6,
        ("T2", "western"): 7,
        ("T3", "indian"): 6,
        ("T3", "western"): 6,
        ("T4", "indian"): 6,
        ("T4", "western"): 6,
    }
    # every (template, format) cell has at least one document of each quality
    for template in ALL_TEMPLATES:
        for amount_format in ("indian", "western"):
            qualities = {
                c.quality for c in dev if (c.template, c.amount_format) == (template, amount_format)
            }
            assert qualities == {"digital", "clean_scan", "degraded_scan"}

    tuning = allocate(DESIGNS["tuning"])
    assert len(tuning) == 16
    assert Counter(c.quality for c in tuning) == {
        "digital": 8,
        "clean_scan": 4,
        "degraded_scan": 4,
    }
    for template in ALL_TEMPLATES:
        assert Counter(c.quality for c in tuning if c.template == template) == {
            "digital": 2,
            "clean_scan": 1,
            "degraded_scan": 1,
        }
    assert DESIGNS["tuning"].seed != DESIGNS["development"].seed


def test_ids_do_not_reveal_the_cell() -> None:
    built = build(DESIGNS["tuning"])
    order = [(b.cell.template, b.cell.amount_format, b.cell.quality) for b in built]
    fixed = [(c.template, c.amount_format, c.quality) for c in allocate(DESIGNS["tuning"])]
    assert order != fixed and sorted(order) == sorted(fixed)
    # no id parity -> template mapping, as the prototype's alternation had
    by_parity = {
        parity: {b.cell.template for i, b in enumerate(built) if i % 2 == parity}
        for parity in (0, 1)
    }
    assert by_parity[0] == by_parity[1] == set(ALL_TEMPLATES)


def _check_written(root: Path) -> dict[str, Any]:
    manifest: dict[str, Any] = json.loads((root / "manifest.json").read_text("utf-8"))
    dataset = load_dataset(root)  # harness-compatible
    assert len(dataset.documents) == manifest["count"]
    assert sorted(p.name for p in (root / "documents").iterdir()) == [
        f"doc-{i:04d}.pdf" for i in range(1, manifest["count"] + 1)
    ]
    for entry in manifest["documents"]:
        document = (root / entry["document"]).read_bytes()
        truth = json.loads((root / entry["ground_truth"]).read_text("utf-8"))
        assert hashlib.sha256(document).hexdigest() == entry["document_sha256"]
        assert truth["template"] == entry["template"]
        assert truth["quality"] == entry["quality"]
        assert truth["amount_format"] == entry["amount_format"]
        parsed, result = validate_raw(truth["invoice"])
        assert parsed is not None
        assert result.outcome == truth["expected"]["validation_outcome"]
        # the ground truth is exactly what the (digital source of the) document prints
        digital = render_pdf(parsed, entry["template"], amount_format=entry["amount_format"])
        assert hashlib.sha256(digital).hexdigest() == entry["digital_source_sha256"]
        _, text = pdf_text(document)
        if entry["quality"] == "digital":
            assert document == digital
            for amount in truth["printed_amounts"]:
                assert amount["text"] in text
        else:
            assert text.strip() == "" and b"/Font" not in document
            assert entry["scan"]["quality"] == entry["quality"]
            with Image.open(io.BytesIO(scan_image_bytes(document))) as image:
                assert image.mode == "L"
    return manifest


def scan_image_bytes(document: bytes) -> bytes:
    """The embedded JPEG of an image-only PDF (between its SOI and EOI markers)."""
    start = document.index(b"\xff\xd8\xff")
    end = document.rindex(b"\xff\xd9") + 2
    return document[start:end]


def test_written_dataset_is_two_sided_and_reproducible(tmp_path: Path) -> None:
    first = write(tmp_path / "a", DESIGNS["tuning"])
    assert _check_written(tmp_path / "a") == first
    with pytest.raises(FileExistsError):
        write(tmp_path / "a", DESIGNS["tuning"])


@pytest.mark.parametrize(
    ("name", "config", "prefix"),
    [
        ("tuning-extraction-v1", "tuning", "b80976fb"),
        ("dev-extraction-v1", "development", "10dd64f4"),
    ],
)
def test_committed_datasets_reproduce(tmp_path: Path, name: str, config: str, prefix: str) -> None:
    committed = json.loads((DATASETS / name / "manifest.json").read_text("utf-8"))
    rebuilt = write(tmp_path / name, DESIGNS[config])
    assert committed["dataset_sha256"].startswith(prefix)
    # environment() may legitimately differ (e.g. a patch-level Python); the bytes may not
    assert rebuilt["dataset_sha256"] == committed["dataset_sha256"]
    assert {k: v for k, v in rebuilt.items() if k != "environment"} == {
        k: v for k, v in committed.items() if k != "environment"
    }
    _check_written(DATASETS / name)
