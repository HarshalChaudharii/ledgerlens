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
context. An invoice that would not fit its template (a cell overflow or a second page) is
redrawn; the attempts are recorded.

    uv run python -m ledgerlens.synthetic.extraction_dataset --config development --out <dir>
"""

import argparse
import platform
import random
from collections import Counter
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
    ALL_TEMPLATES,
    Expected,
    GeneratedInvoice,
    draw_invoice,
)
from ledgerlens.synthetic.render import printed_amounts, render_pdf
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
    # (template, format) -> number of invoices
    cells: dict[tuple[str, Format], int]
    # quality cycle laid over the cells in order (see allocate): its counts set the quality mix
    quality_cycle: tuple[Quality, ...]


_CYCLE: tuple[Quality, ...] = ("digital", "clean_scan", "digital", "degraded_scan", "digital")

DESIGNS = {
    # Approved for M2 step 8: 25 Indian / 25 Western, 13/13/12/12 templates, 30/10/10 quality.
    "development": Design(
        name="dev-extraction-v1",
        split="development",
        seed=20261215,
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
    ),
    # Tuning: 2 invoices per (template, format) cell; 8 digital / 4 clean / 4 degraded.
    "tuning": Design(
        name="tuning-extraction-v1",
        split="tuning",
        seed=20261216,
        cells={(t, f): 2 for t in ALL_TEMPLATES for f in FORMATS},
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
    ),
}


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
class Built:
    invoice: GeneratedInvoice
    cell: Cell
    attempts: int
    digital: bytes  # the rendered digital PDF (the document itself when quality is digital)
    document: bytes
    scan: ScanParams | None


def _pages(document: bytes) -> int:
    pdf = pdfium.PdfDocument(document)
    try:
        return len(pdf)
    finally:
        pdf.close()


def _fitting_invoice(
    rng: random.Random, cell: Cell, doc_id: str
) -> tuple[Invoice, Expected, bytes, int]:
    """Draw until the invoice fits its template on one page. Returns the attempts too."""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        invoice, expected = draw_invoice(rng, cell.template)
        try:
            digital = render_pdf(invoice, cell.template, amount_format=cell.amount_format)
        except ValueError:  # a cell overflow or more than one page: redraw
            continue
        if _pages(digital) == 1:
            return invoice, expected, digital, attempt
    raise RuntimeError(f"{doc_id}: no invoice fitted {cell.template}")  # pragma: no cover


def build(design: Design) -> list[Built]:
    """Deterministic for the design: generate, render and scan every document."""
    rng = random.Random(design.seed)  # noqa: S311 - synthetic test data, not security
    cells = allocate(design)
    rng.shuffle(cells)
    built = []
    for index, cell in enumerate(cells):
        doc_id = f"doc-{index + 1:04d}"
        invoice, expected, digital, attempts = _fitting_invoice(rng, cell, doc_id)
        params: ScanParams | None = None
        document = digital
        if cell.quality != "digital":
            scan_rng = random.Random(f"{design.seed}:{doc_id}:scan")  # noqa: S311
            params = draw_params(cell.quality, scan_rng)
            document = scan_pdf(digital, params)
        item = GeneratedInvoice(doc_id, cell.template, invoice, expected)
        built.append(Built(item, cell, attempts, digital, document, params))
    return built


def _ground_truth(b: Built) -> dict[str, Any]:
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


def _grouping_differs(b: Built) -> int:
    """How many printed amounts would read differently in the other grouping."""
    item = b.invoice
    other: Format = "western" if b.cell.amount_format == "indian" else "indian"
    mine = printed_amounts(item.invoice, item.template, b.cell.amount_format)
    theirs = printed_amounts(item.invoice, item.template, other)
    return sum(1 for x, y in zip(mine, theirs, strict=True) if x.number != y.number)


def distribution(built: list[Built]) -> dict[str, Any]:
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
            for t in ALL_TEMPLATES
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


def write(out_dir: Path, design: Design) -> dict[str, Any]:
    """Build and write the dataset. Refuses to overwrite a non-empty directory."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty directory: {out_dir}")
    built = build(design)
    files: dict[str, bytes] = {}
    entries = []
    for b in built:
        doc_id = b.invoice.doc_id
        document = f"{DOCUMENTS_DIR}/{doc_id}.pdf"
        truth = f"{GROUND_TRUTH_DIR}/{doc_id}.json"
        files[document] = b.document
        files[truth] = json_bytes(_ground_truth(b))
        entries.append(
            {
                "id": doc_id,
                "template": b.cell.template,
                "amount_format": b.cell.amount_format,
                "quality": b.cell.quality,
                "document": document,
                "document_sha256": sha256_hex(b.document),
                "digital_source_sha256": sha256_hex(b.digital),
                "ground_truth": truth,
                "ground_truth_sha256": sha256_hex(files[truth]),
                "attempts": b.attempts,
                "scan": b.scan.to_json() if b.scan else None,
            }
        )
    manifest = {
        "generator": "ledgerlens.synthetic.extraction_dataset",
        "generator_version": GENERATOR_VERSION,
        "name": design.name,
        "split": design.split,
        "seed": design.seed,
        "count": len(built),
        "environment": environment(),
        "design": {
            "cells": {f"{t}/{f}": n for (t, f), n in design.cells.items()},
            "quality_cycle": list(design.quality_cycle),
            "assignment": (
                "cells listed by template then format, the quality cycle laid over that list, "
                "then shuffled with the seed's random stream before ids are given"
            ),
            "redraw_rule": "redraw an invoice that overflows a cell or needs a second page",
        },
        "distribution": distribution(built),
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
