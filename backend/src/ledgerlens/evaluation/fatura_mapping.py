"""FATURA v2 to LedgerLens header-field mapping, verified on the real archive (M2 step 9).

    uv run python -m ledgerlens.evaluation.fatura_mapping --out DIR [--images]

Reads ``FATURA2.zip`` in place (``fatura.safe_names`` first) and writes ``verification.json`` and
``verification.md``. Nothing is extracted, and no extraction model is run.

**Source of truth:** the ``Annotations/Original_Format`` JSON files. They name each class. The
COCO and HuggingFace files carry only numeric class ids, with no category names in the archive,
so a mapping through them could not be verified and they are not used.

**Unit of sampling:** an *invoice*, identified by ``(template, instance)`` from the file name
``Template{T}_Instance{I}``. One annotation file and two images (``images/``: white background,
``colored_images/``: coloured background) belong to the same invoice. ``invoice_index`` nests both
images under one id and refuses an archive where an invoice lacks either image or its annotation,
so the two backgrounds can never be counted as two samples.

**Gold semantics:** a class that is not annotated for an invoice is *unknown*, not *absent*. The
archive has invoices where a field is printed (it appears in the page text, class ``OTHER``) but
not annotated. A field is scorable only where it is annotated and its text normalises.

**Mapping confidence:** *high*: the class means the LedgerLens field and its text normalises
unambiguously; *medium*: the meaning holds but with a caveat a score must report (label variants,
values constant per template, few templates); *excluded*: no defensible LedgerLens target.
"""

import argparse
import io
import json
import re
import sys
import zipfile
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from ledgerlens.evaluation import fatura

ROOT = "invoices_dataset_final/"
ANNOTATIONS = ROOT + "Annotations/Original_Format/"
VARIANTS = {"white": ROOT + "images/", "coloured": ROOT + "colored_images/"}
_NAME = re.compile(r"Template([1-9]\d*)_Instance(0|[1-9]\d*)\.(json|jpg)")


@dataclass(frozen=True, order=True)
class InvoiceId:
    template: int
    instance: int

    @property
    def stem(self) -> str:
        return f"Template{self.template}_Instance{self.instance}"


def parse_name(filename: str) -> InvoiceId | None:
    match = _NAME.fullmatch(filename)
    return InvoiceId(int(match[1]), int(match[2])) if match else None


def invoice_index(names: Iterable[str]) -> dict[InvoiceId, dict[str, str]]:
    """invoice -> {"annotation", "white", "coloured"}: member paths, each invoice exactly once."""
    folders = {"annotation": (ANNOTATIONS, "json")} | {k: (v, "jpg") for k, v in VARIANTS.items()}
    index: dict[InvoiceId, dict[str, str]] = defaultdict(dict)
    for name in names:
        for kind, (folder, extension) in folders.items():
            rest = name.removeprefix(folder)
            if rest == name or "/" in rest or not rest:
                continue
            invoice = parse_name(rest)
            if invoice is None or not rest.endswith(extension):
                raise ValueError(f"unexpected file name: {name!r}")
            if kind in index[invoice]:
                raise ValueError(f"{invoice.stem}: duplicate {kind}")
            index[invoice][kind] = name
    for invoice, members in index.items():
        if set(members) != set(folders):
            missing = sorted(set(folders) - set(members))
            raise ValueError(f"{invoice.stem}: missing {', '.join(missing)}")
    return dict(sorted(index.items()))


def load_annotation(data: bytes) -> dict[str, Any]:
    """One Original_Format annotation; a duplicate key in any object is refused."""

    def no_duplicates(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        keys = [k for k, _ in pairs]
        if len(keys) != len(set(keys)):
            raise ValueError(f"duplicate keys: {sorted(k for k in keys if keys.count(k) > 1)}")
        return dict(pairs)

    result = json.loads(data, object_pairs_hook=no_duplicates)
    if not isinstance(result, dict):
        raise ValueError("an annotation must be a JSON object")
    return result


def annotated_text(annotation: dict[str, Any], cls: str) -> str | None:
    value = annotation.get(cls)
    if isinstance(value, dict) and isinstance(value.get("text"), str) and value["text"].strip():
        return str(value["text"])
    return None


# --- normalisers: annotation text (label and value as printed) -> LedgerLens value ----------

_MONTHS = {
    m: i
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1
    )
}
_CURRENCY = r"(?:USD|EUR|\$)"


def _match(pattern: str, text: str) -> re.Match[str] | None:
    return re.fullmatch(pattern, " ".join(text.split()), re.ASCII)


def invoice_number(text: str) -> str | None:
    m = _match(r"(?:INVOICE #|INVOICE ID|Invoice number) (\S+)", text)
    return m[1] if m else None


def invoice_date(text: str) -> str | None:
    m = _match(r"(?:Invoice Date|Date): (\d{2})-([A-Z][a-z]{2})-(\d{4})", text)
    if not m or m[2] not in _MONTHS:
        return None
    try:
        return date(int(m[3]), _MONTHS[m[2]], int(m[1])).isoformat()
    except ValueError:
        return None


def supplier_name(text: str) -> str | None:
    return " ".join(text.split()) or None


def po_ref(text: str) -> str | None:
    m = _match(r"PO Number ?: ?(\d+)", text)
    return m[1] if m else None


def _money(label: str) -> Callable[[str], str | None]:
    def normalise(text: str) -> str | None:
        m = _match(rf"{label} ?: ?(\d+\.\d{{2}}) ?{_CURRENCY}", text)
        return str(Decimal(m[1])) if m else None

    return normalise


subtotal = _money("SUB_TOTAL")
total = _money("(?:TOTAL|BALANCE DUE)")


def tax_total(text: str) -> str | None:
    m = _match(rf"TAX:VAT \(\d+(?:\.\d+)?%\): ?(\d+\.\d{{2}}) ?{_CURRENCY}", text)
    return str(Decimal(m[1])) if m else None


def supplier_tax_id(text: str) -> str | None:
    m = _match(r"\(?GSTIN ?:? ?(\S+(?: \S+)?)", text)
    return m[1].rstrip(",.;") if m else None


@dataclass(frozen=True)
class FieldMapping:
    source: str  # FATURA class (Original_Format key)
    target: str  # LedgerLens Invoice field
    meaning: str
    normalisation: str
    confidence: str  # "high" or "medium"
    limitations: str
    normalise: Callable[[str], str | None]


MAPPING: tuple[FieldMapping, ...] = (
    FieldMapping(
        "NUMBER",
        "invoice_number",
        "invoice identifier",
        "drop the label (INVOICE #, INVOICE ID, Invoice number); keep the token as printed",
        "high",
        "absent in 6 templates",
        invoice_number,
    ),
    FieldMapping(
        "DATE",
        "invoice_date",
        "invoice (issue) date; DUE_DATE is separate",
        "drop the label (Invoice Date:, Date:); DD-Mon-YYYY to ISO 8601",
        "high",
        "absent in 1 template; dates are random (a due date can precede it)",
        invoice_date,
    ),
    FieldMapping(
        "SELLER_NAME",
        "supplier_name",
        "the issuing company",
        "whitespace collapsed; compared case-folded, as in EVALUATION §5",
        "medium",
        "one value per template (fixed template text): 200 invoices give 1 independent value",
        supplier_name,
    ),
    FieldMapping(
        "PO_NUMBER",
        "po_ref",
        "purchase-order number",
        "drop the label (PO Number :); keep the digits as printed",
        "medium",
        "only 7 templates; a bare 2-digit number, unlike LedgerLens' PO-NNNN references",
        po_ref,
    ),
    FieldMapping(
        "SUB_TOTAL",
        "subtotal",
        "amount before tax and discount",
        "drop the label and currency (USD, EUR, $); Decimal, 2 places",
        "high",
        "does not reconcile with tax, discount and total (see arithmetic)",
        subtotal,
    ),
    FieldMapping(
        "TAX",
        "tax_total",
        "the one VAT amount printed (TAX:VAT (r%): amount)",
        "drop the label, rate and currency; Decimal, 2 places",
        "medium",
        "19 templates; the rate is printed but not a LedgerLens header field",
        tax_total,
    ),
    FieldMapping(
        "TOTAL",
        "total",
        "amount after tax and discount",
        "drop the label (TOTAL :, or BALANCE DUE :) and currency; Decimal, 2 places",
        "medium",
        "printed as BALANCE DUE in 5 templates (no payments are shown, so it is the total)",
        total,
    ),
    FieldMapping(
        "GSTIN_SELLER",
        "supplier_tax_id",
        "the seller's GST identification number",
        "drop the GSTIN label and punctuation around it; keep the identifier as printed",
        "medium",
        "5 templates; one value per template (fixed template text, some garbled as printed)",
        supplier_tax_id,
    ),
)

EXCLUDED: dict[str, str] = {
    "TABLE": "line items: a bounding box only, no text; LedgerLens line fields cannot be scored",
    "GST(r%)": "rate-named amounts; in template 25 five rates of the subtotal are listed side by "
    "side, so a GST(r%) value is not the invoice's tax total",
    "GSTIN": "a GSTIN without seller/buyer role: cannot be assigned to supplier_tax_id",
    "GSTIN_BUYER": "the buyer's tax id: no LedgerLens field",
    "AMOUNT_DUE": "amount to be paid (DUE_AMOUNT, BALANCE_DUE, AMOUNT_DUE); not the invoice "
    "total by definition, and it is printed next to TOTAL in 2 of its 4 templates",
    "DISCOUNT": "no LedgerLens field",
    "DUE_DATE": "no LedgerLens field",
    "BUYER": "no LedgerLens field (buyer block)",
    "BILL_TO": "no LedgerLens field (buyer block)",
    "SEND_TO": "no LedgerLens field (buyer block)",
    "SELLER_ADDRESS": "no LedgerLens field",
    "SELLER_EMAIL": "no LedgerLens field",
    "SELLER_SITE": "no LedgerLens field",
    "NOTE": "free-text remark; LedgerLens notes is optional and not a header metric",
    "CONDITIONS": "payment terms: no LedgerLens field",
    "PAYMENT_DETAILS": "bank details: no LedgerLens field",
    "TITLE": "document title: no LedgerLens field",
    "TOTAL_WORDS": "total in words: no LedgerLens field",
    "LOGO": "an image region without text",
    "INVOICE_INFO": "always an empty list in the archive",
    "OTHER": "OCR-like text of the whole page, not a field",
}

# LedgerLens header fields with no FATURA class
UNMAPPED_TARGETS = {"service_period": "no FATURA class", "notes": "optional; NOTE is excluded"}


def class_group(cls: str) -> str:
    return "GST(r%)" if re.fullmatch(r"GST\(\d+%\)", cls) else cls


def _money_value(annotation: dict[str, Any], cls: str) -> Decimal | None:
    text = annotated_text(annotation, cls)
    found = re.findall(r"\d+\.\d{1,2}", text or "")
    return Decimal(found[-1]) if found else None


def arithmetic(annotation: dict[str, Any]) -> str:
    """'consistent' when SUB_TOTAL + taxes - DISCOUNT = TOTAL within 0.02, 'inconsistent', or
    'incomplete' (no SUB_TOTAL or TOTAL). Taxes: TAX and every GST(r%)."""
    sub, tot = _money_value(annotation, "SUB_TOTAL"), _money_value(annotation, "TOTAL")
    if sub is None or tot is None:
        return "incomplete"
    taxes = [_money_value(annotation, k) for k in annotation if k == "TAX" or k.startswith("GST(")]
    tax = sum((x for x in taxes if x is not None), Decimal(0))
    discount = _money_value(annotation, "DISCOUNT") or Decimal(0)
    return "consistent" if abs(sub + tax - discount - tot) <= Decimal("0.02") else "inconsistent"


# printed label of a mapped class, to look for in the page text when the class is not annotated
_PRINTED = {
    "NUMBER": "INVOICE",
    "DATE": "Date",
    "PO_NUMBER": "PO Number",
    "SUB_TOTAL": "SUB_TOTAL",
    "TAX": "TAX:VAT",
    "TOTAL": "TOTAL",
}


MAX_IMAGE_SIDE = 4096  # FATURA pages are 595 x 841; bounds memory before decoding


class ImageCheckError(ValueError):
    """An image that is not a complete JPEG within bounds, or a pair whose sizes differ."""


def decode_jpeg(data: bytes, name: str) -> tuple[int, int]:
    """Decode every pixel (``load``, not only ``verify``), so a truncated file is rejected."""
    from PIL import Image, ImageFile

    if ImageFile.LOAD_TRUNCATED_IMAGES:
        raise ImageCheckError("PIL.ImageFile.LOAD_TRUNCATED_IMAGES must be False")
    try:
        with Image.open(io.BytesIO(data), formats=["JPEG"]) as image:
            width, height = image.size
            if not (0 < width <= MAX_IMAGE_SIDE and 0 < height <= MAX_IMAGE_SIDE):
                raise ImageCheckError(f"{name}: size {width}x{height} out of bounds")
            image.load()
    except ImageCheckError:
        raise
    except (OSError, SyntaxError, ValueError, Image.DecompressionBombError) as error:
        raise ImageCheckError(f"{name}: not a complete JPEG ({error})") from error
    return width, height


def decode_pair(members: dict[str, str], images: dict[str, bytes]) -> str:
    """Both backgrounds of one invoice, fully decoded; their sizes must be equal."""
    sizes = {v: decode_jpeg(images[v], members[v]) for v in VARIANTS}
    if len(set(sizes.values())) != 1:
        raise ImageCheckError(f"{members['white']}: background sizes differ: {sizes}")
    width, height = sizes["white"]
    return f"{width}x{height}"


def verify(archive: zipfile.ZipFile, *, images: bool = False) -> dict[str, Any]:
    """Structure, pairing, field availability, normalisation and arithmetic, over every invoice."""
    names = fatura.safe_names(archive)
    index = invoice_index(names)
    annotations = {
        invoice: load_annotation(fatura.read_member(archive, members["annotation"]))
        for invoice, members in index.items()
    }
    per_template = Counter(i.template for i in index)
    by_class: dict[str, Counter[int]] = defaultdict(Counter)  # class -> template -> invoices
    for invoice, annotation in annotations.items():
        for cls in annotation:
            if annotated_text(annotation, cls) is not None:
                by_class[cls][invoice.template] += 1

    fields: dict[str, Any] = {}
    unannotated: dict[str, list[str]] = {}
    for m in MAPPING:
        labels: Counter[str] = Counter()
        failures: list[str] = []
        values: dict[int, set[str]] = defaultdict(set)
        missing: list[str] = []
        for invoice, annotation in annotations.items():
            text = annotated_text(annotation, m.source)
            if text is None:
                if m.source in _PRINTED and by_class[m.source][invoice.template]:
                    page = annotated_text(annotation, "OTHER") or ""
                    seen = _PRINTED[m.source].lower() in page.lower()
                    missing.append(f"{invoice.stem} ({'printed' if seen else 'not in page text'})")
                continue
            labels[re.sub(r"\d+(?:\.\d+)?", "9", " ".join(text.split()))[:40]] += 1
            value = m.normalise(text)
            if value is None:
                failures.append(invoice.stem)
            else:
                values[invoice.template].add(value)
        annotated = sum(by_class[m.source].values())
        fields[m.source] = {
            "target": m.target,
            "confidence": m.confidence,
            "annotated_invoices": annotated,
            "templates": len(by_class[m.source]),
            "normalised": annotated - len(failures),
            "normalisation_failures": len(failures),
            "failure_examples": failures[:5],
            "label_patterns": dict(sorted(labels.items(), key=lambda x: (-x[1], x[0]))[:8]),
            "templates_with_one_value": sorted(t for t, v in values.items() if len(v) == 1),
        }
        if missing:
            unannotated[m.source] = missing

    classes = {
        cls: {
            "invoices": sum(counts.values()),
            "templates": len(counts),
            "partial_templates": sorted(t for t, n in counts.items() if n != per_template[t]),
            "mapped_to": next((m.target for m in MAPPING if m.source == cls), None),
            "excluded": EXCLUDED.get(class_group(cls)),
        }
        for cls, counts in sorted(by_class.items())
    }
    # classes present only as empty values (no text) still need a decision
    for cls in sorted({c for a in annotations.values() for c in a} - set(classes)):
        classes[cls] = {
            "invoices": 0,
            "templates": 0,
            "partial_templates": [],
            "mapped_to": None,
            "excluded": EXCLUDED.get(class_group(cls)),
        }
    pairs: Counter[str] = Counter()
    if images:
        for members in index.values():
            data = {v: fatura.read_member(archive, members[v]) for v in VARIANTS}
            pairs[decode_pair(members, data)] += 1

    # per invoice: every required header field annotated, and every one normalised, at once
    required = [m for m in MAPPING if m.target in REQUIRED_TARGETS]
    coverage: dict[int, Counter[str]] = {t: Counter() for t in sorted(per_template)}
    for invoice, annotation in annotations.items():
        texts = [annotated_text(annotation, m.source) for m in required]
        if all(x is not None for x in texts):
            coverage[invoice.template]["annotated"] += 1
            if all(m.normalise(x) is not None for m, x in zip(required, texts, strict=True) if x):
                coverage[invoice.template]["normalised"] += 1
    return {
        "archive_members": len(names),
        "invoices": len(index),
        "templates": len(per_template),
        "invoices_per_template": sorted(set(per_template.values())),
        "background_variants": sorted(VARIANTS),
        "pairing": "each invoice: exactly one annotation, one white and one coloured image",
        "image_pairs": (
            {"fully_decoded_pairs_by_size": dict(sorted(pairs.items()))}
            if images
            else "not checked (run with --images)"
        ),
        "classes": classes,
        "undecided_classes": sorted(
            c for c, x in classes.items() if x["mapped_to"] is None and x["excluded"] is None
        ),
        "fields": fields,
        "unmapped_targets": UNMAPPED_TARGETS,
        "required_targets": sorted(REQUIRED_TARGETS),
        "templates_with_all_required_mapped_fields": sorted(
            t for t in per_template if all(by_class[m.source][t] for m in required)
        ),
        "invoices_with_all_required_fields": {
            "annotated": sum(c["annotated"] for c in coverage.values()),
            "normalised": sum(c["normalised"] for c in coverage.values()),
            "by_template": {
                str(t): {"annotated": c["annotated"], "normalised": c["normalised"]}
                for t, c in coverage.items()
                if c["annotated"]
            },
        },
        "arithmetic": dict(sorted(Counter(arithmetic(a) for a in annotations.values()).items())),
        "unannotated_where_the_template_has_the_field": unannotated,
        "definitions": DEFINITIONS,
    }


DEFINITIONS = {
    "templates_with_all_required_mapped_fields": (
        "templates in which every required field's class is annotated on at least one invoice; "
        "the invoices need not be the same ones"
    ),
    "invoices_with_all_required_fields": (
        "annotated: invoices on which every required field's class is annotated at once; "
        "normalised: of those, invoices on which every one of those values also normalises"
    ),
    "arithmetic": (
        "uses only annotated values: SUB_TOTAL + TAX + every GST(r%) - DISCOUNT against TOTAL, "
        "within 0.02; a tax or discount that is not annotated counts as zero; 'incomplete' when "
        "SUB_TOTAL or TOTAL is not annotated. 'inconsistent' does not by itself prove that the "
        "printed arithmetic is wrong: an unannotated charge, tax or discount, or a different tax "
        "base, could explain it"
    ),
}


# Invoice fields LedgerLens' schema requires (lines aside, which FATURA does not annotate)
REQUIRED_TARGETS = {
    "invoice_number",
    "invoice_date",
    "supplier_name",
    "po_ref",
    "subtotal",
    "tax_total",
    "total",
}


def to_markdown(report: dict[str, Any]) -> str:
    out = [
        "# FATURA v2 mapping verification",
        "",
        f"- Invoices: {report['invoices']} ({report['templates']} templates x "
        f"{report['invoices_per_template']} instances); archive members: "
        f"{report['archive_members']}",
        f"- Pairing: {report['pairing']}. Image pairs: {report['image_pairs']}",
        f"- Archive: {report['archive']}",
        f"- Arithmetic (annotated values only): {report['arithmetic']}",
        f"  ({report['definitions']['arithmetic']})",
        "- Templates with every required field annotated somewhere in the template: "
        f"{report['templates_with_all_required_mapped_fields']} "
        f"({report['definitions']['templates_with_all_required_mapped_fields']})",
        "- Invoices with every required field at once: "
        f"{report['invoices_with_all_required_fields']['annotated']} annotated, "
        f"{report['invoices_with_all_required_fields']['normalised']} normalised, by template "
        f"{report['invoices_with_all_required_fields']['by_template']} "
        f"(required: {', '.join(report['required_targets'])})",
        f"- Classes without a decision: {report['undecided_classes'] or 'none'}",
        "",
        "## Mapped fields",
        "",
        "| Class | Target | Confidence | Invoices | Templates | Normalised | Failures "
        "| One value per template |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for cls, f in report["fields"].items():
        out.append(
            f"| {cls} | {f['target']} | {f['confidence']} | {f['annotated_invoices']} | "
            f"{f['templates']} | {f['normalised']} | {f['normalisation_failures']} | "
            f"{len(f['templates_with_one_value'])} of {f['templates']} |"
        )
    out += ["", "## Label patterns (digits shown as 9)", ""]
    for cls, f in report["fields"].items():
        patterns = "; ".join(f"`{k}` {v}" for k, v in f["label_patterns"].items())
        out.append(f"- **{cls}:** {patterns}")
    out += [
        "",
        "## All classes",
        "",
        "| Class | Invoices | Templates | Partial templates | Decision |",
        "|---|---|---|---|---|",
    ]
    for cls, c in report["classes"].items():
        decision = (
            f"mapped to `{c['mapped_to']}`" if c["mapped_to"] else f"excluded: {c['excluded']}"
        )
        out.append(
            f"| {cls} | {c['invoices']} | {c['templates']} | "
            f"{c['partial_templates'] or ''} | {decision} |"
        )
    out += ["", "## Not annotated, although the template has the field", ""]
    for cls, items in report["unannotated_where_the_template_has_the_field"].items():
        out.append(f"- **{cls}:** {', '.join(items)}")
    return "\n".join(out) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m ledgerlens.evaluation.fatura_mapping")
    parser.add_argument("--archive", type=Path, default=fatura.DEFAULT_DIR / fatura.ARCHIVE_NAME)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--images", action="store_true", help="also decode every image pair")
    parser.add_argument(
        "--unofficial",
        action="store_true",
        help="for test fixtures: do not require the official archive's size, MD5 and SHA-256",
    )
    args = parser.parse_args(argv)
    if not args.archive.exists():
        print(
            f"{args.archive} not found: run `python -m ledgerlens.evaluation.fatura download`",
            file=sys.stderr,
        )
        return 2
    found = fatura.digests(args.archive)
    official = (found.size, found.md5, found.sha256) == (
        fatura.ARCHIVE_SIZE,
        fatura.ARCHIVE_MD5,
        fatura.ARCHIVE_SHA256,
    )
    if not official and not args.unofficial:
        print(
            f"{args.archive} is not the official FATURA archive (size {found.size}, "
            f"sha256 {found.sha256}): refusing to write an official report",
            file=sys.stderr,
        )
        return 3
    with zipfile.ZipFile(args.archive) as zf:
        report = {
            "archive": {
                "official": official,
                "size": found.size,
                "md5": found.md5,
                "sha256": found.sha256,
            }
        } | verify(zf, images=args.images)
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "verification.json").write_bytes(
        (json.dumps(report, indent=2, sort_keys=True) + "\n").encode()
    )
    (args.out / "verification.md").write_bytes(to_markdown(report).encode())
    print(f"wrote {args.out / 'verification.md'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
