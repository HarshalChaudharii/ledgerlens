"""Datasets for the development extraction comparison (M2 step 8): tuning and development.

    <out>/manifest.json                 seed, versions, design, per-document scorer metadata
    <out>/documents/doc-NNNN.pdf        runtime input: the only thing a system under test reads
    <out>/ground_truth/doc-NNNN.json    scorer only: values, printed strings, expectations

Every document is one invoice in one of four templates (T1-T4), printed with Indian or Western
digit grouping and delivered as a digital PDF (text layer), a clean scan or a moderately
degraded scan (image only, no text layer; see ``scan.py``). The template, amount format and
quality of each document are a design *cell*. The cells are fixed by a documented allocation
and then assigned to document ids by a seeded shuffle, so an id reveals nothing about its cell,
and no template, format or quality is visible to a system except through the document itself.
The manifest is scorer-side metadata: providers receive only document bytes.

Two configurations share one builder and never share a seed:

- ``tuning``: 16 invoices on which the rule-based baseline may be adjusted, then frozen;
- ``development``: 50 invoices, evaluated only after both approaches are frozen.

Determinism: one ``random.Random(seed)`` stream drives the shuffle and the invoices; each scan
takes its own stream seeded with ``"<seed>:<doc id>:scan"`` (string seeding is stable across
processes and independent of PYTHONHASHSEED). Generation runs in the generator's fixed Decimal
context. An invoice that would not fit its template (a cell overflow or a second page, raised
as ``LayoutError``) is redrawn; the attempts are recorded. Any other error stops generation: in
particular a pinned-font failure (``FontIntegrityError``) is checked before the first draw.

Frozen designs: each design lists its own templates and cells. Neither depends on the
generator's ``ALL_TEMPLATES``, so adding a template later cannot change an existing dataset. The
v1 designs render with the non-embedded core Helvetica, and their scans therefore depend on the
host's fonts (ADR-0007). Every new design must embed the pinned fonts.

    uv run python -m ledgerlens.synthetic.extraction_dataset --config development --out <dir>
"""

import argparse
import platform
import random
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium
from PIL import features

from ledgerlens.extraction.schema import Invoice
from ledgerlens.synthetic.dataset import (
    DOCUMENTS_DIR,
    GENERATOR_VERSION,
    GROUND_TRUTH_DIR,
    dataset_fingerprint,
    json_bytes,
    sha256_hex,
)
from ledgerlens.synthetic.generator import (
    Expected,
    GeneratedInvoice,
    draw_invoice,
)
from ledgerlens.synthetic.render import (
    EMBEDDED_FONTS,
    FontSet,
    LayoutError,
    printed_amounts,
    render_pdf,
    verify_embedded_fonts,
)
from ledgerlens.synthetic.scan import (
    QUALITIES,
    Quality,
    ScanParams,
    draw_params,
    scan_pdf,
)

Format = Literal["indian", "western"]
FORMATS: tuple[Format, ...] = ("indian", "western")
MAX_ATTEMPTS = 1000


@dataclass(frozen=True)
class Design:
    name: str
    split: str
    seed: int
    # the design's own template list, in reporting order: never derived from ALL_TEMPLATES
    templates: tuple[str, ...]
    # (template, format) -> number of invoices
    cells: dict[tuple[str, Format], int]
    # quality cycle laid over the cells in order (see allocate): its counts set the quality mix
    quality_cycle: tuple[Quality, ...]
    fonts: FontSet

    def __post_init__(self) -> None:
        if {t for t, _ in self.cells} != set(self.templates):
            raise ValueError(f"{self.name}: the cells must use exactly the design's templates")


_CYCLE: tuple[Quality, ...] = ("digital", "clean_scan", "digital", "degraded_scan", "digital")
# Frozen with the v1 datasets. A new template belongs in a new design, never in this tuple.
_V1_TEMPLATES = ("T1", "T2", "T3", "T4")

DESIGNS = {
    # Approved for M2 step 8: 25 Indian / 25 Western, 13/13/12/12 templates, 30/10/10 quality.
    "development": Design(
        name="dev-extraction-v1",
        split="development",
        seed=20261215,
        templates=_V1_TEMPLATES,
        cells={
            ("T1", "indian"): 7,
            ("T1", "western"): 6,
            ("T2", "indian"): 6,
            ("T2", "western"): 7,
            ("T3", "indian"): 6,
            ("T3", "western"): 6,
            ("T4", "indian"): 6,
            ("T4", "western"): 6,
        },
        quality_cycle=_CYCLE,
        fonts="core-helvetica",
    ),
    # Tuning: 2 invoices per (template, format) cell; 8 digital / 4 clean / 4 degraded.
    "tuning": Design(
        name="tuning-extraction-v1",
        split="tuning",
        seed=20261216,
        templates=_V1_TEMPLATES,
        cells={(t, f): 2 for t in _V1_TEMPLATES for f in FORMATS},
        # every template gets one clean and one degraded scan, and each format two of each
        quality_cycle=(
            "digital",
            "clean_scan",
            "digital",
            "degraded_scan",
            "digital",
            "degraded_scan",
            "digital",
            "clean_scan",
        ),
        fonts="core-helvetica",
    ),
}
# The frozen v1 datasets: the only designs allowed to use the non-embedded core fonts.
FROZEN_CORE_FONT_DESIGNS = frozenset({"dev-extraction-v1", "tuning-extraction-v1"})


@dataclass(frozen=True)
class Cell:
    template: str
    amount_format: Format
    quality: Quality


def allocate(design: Design) -> list[Cell]:
    """The design cells in a fixed order, before shuffling.

    Slots are listed cell by cell (template, then format) and the quality cycle is laid over
    that list, so every quality is spread over every template and format as evenly as the
    counts allow, and the totals follow the cycle exactly when it divides the count.
    """
    slots = [key for key, n in design.cells.items() for _ in range(n)]
    cycle = design.quality_cycle
    return [Cell(t, f, cycle[i % len(cycle)]) for i, (t, f) in enumerate(slots)]


@dataclass(frozen=True)
class Planned:
    """Everything about a document except its scan pixels, which may depend on the host."""

    invoice: GeneratedInvoice
    cell: Cell
    attempts: int
    digital: bytes  # the rendered digital PDF (the document itself when quality is digital)
    scan: ScanParams | None


@dataclass(frozen=True)
class Built(Planned):
    document: bytes


def _pages(document: bytes) -> int:
    pdf = pdfium.PdfDocument(document)
    try:
        return len(pdf)
    finally:
        pdf.close()


def _fitting_invoice(
    rng: random.Random, cell: Cell, doc_id: str, fonts: FontSet
) -> tuple[Invoice, Expected, bytes, int]:
    """Draw until the invoice fits its template on one page. Returns the attempts too."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        invoice, expected = draw_invoice(rng, cell.template)
        try:
            digital = render_pdf(
                invoice, cell.template, amount_format=cell.amount_format, fonts=fonts
            )
        except LayoutError:  # a cell overflow or more than one page: redraw. Nothing else.
            continue
        if _pages(digital) == 1:
            return invoice, expected, digital, attempt
    raise RuntimeError(f"{doc_id}: no invoice fitted {cell.template}")  # pragma: no cover


def plan(design: Design) -> list[Planned]:
    """Deterministic for the design: generate and render every document, and draw each scan's
    parameters, without rasterising. Nothing here depends on the host's fonts."""
    if design.fonts == "embedded-liberation-sans":
        verify_embedded_fonts()  # fail before the first draw, never inside the redraw loop
    rng = random.Random(design.seed)  # noqa: S311 - synthetic test data, not security
    cells = allocate(design)
    rng.shuffle(cells)
    planned = []
    for index, cell in enumerate(cells):
        doc_id = f"doc-{index + 1:04d}"
        invoice, expected, digital, attempts = _fitting_invoice(rng, cell, doc_id, design.fonts)
        params: ScanParams | None = None
        if cell.quality != "digital":
            scan_rng = random.Random(f"{design.seed}:{doc_id}:scan")  # noqa: S311
            params = draw_params(cell.quality, scan_rng)
        item = GeneratedInvoice(doc_id, cell.template, invoice, expected)
        planned.append(Planned(item, cell, attempts, digital, params))
    return planned


def build(design: Design) -> list[Built]:
    """``plan``, then scan the documents whose quality is a scan."""
    return [
        Built(
            p.invoice,
            p.cell,
            p.attempts,
            p.digital,
            p.scan,
            document=p.digital if p.scan is None else scan_pdf(p.digital, p.scan),
        )
        for p in plan(design)
    ]


def ground_truth_bytes(p: Planned) -> bytes:
    return json_bytes(_ground_truth(p))


def _ground_truth(b: Planned) -> dict[str, Any]:
    item = b.invoice
    return {
        "invoice": item.invoice.model_dump(mode="json", exclude_none=True),
        "expected": item.expected.to_json(),
        "template": item.template,
        "amount_format": b.cell.amount_format,
        "quality": b.cell.quality,
        "printed_amounts": [
            {"field": a.field, "value": str(a.value), "number": a.number, "text": a.text}
            for a in printed_amounts(item.invoice, item.template, b.cell.amount_format)
        ],
    }


def _grouping_differs(b: Planned) -> int:
    """How many printed amounts would read differently in the other grouping."""
    item = b.invoice
    other: Format = "western" if b.cell.amount_format == "indian" else "indian"
    mine = printed_amounts(item.invoice, item.template, b.cell.amount_format)
    theirs = printed_amounts(item.invoice, item.template, other)
    return sum(1 for x, y in zip(mine, theirs, strict=True) if x.number != y.number)


def distribution(design: Design, built: Sequence[Planned]) -> dict[str, Any]:
    cells = [b.cell for b in built]
    return {
        "by_template": dict(sorted(Counter(c.template for c in cells).items())),
        "by_amount_format": dict(sorted(Counter(c.amount_format for c in cells).items())),
        "by_quality": {q: sum(1 for c in cells if c.quality == q) for q in QUALITIES},
        "by_template_format_quality": {
            f"{t}/{f}": {
                q: sum(1 for c in cells if (c.template, c.amount_format, c.quality) == (t, f, q))
                for q in QUALITIES
            }
            for t in design.templates
            for f in FORMATS
        },
        "by_tax_method": dict(
            sorted(Counter(b.invoice.expected.tax_method for b in built).items())
        ),
        "by_expected_validation": dict(
            sorted(Counter(b.invoice.expected.validation_outcome for b in built).items())
        ),
        "lines": sum(len(b.invoice.invoice.lines) for b in built),
        "printed_amounts": sum(
            len(printed_amounts(b.invoice.invoice, b.cell.template, b.cell.amount_format))
            for b in built
        ),
        "printed_amounts_whose_grouping_differs": sum(_grouping_differs(b) for b in built),
    }


def environment() -> dict[str, str]:
    """Versions that the document bytes depend on."""
    return {
        "python": platform.python_version(),
        "fpdf2": version("fpdf2"),
        "pillow": version("pillow"),
        "libjpeg": str(features.version("jpg")),
        "pypdfium2": version("pypdfium2"),
        "pdfium": str(pdfium.PDFIUM_INFO),
    }


def planned_entry(p: Planned) -> dict[str, Any]:
    """A manifest entry without ``document_sha256``, which for a scan depends on the host."""
    doc_id = p.invoice.doc_id
    return {
        "id": doc_id,
        "template": p.cell.template,
        "amount_format": p.cell.amount_format,
        "quality": p.cell.quality,
        "document": f"{DOCUMENTS_DIR}/{doc_id}.pdf",
        "digital_source_sha256": sha256_hex(p.digital),
        "ground_truth": f"{GROUND_TRUTH_DIR}/{doc_id}.json",
        "ground_truth_sha256": sha256_hex(ground_truth_bytes(p)),
        "attempts": p.attempts,
        "scan": p.scan.to_json() if p.scan else None,
    }


def manifest_header(design: Design, planned: Sequence[Planned]) -> dict[str, Any]:
    """Every manifest field that does not depend on scan pixels or the environment."""
    header: dict[str, Any] = {
        "generator": "ledgerlens.synthetic.extraction_dataset",
        "generator_version": GENERATOR_VERSION,
        "name": design.name,
        "split": design.split,
        "seed": design.seed,
        "count": len(planned),
        "design": {
            "cells": {f"{t}/{f}": n for (t, f), n in design.cells.items()},
            "quality_cycle": list(design.quality_cycle),
            "assignment": (
                "cells listed by template then format, the quality cycle laid over that list, "
                "then shuffled with the seed's random stream before ids are given"
            ),
            "redraw_rule": "redraw an invoice that overflows a cell or needs a second page",
        },
        "distribution": distribution(design, planned),
    }
    if design.fonts != "core-helvetica":  # v1 manifests keep their exact fields
        header["design"]["templates"] = list(design.templates)
        header["rendering"] = {
            "fonts": design.fonts,
            "font_files_sha256": {name: digest for name, digest in EMBEDDED_FONTS.values()},
        }
    return header


def write(out_dir: Path, design: Design) -> dict[str, Any]:
    """Build and write the dataset. Refuses to overwrite a non-empty directory."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty directory: {out_dir}")
    built = build(design)
    files: dict[str, bytes] = {}
    entries = []
    for b in built:
        entry = planned_entry(b)
        files[entry["document"]] = b.document
        files[entry["ground_truth"]] = ground_truth_bytes(b)
        entries.append(entry | {"document_sha256": sha256_hex(b.document)})
    manifest = {
        **manifest_header(design, built),
        "environment": environment(),
        "dataset_sha256": dataset_fingerprint({p: sha256_hex(d) for p, d in files.items()}),
        "documents": entries,
    }
    for path, data in files.items():
        target = out_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (out_dir / "manifest.json").write_bytes(json_bytes(manifest))
    return manifest


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m ledgerlens.synthetic.extraction_dataset", description=__doc__
    )
    parser.add_argument("--config", choices=sorted(DESIGNS), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest = write(args.out, DESIGNS[args.config])
    print(f"wrote {manifest['count']} documents to {args.out}")
    print(f"dataset_sha256 {manifest['dataset_sha256']}")


if __name__ == "__main__":
    main()
