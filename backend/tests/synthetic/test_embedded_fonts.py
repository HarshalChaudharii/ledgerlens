"""Embedded Liberation Sans rendering for future datasets (ADR-0007), and font integrity."""

import hashlib
import json
import random
import shutil
import subprocess
import sys
from collections.abc import Mapping
from pathlib import Path

import pytest

import ledgerlens.synthetic.extraction_dataset as extraction_dataset
import ledgerlens.synthetic.render as render
from ledgerlens.extraction.schema import Invoice
from ledgerlens.synthetic.amount_variants import pdf_text
from ledgerlens.synthetic.extraction_dataset import FORMATS, Cell, Design, plan, write
from ledgerlens.synthetic.generator import draw_invoice
from ledgerlens.synthetic.render import (
    EMBEDDED_FONTS,
    FONT_DIR,
    FontIntegrityError,
    FontSet,
    render_pdf,
    verify_embedded_fonts,
)
from tests.synthetic.pdfium_fonts import NO_SYSTEM_FONTS_PRELUDE, used_fonts
from tests.synthetic.test_extraction_dataset import _check_written

TEMPLATES = ("T1", "T2", "T3", "T4")
EMBEDDED: FontSet = "embedded-liberation-sans"
# A small embedded design, for tests only: never written to evaluations/.
TEST_DESIGN = Design(
    name="test-embedded",
    split="test",
    seed=7,
    templates=TEMPLATES,
    cells={(t, f): 1 for t in TEMPLATES for f in FORMATS},
    quality_cycle=("digital", "clean_scan", "degraded_scan"),
    fonts=EMBEDDED,
)


def _invoice(template: str, *, notes: bool, seed: int = 11) -> Invoice:
    rng = random.Random(seed)  # noqa: S311 - synthetic test data
    while True:
        invoice, _ = draw_invoice(rng, template)
        if bool(invoice.notes) == notes:
            return invoice


# --- the pinned files -------------------------------------------------------------------------


def test_pinned_font_files_are_present_and_licensed() -> None:
    paths = verify_embedded_fonts()
    assert {path.name for path in paths.values()} == {
        "LiberationSans-Regular.ttf",
        "LiberationSans-Bold.ttf",
        "LiberationSans-Italic.ttf",
    }
    for path in paths.values():
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        assert digest in (FONT_DIR / "README.md").read_text("utf-8")  # documented provenance
    assert "SIL OPEN FONT LICENSE Version 1.1" in (FONT_DIR / "LICENSE").read_text("utf-8")


@pytest.fixture
def tampered(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A font directory whose Bold file differs by one byte, installed as the renderer's."""
    directory = tmp_path / "fonts"
    shutil.copytree(FONT_DIR, directory)
    bold = directory / EMBEDDED_FONTS["B"][0]
    data = bytearray(bold.read_bytes())
    data[-1] ^= 0xFF
    bold.write_bytes(bytes(data))
    monkeypatch.setattr(render, "FONT_DIR", directory)
    return directory


def test_a_changed_or_missing_font_is_refused(tampered: Path) -> None:
    with pytest.raises(FontIntegrityError, match=r"LiberationSans-Bold\.ttf"):
        verify_embedded_fonts()
    with pytest.raises(FontIntegrityError, match="Bold"):
        render_pdf(_invoice("T1", notes=False), "T1", fonts=EMBEDDED)
    shutil.copyfile(FONT_DIR / EMBEDDED_FONTS["B"][0], tampered / EMBEDDED_FONTS["B"][0])
    verify_embedded_fonts()  # restored
    (tampered / EMBEDDED_FONTS["I"][0]).unlink()
    with pytest.raises(FontIntegrityError, match="cannot read"):
        verify_embedded_fonts()
    # FontIntegrityError must never be mistaken for a redrawable layout overflow
    assert not issubclass(FontIntegrityError, ValueError)


def test_a_font_failure_stops_generation_before_any_redraw(
    tampered: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    draws: list[str] = []

    def counting_draw(rng: random.Random, template: str) -> tuple[object, object]:
        draws.append(template)
        return draw_invoice(rng, template)

    monkeypatch.setattr(extraction_dataset, "draw_invoice", counting_draw)
    with pytest.raises(FontIntegrityError):
        plan(TEST_DESIGN)
    assert draws == []  # refused before the first draw

    # even inside the redraw loop (bypassing that early check), one draw, never 1,000
    cell = Cell("T1", "indian", "digital")
    with pytest.raises(FontIntegrityError):
        extraction_dataset._fitting_invoice(random.Random(1), cell, "doc-0001", EMBEDDED)  # noqa: S311
    assert draws == ["T1"]


# --- embedded rendering -----------------------------------------------------------------------


@pytest.mark.parametrize("template", TEMPLATES)
def test_embedded_pdf_embeds_every_font_and_prints_the_same_text(template: str) -> None:
    invoice = _invoice(template, notes=True)
    core = render_pdf(invoice, template, amount_format="indian")
    embedded = render_pdf(invoice, template, amount_format="indian", fonts=EMBEDDED)
    fonts = used_fonts(embedded)
    assert fonts and all(f.embedded and f.family == "Liberation Sans" for f in fonts.values())
    # regular, bold and italic (the notes) are all used, and all embedded
    subsets = {name.split("+", 1)[-1] for name in fonts}  # "ABCDEF+Name": a subset prefix
    assert subsets == {"LiberationSans", "LiberationSansBold", "LiberationSansItalic"}
    assert pdf_text(embedded) == pdf_text(core)
    assert b"/FontFile2" in embedded and b"/FontFile2" not in core


_RENDER_CHILD = """
import hashlib, json, sys
from ledgerlens.extraction.schema import Invoice
from ledgerlens.synthetic.render import render_pdf
from ledgerlens.synthetic.scan import ScanParams, rasterise, scan_pdf
from tests.synthetic.pdfium_fonts import used_fonts
cases = json.loads(sys.stdin.read())
out = {}
for key, (invoice, template, fonts) in cases.items():
    pdf = render_pdf(Invoice.model_validate(invoice), template, fonts=fonts)
    image = rasterise(pdf, 200)
    out[key] = {
        "raster": hashlib.sha256(image.tobytes()).hexdigest(),
        "scan": hashlib.sha256(scan_pdf(pdf, ScanParams("clean_scan", 200, 90))).hexdigest(),
        "fonts": sorted(f"{n}={f.family}" for n, f in used_fonts(pdf).items()),
    }
print(json.dumps(out))
"""


def _render_in_child(cases: Mapping[str, object], *, hide_system_fonts: bool) -> dict[str, dict]:  # type: ignore[type-arg]
    script = (NO_SYSTEM_FONTS_PRELUDE if hide_system_fonts else "") + _RENDER_CHILD
    child = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-c", script],
        input=json.dumps(cases),
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
        cwd=Path(__file__).resolve().parents[2],  # backend/, so `tests` is importable
    )
    result: dict[str, dict] = json.loads(child.stdout)  # type: ignore[type-arg]
    return result


def test_embedded_pixels_do_not_depend_on_system_fonts() -> None:
    """The same embedded PDF rasterises identically whether PDFium may use the host's fonts
    or none at all: no glyph comes from the host (ADR-0007)."""
    cases = {
        template: [_invoice(template, notes=True).model_dump(mode="json"), template, EMBEDDED]
        for template in TEMPLATES
    }
    with_fonts = _render_in_child(cases, hide_system_fonts=False)
    without = _render_in_child(cases, hide_system_fonts=True)
    assert with_fonts == without
    assert all("Liberation Sans" in f for case in without.values() for f in case["fonts"])


def test_the_reference_guard_detects_a_host_without_the_reference_fonts() -> None:
    """With system fonts hidden, PDFium falls back to its built-in font: the reference_env
    test must then report that this is not the reference environment (it fails, never skips)."""
    script = (
        NO_SYSTEM_FONTS_PRELUDE
        + "from tests.synthetic.test_extraction_dataset import _reference_environment_problems\n"
        + "print('|'.join(_reference_environment_problems()))\n"
    )
    child = subprocess.run(  # noqa: S603 - our own interpreter and a fixed script
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        check=True,
        timeout=300,
        cwd=Path(__file__).resolve().parents[2],
    )
    problems = child.stdout.strip()
    assert "Helvetica" in problems and "not Arial" in problems


def test_an_embedded_dataset_writes_rendering_provenance(tmp_path: Path) -> None:
    manifest = write(tmp_path / "embedded", TEST_DESIGN)
    assert manifest["rendering"] == {
        "fonts": EMBEDDED,
        "font_files_sha256": {name: digest for name, digest in EMBEDDED_FONTS.values()},
    }
    assert manifest["design"]["templates"] == list(TEMPLATES)
    assert _check_written(tmp_path / "embedded") == manifest
    for entry in manifest["documents"]:
        if entry["quality"] == "digital":
            document = (tmp_path / "embedded" / entry["document"]).read_bytes()
            assert all(f.embedded for f in used_fonts(document).values())
