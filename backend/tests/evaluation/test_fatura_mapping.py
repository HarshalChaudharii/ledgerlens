"""FATURA v2 header mapping (M2 step 9), on a tiny synthetic archive built in the test.

No test needs the real 690 MB archive. The archive's real structure (names, classes, label
patterns) is mirrored here from the verification run recorded in
evaluations/results/2026-12-15-m2-09-fatura-mapping/.
"""

import io
import json
import zipfile
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ledgerlens.evaluation import fatura_mapping as fm
from ledgerlens.evaluation.fatura_mapping import InvoiceId

# every class name observed in the real archive's Original_Format files
REAL_CLASSES = [
    "AMOUNT_DUE", "BILL_TO", "BUYER", "CONDITIONS", "DATE", "DISCOUNT", "DUE_DATE", "GST(1%)",
    "GST(12%)", "GST(18%)", "GST(20%)", "GST(5%)", "GST(7%)", "GST(9%)", "GSTIN", "GSTIN_BUYER",
    "GSTIN_SELLER", "INVOICE_INFO", "LOGO", "NOTE", "NUMBER", "OTHER", "PAYMENT_DETAILS",
    "PO_NUMBER", "SELLER_ADDRESS", "SELLER_EMAIL", "SELLER_NAME", "SELLER_SITE", "SEND_TO",
    "SUB_TOTAL", "TABLE", "TAX", "TITLE", "TOTAL", "TOTAL_WORDS",
]  # fmt: skip


def test_every_real_class_is_mapped_or_excluded_with_a_reason() -> None:
    mapped = {m.source for m in fm.MAPPING}
    for cls in REAL_CLASSES:
        assert (cls in mapped) != (fm.class_group(cls) in fm.EXCLUDED), cls
    assert len({m.target for m in fm.MAPPING}) == len(fm.MAPPING)  # one class per target


@pytest.mark.parametrize(
    ("normalise", "text", "expected"),
    [
        (fm.invoice_number, "INVOICE # INV/79-28/285", "INV/79-28/285"),
        (fm.invoice_number, "Invoice number 2Y9M4d-394", "2Y9M4d-394"),
        (fm.invoice_number, "INVOICE ID 8685-473", "8685-473"),
        (fm.invoice_number, "Order 8685-473", None),
        (fm.invoice_date, "Invoice Date: 02-Aug-2002", "2002-08-02"),
        (fm.invoice_date, "Date: 20-Mar-2008", "2008-03-20"),
        (fm.invoice_date, "Due Date : 08-Mar-2020", None),  # a mislabelled due date
        (fm.invoice_date, "Date: 31-Feb-2008", None),
        (fm.supplier_name, "  Barnes,  Garcia and Martin ", "Barnes, Garcia and Martin"),
        (fm.po_ref, "PO Number :74", "74"),
        (fm.subtotal, "SUB_TOTAL : 630.82  USD", "630.82"),
        (fm.subtotal, "SUB_TOTAL : 1147.94  $", "1147.94"),
        (fm.total, "TOTAL : 734.33 EUR", "734.33"),
        (fm.total, "BALANCE DUE : 101.36 EUR", "101.36"),
        (fm.total, "DUE_AMOUNT : 240.38 $", None),  # a mislabelled amount due
        (fm.tax_total, "TAX:VAT (3.88%):  28.18 EUR", "28.18"),
        (fm.tax_total, "GST(18%) : 125.87", None),
        (fm.supplier_tax_id, "GSTIN : 34AABCBSS76GIZX", "34AABCBSS76GIZX"),
        (fm.supplier_tax_id, "(GSTIN: 12345670 00070007", "12345670 00070007"),
        (fm.supplier_tax_id, "GSTIN O4AROPO98743125,", "O4AROPO98743125"),
    ],
)
def test_normalisers(normalise: Any, text: str, expected: str | None) -> None:
    assert normalise(text) == expected


def test_duplicate_keys_in_an_annotation_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate keys"):
        fm.load_annotation(b'{"TOTAL": {"text": "TOTAL : 1.00 $"}, "TOTAL": {"text": "x"}}')


def _box(text: str) -> dict[str, Any]:
    return {"bbox": [[1.0, 2.0], [3.0, 4.0]], "text": text}


@pytest.mark.parametrize(
    ("annotation", "outcome"),
    [
        (
            {
                "SUB_TOTAL": _box("SUB_TOTAL : 100.00 $"),
                "TAX": _box("TAX:VAT (5.00%): 5.00 $"),
                "DISCOUNT": _box("DISCOUNT(1%): (-) 1.00"),
                "TOTAL": _box("TOTAL : 104.00 $"),
            },
            "consistent",
        ),
        (
            {"SUB_TOTAL": _box("SUB_TOTAL : 100.00 $"), "TOTAL": _box("TOTAL : 104.00 $")},
            "inconsistent",
        ),
        ({"TOTAL": _box("TOTAL : 104.00 $")}, "incomplete"),
    ],
)
def test_arithmetic(annotation: dict[str, Any], outcome: str) -> None:
    assert fm.arithmetic(annotation) == outcome


def _jpeg(colour: str, size: tuple[int, int] = (60, 80)) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, "JPEG")
    return out.getvalue()


def _truncated() -> bytes:
    full = io.BytesIO()
    Image.effect_noise((60, 80), 64).convert("RGB").save(full, "JPEG")
    return full.getvalue()[: len(full.getvalue()) // 2]


def _annotation(template: int, instance: int) -> dict[str, Any]:
    annotation: dict[str, Any] = {
        "TABLE": [[{"bbox": [[1.0, 2.0], [3.0, 4.0]]}]],
        "INVOICE_INFO": [],
        "LOGO": {"bbox": [[1.0, 2.0], [3.0, 4.0]]},
        "NUMBER": _box(f"INVOICE # INV{template}{instance}"),
        "DATE": _box("Date: 20-Mar-2008"),
        "SELLER_NAME": _box(f"Seller {template}"),  # fixed per template, as in the archive
        "SUB_TOTAL": _box("SUB_TOTAL : 100.00 $"),
        "TOTAL": _box("TOTAL : 105.00 $"),
        "GST(5%)": _box("GST(5%) : 5.00"),
        "OTHER": {"text": "INVOICE\nSUB_TOTAL : 100.00 $\nTOTAL : 105.00 $"},
    }
    if (template, instance) == (2, 1):
        del annotation["SUB_TOTAL"]  # printed (in the page text) but not annotated
    return annotation


def _archive(
    tmp_path: Path,
    *,
    drop: str | None = None,
    extra: dict[str, bytes] | None = None,
    replace: dict[str, bytes] | None = None,
    annotate: dict[str, Any] | None = None,
) -> zipfile.ZipFile:
    path = tmp_path / "FATURA2.zip"
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr(fm.ROOT + "strat1_train.csv", "img_path,annot_path\n")
        for template in (1, 2):
            for instance in (0, 1):
                stem = InvoiceId(template, instance).stem
                members = {
                    f"{fm.ANNOTATIONS}{stem}.json": json.dumps(
                        _annotation(template, instance) | (annotate or {})
                    ).encode(),
                    f"{fm.VARIANTS['white']}{stem}.jpg": _jpeg("white"),
                    f"{fm.VARIANTS['coloured']}{stem}.jpg": _jpeg("lavender"),
                }
                for name, original in members.items():
                    if name != drop:
                        zf.writestr(name, (replace or {}).get(name, original))
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return zipfile.ZipFile(path)


def test_both_backgrounds_are_one_invoice(tmp_path: Path) -> None:
    with _archive(tmp_path) as zf:
        index = fm.invoice_index(zf.namelist())
    assert list(index) == [InvoiceId(1, 0), InvoiceId(1, 1), InvoiceId(2, 0), InvoiceId(2, 1)]
    assert index[InvoiceId(2, 1)] == {
        "annotation": f"{fm.ANNOTATIONS}Template2_Instance1.json",
        "white": f"{fm.VARIANTS['white']}Template2_Instance1.jpg",
        "coloured": f"{fm.VARIANTS['coloured']}Template2_Instance1.jpg",
    }


def test_an_invoice_without_one_of_its_images_is_refused(tmp_path: Path) -> None:
    missing = f"{fm.VARIANTS['coloured']}Template1_Instance1.jpg"
    with _archive(tmp_path, drop=missing) as zf, pytest.raises(ValueError, match="coloured"):
        fm.invoice_index(zf.namelist())


def test_an_unexpected_file_name_is_refused(tmp_path: Path) -> None:
    extra = {f"{fm.VARIANTS['white']}Template1_Instance1 (copy).jpg": _jpeg("white")}
    with _archive(tmp_path, extra=extra) as zf, pytest.raises(ValueError, match="unexpected"):
        fm.invoice_index(zf.namelist())


def test_verify_reports_availability_constancy_gaps_and_pairs(tmp_path: Path) -> None:
    with _archive(tmp_path) as zf:
        report = fm.verify(zf, images=True)
    assert (report["invoices"], report["templates"], report["invoices_per_template"]) == (
        4,
        2,
        [2],
    )
    assert report["image_pairs"] == {"fully_decoded_pairs_by_size": {"60x80": 4}}
    fields = report["fields"]
    assert fields["NUMBER"]["normalised"] == 4
    assert fields["SUB_TOTAL"]["annotated_invoices"] == 3
    # a seller name constant within each template is flagged: not independent per invoice
    assert fields["SELLER_NAME"]["templates_with_one_value"] == [1, 2]
    assert fields["NUMBER"]["templates_with_one_value"] == []
    # missing annotation where the template has the field: unknown, and printed on the page
    assert report["unannotated_where_the_template_has_the_field"] == {
        "SUB_TOTAL": ["Template2_Instance1 (printed)"]
    }
    assert report["classes"]["SUB_TOTAL"]["partial_templates"] == [2]
    assert report["classes"]["GST(5%)"]["excluded"]
    assert report["classes"]["TABLE"]["excluded"] and report["classes"]["TABLE"]["invoices"] == 0
    assert report["undecided_classes"] == []
    assert report["arithmetic"] == {"consistent": 3, "incomplete": 1}  # 100 + 5 = 105
    assert report["templates_with_all_required_mapped_fields"] == []  # no PO, no TAX
    assert report["invoices_with_all_required_fields"] == {
        "annotated": 0,
        "normalised": 0,
        "by_template": {},
    }
    assert "counts as zero" in report["definitions"]["arithmetic"]


def _complete(template: int, instance: int) -> dict[str, Any]:
    """Every required header field annotated; template 1 instance 1 has a mislabelled date."""
    date = "Due Date : 08-Mar-2020" if (template, instance) == (1, 1) else "Date: 20-Mar-2008"
    return {
        "DATE": _box(date),
        "PO_NUMBER": _box("PO Number :74"),
        "TAX": _box("TAX:VAT (5.00%): 5.00 $"),
        "SUB_TOTAL": _box("SUB_TOTAL : 100.00 $"),
    }


def test_required_field_coverage_counts_invoices_not_templates(tmp_path: Path) -> None:
    replace = {
        f"{fm.ANNOTATIONS}{InvoiceId(t, i).stem}.json": json.dumps(
            _annotation(t, i) | _complete(t, i)
        ).encode()
        for t, i in ((1, 0), (1, 1), (2, 0))  # Template2_Instance1 keeps its gaps
    }
    with _archive(tmp_path, replace=replace) as zf:
        report = fm.verify(zf)
    # template 2 has every field *somewhere* (instance 0); instance 1 lacks PO, TAX, SUB_TOTAL
    assert report["templates_with_all_required_mapped_fields"] == [1, 2]
    assert report["invoices_with_all_required_fields"] == {
        "annotated": 3,
        "normalised": 2,  # the mislabelled date is refused
        "by_template": {
            "1": {"annotated": 2, "normalised": 1},
            "2": {"annotated": 1, "normalised": 1},
        },
    }


def test_a_truncated_jpeg_is_rejected(tmp_path: Path) -> None:
    name = f"{fm.VARIANTS['coloured']}Template1_Instance1.jpg"
    with _archive(tmp_path, replace={name: _truncated()}) as zf:
        assert fm.verify(zf)["invoices"] == 4  # annotations alone do not decode images
        with pytest.raises(fm.ImageCheckError, match=r"Template1_Instance1\.jpg: not a complete"):
            fm.verify(zf, images=True)


def test_verify_alone_would_not_catch_the_truncation() -> None:
    # the regression GPT reproduced: Image.verify() accepts this file; only load() fails
    with Image.open(io.BytesIO(_truncated())) as image:
        image.verify()
    with pytest.raises(fm.ImageCheckError, match="not a complete JPEG"):
        fm.decode_jpeg(_truncated(), "x.jpg")


def test_a_pair_with_different_sizes_is_rejected(tmp_path: Path) -> None:
    name = f"{fm.VARIANTS['coloured']}Template2_Instance0.jpg"
    with (
        _archive(tmp_path, replace={name: _jpeg("lavender", (61, 80))}) as zf,
        pytest.raises(fm.ImageCheckError, match="background sizes differ"),
    ):
        fm.verify(zf, images=True)


def test_a_non_jpeg_or_oversized_image_is_rejected() -> None:
    png = io.BytesIO()
    Image.new("RGB", (6, 8)).save(png, "PNG")
    with pytest.raises(fm.ImageCheckError, match="not a complete JPEG"):
        fm.decode_jpeg(png.getvalue(), "x.jpg")
    with pytest.raises(fm.ImageCheckError, match="out of bounds"):
        fm.decode_jpeg(_jpeg("white", (fm.MAX_IMAGE_SIDE + 1, 2)), "x.jpg")


def test_an_unknown_class_is_reported_as_undecided(tmp_path: Path) -> None:
    with _archive(tmp_path, annotate={"VENDOR_IBAN": _box("IBAN X")}) as zf:
        assert fm.verify(zf)["undecided_classes"] == ["VENDOR_IBAN"]


def test_cli_refuses_an_unofficial_archive_unless_told(tmp_path: Path) -> None:
    _archive(tmp_path).close()
    out = tmp_path / "out"
    assert fm.main(["--archive", str(tmp_path / "FATURA2.zip"), "--out", str(out)]) == 3
    assert not out.exists()


def test_cli_writes_a_deterministic_report(tmp_path: Path) -> None:
    _archive(tmp_path).close()
    out = tmp_path / "out"
    args = ["--archive", str(tmp_path / "FATURA2.zip"), "--out", str(out), "--unofficial"]
    assert fm.main(args) == 0
    archive = json.loads((out / "verification.json").read_text("utf-8"))["archive"]
    assert archive["official"] is False and len(archive["sha256"]) == 64
    first = (out / "verification.json").read_bytes()
    assert fm.main(args) == 0
    assert (out / "verification.json").read_bytes() == first
    assert "## Mapped fields" in (out / "verification.md").read_text("utf-8")
    assert fm.main(["--archive", str(tmp_path / "absent.zip"), "--out", str(out)]) == 2
