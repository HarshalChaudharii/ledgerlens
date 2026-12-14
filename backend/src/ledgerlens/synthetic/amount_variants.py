"""Development dataset for the amount-formatting experiment (M2 step 7).

One set of base invoices is rendered three times, changing only how money is printed:

    <out>/manifest.json                          generation config, variant hashes, coverage
    <out>/{indian,western,ungrouped}/manifest.json   one harness-compatible dataset per variant
    <out>/<variant>/documents/doc-NNNN.pdf       runtime input
    <out>/<variant>/ground_truth/doc-NNNN.json   scorer only: values *and* printed strings

A base invoice keeps its id (``doc-NNNN``) in every variant, so results pair across variants by
id. The id reveals nothing: templates are assigned by a seeded shuffle, not by position.

Selection is by a fixed, documented coverage rule only (never by any model's results): every
invoice prints at least one amount below 1,000, one from 1,000 to 99,999.99 and one of
1,00,000 or more (so its Indian and Western strings differ), and every variant renders without
overflowing a cell. Generation and the variant checks are deterministic, and the writer refuses
to produce a dataset whose variants differ in anything but the known printed amount strings.

    uv run python -m ledgerlens.synthetic.amount_variants --seed 20261214 --count 12 --out <dir>
"""

import argparse
import random
import re
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from importlib.metadata import version
from pathlib import Path
from typing import Any, Literal

import pypdfium2 as pdfium

from ledgerlens.synthetic.dataset import (
    DOCUMENTS_DIR,
    GENERATOR_VERSION,
    GROUND_TRUTH_DIR,
    dataset_fingerprint,
    json_bytes,
    sha256_hex,
)
from ledgerlens.synthetic.generator import TEMPLATES, GeneratedInvoice, draw_invoice
from ledgerlens.synthetic.render import AmountFormat, PrintedAmount, printed_amounts, render_pdf

VARIANTS: tuple[AmountFormat, ...] = ("indian", "western", "ungrouped")
SPLIT = "development"
MAX_ATTEMPTS = 1000  # draws per invoice before giving up (deterministic; never reached in use)

Range = Literal["below_1k", "1k_to_below_1lakh", "1lakh_and_above"]
RANGES: tuple[Range, ...] = ("below_1k", "1k_to_below_1lakh", "1lakh_and_above")

PLACEHOLDER = "<AMOUNT>"


def amount_range(value: Decimal) -> Range:
    if value < 1000:
        return "below_1k"
    if value < 100_000:
        return "1k_to_below_1lakh"
    return "1lakh_and_above"


def field_type(path: str) -> str:
    """``lines[3].unit_price`` -> ``unit_price``; header paths are their own type."""
    return path.rsplit(".", 1)[-1]


def _amounts(item: GeneratedInvoice, variant: AmountFormat) -> tuple[PrintedAmount, ...]:
    return printed_amounts(item.invoice, item.template, variant)


def _covers(invoice: GeneratedInvoice) -> bool:
    amounts = _amounts(invoice, "indian")
    western = _amounts(invoice, "western")
    ranges = {amount_range(a.value) for a in amounts}
    differs = any(i.number != w.number for i, w in zip(amounts, western, strict=True))
    return ranges == set(RANGES) and differs


def _renders(invoice: GeneratedInvoice) -> bool:
    for variant in VARIANTS:
        try:
            render_pdf(invoice.invoice, invoice.template, amount_format=variant)
        except ValueError:  # a printed string would overflow its cell
            return False
    return True


@dataclass(frozen=True)
class Generated:
    invoices: tuple[GeneratedInvoice, ...]
    attempts: tuple[int, ...]  # draws per invoice until the coverage rule held


def generate_development(seed: int, count: int) -> Generated:
    """Deterministic for (seed, count). ``count`` must be even: templates are balanced."""
    if not 2 <= count <= 100 or count % len(TEMPLATES):
        raise ValueError("count must be an even number from 2 to 100")
    rng = random.Random(seed)  # noqa: S311 - synthetic test data, not security-sensitive
    templates = [t for t in TEMPLATES for _ in range(count // len(TEMPLATES))]
    rng.shuffle(templates)
    invoices, attempts = [], []
    for index, template in enumerate(templates):
        for attempt in range(1, MAX_ATTEMPTS + 1):
            invoice, expected = draw_invoice(rng, template)
            candidate = GeneratedInvoice(f"doc-{index + 1:04d}", template, invoice, expected)
            if _covers(candidate) and _renders(candidate):
                invoices.append(candidate)
                attempts.append(attempt)
                break
        else:  # pragma: no cover - the rule is easy to satisfy
            raise RuntimeError(f"no invoice met the coverage rule in {MAX_ATTEMPTS} draws")
    return Generated(tuple(invoices), tuple(attempts))


# --- verification of the variants -----------------------------------------------------------


def pdf_text(document: bytes) -> tuple[int, str]:
    """(page count, text layer) as a PDF reader sees it."""
    pdf = pdfium.PdfDocument(document)
    try:
        texts = []
        for page in pdf:
            textpage = page.get_textpage()
            texts.append(textpage.get_text_range())
            textpage.close()
            page.close()
        return len(texts), "\n".join(texts)
    finally:
        pdf.close()


def mask_amounts(text: str, amounts: tuple[PrintedAmount, ...]) -> tuple[str, int]:
    """Replace only the known printed figures (whole tokens, never part of another number) with
    a placeholder. Returns the masked text and the number of replacements."""
    numbers = sorted({a.number for a in amounts}, key=len, reverse=True)
    pattern = re.compile(
        r"(?<![0-9.,])(?:" + "|".join(re.escape(n) for n in numbers) + r")(?![0-9.,])"
    )
    return pattern.subn(PLACEHOLDER, text)


def verify_variants(item: GeneratedInvoice, rendered: dict[AmountFormat, bytes]) -> None:
    """Raise unless every variant is one page and its text, with the known printed amounts
    masked, is identical to every other variant's (so nothing but the amounts differs)."""
    masked = {}
    for variant, document in rendered.items():
        pages, text = pdf_text(document)
        if pages != 1:
            raise ValueError(f"{item.doc_id}/{variant}: {pages} pages, expected 1")
        amounts = printed_amounts(item.invoice, item.template, variant)
        masked[variant], replaced = mask_amounts(text, amounts)
        if replaced != len(amounts):
            raise ValueError(
                f"{item.doc_id}/{variant}: found {replaced} printed amounts, "
                f"expected {len(amounts)}"
            )
    if len(set(masked.values())) != 1:
        raise ValueError(f"{item.doc_id}: variants differ outside the printed amounts")


# --- writing --------------------------------------------------------------------------------


def coverage(invoices: tuple[GeneratedInvoice, ...]) -> dict[str, Any]:
    """Counts of printed amounts by range, template and field type (identical in every variant)."""
    rows = [
        (item.template, field_type(a.field), amount_range(a.value), item.doc_id)
        for item in invoices
        for a in _amounts(item, "indian")
    ]
    western = {
        (item.doc_id, a.field): a.number for item in invoices for a in _amounts(item, "western")
    }
    differ = sum(
        1
        for item in invoices
        for a in _amounts(item, "indian")
        if western[(item.doc_id, a.field)] != a.number
    )
    return {
        "invoices_by_template": dict(sorted(Counter(i.template for i in invoices).items())),
        "printed_amounts": len(rows),
        "indian_western_strings_differ": differ,
        "by_range": {r: sum(1 for row in rows if row[2] == r) for r in RANGES},
        "by_template_and_range": {
            t: {r: sum(1 for row in rows if row[0] == t and row[2] == r) for r in RANGES}
            for t in TEMPLATES
        },
        "by_field_type_and_range": {
            f: {r: sum(1 for row in rows if row[1] == f and row[2] == r) for r in RANGES}
            for f in ("unit_price", "line_net", "line_tax", "subtotal", "tax_total", "total")
        },
        "lines_per_invoice": {i.doc_id: len(i.invoice.lines) for i in invoices},
    }


def _ground_truth(item: GeneratedInvoice, variant: AmountFormat) -> dict[str, Any]:
    return {
        "invoice": item.invoice.model_dump(mode="json", exclude_none=True),
        "expected": item.expected.to_json(),
        "template": item.template,
        "amount_format": variant,
        # The printed representation, for raw-transcription scoring (scorer only).
        "printed_amounts": [
            {"field": a.field, "value": str(a.value), "number": a.number, "text": a.text}
            for a in _amounts(item, variant)
        ],
    }


def write_variant_datasets(out_dir: Path, *, seed: int, count: int) -> dict[str, Any]:
    """Generate, render, verify and write all variants. Returns the top-level manifest."""
    if out_dir.exists() and any(out_dir.iterdir()):
        raise FileExistsError(f"refusing to overwrite non-empty directory: {out_dir}")
    generated = generate_development(seed, count)

    files: dict[str, bytes] = {}
    entries: dict[str, list[dict[str, Any]]] = {v: [] for v in VARIANTS}
    for item in generated.invoices:
        rendered = {v: render_pdf(item.invoice, item.template, amount_format=v) for v in VARIANTS}
        verify_variants(item, rendered)
        for variant in VARIANTS:
            document = f"{DOCUMENTS_DIR}/{item.doc_id}.pdf"
            truth = f"{GROUND_TRUTH_DIR}/{item.doc_id}.json"
            files[f"{variant}/{document}"] = rendered[variant]
            files[f"{variant}/{truth}"] = json_bytes(_ground_truth(item, variant))
            entries[variant].append(
                {
                    "id": item.doc_id,
                    "template": item.template,
                    "document": document,
                    "document_sha256": sha256_hex(rendered[variant]),
                    "ground_truth": truth,
                    "ground_truth_sha256": sha256_hex(files[f"{variant}/{truth}"]),
                }
            )

    common = {
        "generator": "ledgerlens.synthetic.amount_variants",
        "generator_version": GENERATOR_VERSION,
        "fpdf2_version": version("fpdf2"),
        "seed": seed,
        "count": count,
        "split": SPLIT,
    }
    variants = {}
    for variant in VARIANTS:
        prefix = f"{variant}/"
        hashes = {p[len(prefix) :]: sha256_hex(d) for p, d in files.items() if p.startswith(prefix)}
        manifest = {
            **common,
            "amount_format": variant,
            "dataset_sha256": dataset_fingerprint(hashes),
            "documents": entries[variant],
        }
        files[f"{variant}/manifest.json"] = json_bytes(manifest)
        variants[variant] = manifest["dataset_sha256"]

    top = {
        **common,
        "variants": variants,
        "base_ids": [i.doc_id for i in generated.invoices],
        "templates": {i.doc_id: i.template for i in generated.invoices},
        "generation": {
            "template_assignment": "balanced, shuffled with the seed's random stream",
            "selection_rule": (
                "redraw until the printed amounts cover below_1k, 1k_to_below_1lakh and "
                "1lakh_and_above, at least one Indian and Western string differs, and every "
                "variant renders without overflowing a cell"
            ),
            "attempts_per_invoice": list(generated.attempts),
            "verified": "one page; text identical across variants with known amounts masked",
        },
        "coverage": coverage(generated.invoices),
    }
    for path, data in files.items():
        target = out_dir / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    (out_dir / "manifest.json").write_bytes(json_bytes(top))
    return top


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(
        prog="python -m ledgerlens.synthetic.amount_variants", description=__doc__
    )
    parser.add_argument("--seed", type=int, required=True)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    manifest = write_variant_datasets(args.out, seed=args.seed, count=args.count)
    print(f"wrote {manifest['count']} base invoices x {len(VARIANTS)} variants to {args.out}")
    for variant, digest in manifest["variants"].items():
        print(f"{variant:10} dataset_sha256 {digest}")


if __name__ == "__main__":
    main()
