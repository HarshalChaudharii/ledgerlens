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
from ledgerlens.synthetic.dataset import dataset_fingerprint
from ledgerlens.synthetic.extraction_dataset import (
    DESIGNS,
    FROZEN_CORE_FONT_DESIGNS,
    Design,
    allocate,
    build,
    ground_truth_bytes,
    manifest_header,
    plan,
    planned_entry,
    write,
)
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
    image_pdf,
    jpeg_bytes,
    rasterise,
    scan_image,
    scan_pdf,
)
from tests.synthetic.pdfium_fonts import used_fonts

REPO = Path(__file__).resolve().parents[3]
DATASETS = REPO / "evaluations" / "datasets" / "synthetic-invoices"

# The frozen v1 datasets: full fingerprints, pinned (ADR-0007).
V1_FINGERPRINTS = {
    "tuning-extraction-v1": "b80976fbbe827b91ee4f1e987ed8509db5b8d7ac2751f12d0290f98c31239bbc",
    "dev-extraction-v1": "10dd64f48ef0f97841fca0b405fe980c853dcd30a33fc26a5062e5311bf58c09",
}
V1_CONFIGS = {"tuning-extraction-v1": "tuning", "dev-extraction-v1": "development"}
# The v1 reference environment: PDFium draws the non-embedded core fonts with Windows Arial 7.07.
REFERENCE_PDFIUM = "159.0.8149.0"
REFERENCE_FONTS = {
    "Helvetica": ("Arial", "edfbd22a3d088fc2f5d7c79b8c9c732df6dc878a60f0a80be0f92a3c7a634404"),
    "Helvetica-Bold": ("Arial", "4d59199834e7439c67ea4949407639961060b21b173833f566eb60ac6fd8f5af"),
    "Helvetica-Oblique": (
        "Arial",
        "4487a06c1b8de98deb0cab2c04a876cbc8f31b7e397dc1f2b2021c0746321d7c",
    ),
}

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
    assert DESIGNS["development"].templates == ("T1", "T2", "T3", "T4")
    # every (template, format) cell has at least one document of each quality
    for template in DESIGNS["development"].templates:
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
    assert DESIGNS["tuning"].templates == ("T1", "T2", "T3", "T4")
    for template in DESIGNS["tuning"].templates:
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
    assert by_parity[0] == by_parity[1] == set(DESIGNS["tuning"].templates)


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
        digital = render_pdf(
            parsed,
            entry["template"],
            amount_format=entry["amount_format"],
            fonts=manifest.get("rendering", {}).get("fonts", "core-helvetica"),
        )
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


# --- frozen v1 designs -----------------------------------------------------------------------

_FUTURE_TEMPLATES_CHILD = """
import json
from collections import Counter
import ledgerlens.synthetic.generator as generator
generator.ALL_TEMPLATES = (*generator.ALL_TEMPLATES, "T5", "T6")  # as if templates were added
from ledgerlens.synthetic.extraction_dataset import DESIGNS, allocate
print(json.dumps({
    name: [list(d.templates), sorted(Counter(c.template for c in allocate(d)).items())]
    for name, d in DESIGNS.items()
}))
"""


def test_adding_templates_to_the_generator_cannot_change_v1_designs() -> None:
    child = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-c", _FUTURE_TEMPLATES_CHILD],
        capture_output=True,
        text=True,
        check=True,
        timeout=120,
    )
    v1 = [["T1", "T2", "T3", "T4"]]
    assert json.loads(child.stdout) == {
        "development": [*v1, [["T1", 13], ["T2", 13], ["T3", 12], ["T4", 12]]],
        "tuning": [*v1, [["T1", 4], ["T2", 4], ["T3", 4], ["T4", 4]]],
    }


def test_a_design_must_use_exactly_its_own_templates() -> None:
    with pytest.raises(ValueError, match="exactly the design's templates"):
        Design(
            name="bad",
            split="test",
            seed=1,
            templates=("T1", "T2"),
            cells={("T1", "indian"): 1},
            quality_cycle=("digital",),
            fonts="embedded-liberation-sans",
        )


def test_only_the_frozen_v1_designs_use_non_embedded_fonts() -> None:
    assert set(V1_FINGERPRINTS) == FROZEN_CORE_FONT_DESIGNS
    for design in DESIGNS.values():
        expected = "core-helvetica" if design.name in FROZEN_CORE_FONT_DESIGNS else None
        assert design.fonts == (expected or "embedded-liberation-sans"), design.name


# --- v1 integrity: portable (no dependency on host fonts) -------------------------------------


@pytest.mark.parametrize("name", sorted(V1_FINGERPRINTS))
def test_committed_v1_dataset_is_intact_and_replans_exactly(name: str) -> None:
    """Everything except scan pixels regenerates byte for byte on any host; the committed scans
    are re-verified as wrappers of their own JPEGs. The full rebuild is the reference_env test."""
    root = DATASETS / name
    committed = json.loads((root / "manifest.json").read_text("utf-8"))
    files = {
        entry[key]: (root / entry[key]).read_bytes()
        for entry in committed["documents"]
        for key in ("document", "ground_truth")
    }
    fingerprint = dataset_fingerprint({path: _sha(data) for path, data in files.items()})
    assert committed["dataset_sha256"] == fingerprint == V1_FINGERPRINTS[name]

    design = DESIGNS[V1_CONFIGS[name]]
    planned = plan(design)
    assert manifest_header(design, planned) == {
        k: v
        for k, v in committed.items()
        if k not in ("environment", "dataset_sha256", "documents")
    }
    assert len(planned) == len(committed["documents"])
    for p, entry in zip(planned, committed["documents"], strict=True):
        # id, cell, attempts, digital source hash, ground-truth hash and scan parameters
        assert planned_entry(p) == {k: v for k, v in entry.items() if k != "document_sha256"}
        assert ground_truth_bytes(p) == files[entry["ground_truth"]]
        document = files[entry["document"]]
        if p.scan is None:
            assert document == p.digital
        else:
            jpeg = scan_image_bytes(document)
            with Image.open(io.BytesIO(jpeg)) as image:
                size = image.size
                assert image.mode == "L"
                assert image.info["dpi"] == (p.scan.dpi, p.scan.dpi)
            assert image_pdf(jpeg, size, p.scan.dpi) == document
    _check_written(root)


# --- v1 byte-exact regeneration: reference environment only ------------------------------------


def _reference_environment_problems() -> list[str]:
    """What differs from the environment the v1 scans were generated in."""
    import pypdfium2 as pdfium

    problems = []
    if not str(pdfium.PDFIUM_INFO).startswith(REFERENCE_PDFIUM):
        problems.append(f"PDFium is {pdfium.PDFIUM_INFO}, not {REFERENCE_PDFIUM}")
    invoice = next(i for i, _ in (_invoice("T1", seed=s) for s in range(50)) if i.notes)
    for name, font in used_fonts(render_pdf(invoice, "T1")).items():
        expected = REFERENCE_FONTS.get(name)
        if expected != (font.family, font.data_sha256):
            problems.append(
                f"PDFium draws {name} with {font.family} ({font.data_sha256[:12]}), "
                f"not {expected[0] if expected else '?'} "
                f"({expected[1][:12] if expected else '?'})"
            )
    return problems


@pytest.mark.reference_env
@pytest.mark.parametrize("name", sorted(V1_FINGERPRINTS))
def test_committed_datasets_reproduce(tmp_path: Path, name: str) -> None:
    problems = _reference_environment_problems()
    if problems:  # a failure, never a skip: this host cannot verify the v1 scans
        pytest.fail(
            "not the v1 reference environment (ADR-0007): "
            + "; ".join(problems)
            + ". v1 scans regenerate byte for byte only where PDFium draws the non-embedded "
            "Helvetica with Windows Arial 7.07. The portable v1 tests still apply here."
        )
    committed = json.loads((DATASETS / name / "manifest.json").read_text("utf-8"))
    rebuilt = write(tmp_path / name, DESIGNS[V1_CONFIGS[name]])
    assert committed["dataset_sha256"] == V1_FINGERPRINTS[name]
    # environment() may legitimately differ (e.g. a patch-level Python); the bytes may not
    assert rebuilt["dataset_sha256"] == committed["dataset_sha256"]
    assert {k: v for k, v in rebuilt.items() if k != "environment"} == {
        k: v for k, v in committed.items() if k != "environment"
    }
    _check_written(DATASETS / name)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()
