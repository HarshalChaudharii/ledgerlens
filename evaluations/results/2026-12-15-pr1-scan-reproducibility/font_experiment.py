"""Diagnostic for the PR #1 scan-reproducibility review. It is not part of any pipeline.

It rebuilds every committed scan of tuning-extraction-v1 and dev-extraction-v1 from its
digital source, under one PDFium font setup, and reports:
- whether each stage matches the committed PDF;
- which font data PDFium substituted for the non-embedded Helvetica fonts.

    --mode default   PDFium's normal system-font lookup (how the datasets were built).
    --mode nofonts   a system-font provider that offers no fonts, so PDFium falls back to
                     its built-in font for every non-embedded font.
    --compare F      a scan_check-style JSON report from another host; counts per-stage
                     hash equality with it.

Run from backend/:

    uv run python <this file> --mode default

It only reads the datasets. It does not use OCR, the network or a key.
"""

import argparse
import ctypes
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any

import pypdfium2.raw as pdfium_c

ROOT = Path(__file__).resolve().parents[3] / "evaluations" / "datasets" / "synthetic-invoices"
DATASETS = ("tuning-extraction-v1", "dev-extraction-v1")
_KEEP: list[Any] = []  # keeps the ctypes callbacks alive for the process lifetime


def install_no_system_fonts() -> None:
    """Make PDFium see no system fonts. Must run before any document is rendered."""
    info = pdfium_c.FPDF_SYSFONTINFO()
    info.version = 1
    types = dict(pdfium_c.FPDF_SYSFONTINFO._fields_)
    callbacks = {
        "Release": lambda this: None,
        "EnumFonts": lambda this, mapper: None,
        "MapFont": lambda this, weight, italic, charset, pitch, face, exact: None,
        "GetFont": lambda this, face: None,
        "GetFontData": lambda this, font, table, buf, size: 0,
        "GetFaceName": lambda this, font, buf, size: 0,
        "GetFontCharset": lambda this, font: 0,
        "DeleteFont": lambda this, font: None,
    }
    for name, fn in callbacks.items():
        wrapped = types[name](fn)
        _KEEP.append(wrapped)
        setattr(info, name, wrapped)
    _KEEP.append(info)
    pdfium_c.FPDF_SetSystemFontInfo(ctypes.byref(info))


def substituted_fonts(pdf: bytes) -> dict[str, dict[str, Any]]:
    """For each font on the page: whether it is embedded, and the font data PDFium uses."""
    import pypdfium2 as pdfium

    document = pdfium.PdfDocument(pdf)
    page = document[0]
    fonts: dict[str, dict[str, Any]] = {}
    for obj in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_TEXT]):
        font = pdfium_c.FPDFTextObj_GetFont(obj.raw)
        size = pdfium_c.FPDFFont_GetBaseFontName(font, None, 0)
        name_buf = ctypes.create_string_buffer(size)
        pdfium_c.FPDFFont_GetBaseFontName(font, name_buf, size)
        name = name_buf.value.decode()
        if name in fonts:
            continue
        size = pdfium_c.FPDFFont_GetFamilyName(font, None, 0)
        family_buf = ctypes.create_string_buffer(size)
        pdfium_c.FPDFFont_GetFamilyName(font, family_buf, size)
        length = ctypes.c_size_t(0)
        pdfium_c.FPDFFont_GetFontData(font, None, 0, ctypes.byref(length))
        data = (ctypes.c_ubyte * length.value)()
        pdfium_c.FPDFFont_GetFontData(font, data, length.value, ctypes.byref(length))
        fonts[name] = {
            "embedded": bool(pdfium_c.FPDFFont_GetIsEmbedded(font)),
            "used_font_family": family_buf.value.decode(),
            "used_font_sha256": hashlib.sha256(bytes(data)[: length.value]).hexdigest(),
        }
    page.close()
    document.close()
    return fonts


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--mode", choices=("default", "nofonts"), required=True)
    cli.add_argument("--compare", type=Path)
    args = cli.parse_args()
    if args.mode == "nofonts":
        install_no_system_fonts()

    from ledgerlens.extraction.schema import Invoice
    from ledgerlens.synthetic.render import render_pdf
    from ledgerlens.synthetic.scan import ScanParams, degrade, image_pdf, jpeg_bytes, rasterise

    def sha(data: bytes) -> str:
        return hashlib.sha256(data).hexdigest()

    other = json.loads(args.compare.read_bytes())["cases"] if args.compare else None
    counts: Counter[str] = Counter()
    fonts: dict[str, dict[str, Any]] = {}
    for tag in DATASETS:
        manifest = json.loads((ROOT / tag / "manifest.json").read_bytes())
        for entry in manifest["documents"]:
            if entry["quality"] == "digital":
                continue
            truth = json.loads((ROOT / tag / entry["ground_truth"]).read_bytes())
            invoice = Invoice.model_validate(truth["invoice"])
            source = render_pdf(invoice, entry["template"], amount_format=entry["amount_format"])
            if sha(source) != entry["digital_source_sha256"]:
                raise ValueError(f"{tag}/{entry['id']}: digital source differs")
            fonts = fonts or substituted_fonts(source)
            params = ScanParams(**entry["scan"])
            raster = rasterise(source, params.dpi)
            degraded = degrade(raster, params)
            jpg = jpeg_bytes(degraded, params.jpeg_quality, params.dpi)
            pdf = image_pdf(jpg, degraded.size, params.dpi)
            committed = (ROOT / tag / entry["document"]).read_bytes()
            counts["scans"] += 1
            counts["rebuilt_pdf_equals_committed"] += pdf == committed
            if other is not None:
                row = other[f"{tag}/{entry['id']}"]
                stages = {
                    "raster": raster,
                    "degraded": degraded,
                }
                for stage, image in stages.items():
                    digest = sha(
                        f"{image.mode}:{image.width}x{image.height}:".encode() + image.tobytes()
                    )
                    counts[f"{stage}_equals_compare"] += digest == row[stage]
                counts["jpeg_equals_compare"] += sha(jpg) == row["jpeg"]
                counts["pdf_equals_compare"] += sha(pdf) == row["pdf"]
    print(json.dumps({"mode": args.mode, "fonts": fonts, "counts": dict(counts)}, indent=2))


if __name__ == "__main__":
    main()
