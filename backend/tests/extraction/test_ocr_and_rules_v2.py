"""Tesseract wrapper (mocked: no Tesseract needed), OCR line rebuilding and the v2 rules."""

import hashlib
import io
import json
import subprocess
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from PIL import Image

from ledgerlens.evaluation.extraction_metrics import HEADER_FIELDS
from ledgerlens.evaluation.providers import RulesOcrProvider, rules_v2_sha256
from ledgerlens.extraction import ocr, rules_v2
from ledgerlens.extraction.ocr import (
    ENV_VAR,
    OcrError,
    Tesseract,
    TesseractInfo,
    Word,
    find_executable,
    parse_tsv,
    rebuild_lines,
)
from ledgerlens.extraction.schema import Invoice
from ledgerlens.extraction.validation import validate_raw

REPO = Path(__file__).resolve().parents[3]
TUNING = REPO / "evaluations" / "datasets" / "synthetic-invoices" / "tuning-extraction-v1"

TSV_HEADER = (
    "level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\t"
    "left\ttop\twidth\theight\tconf\ttext\n"
)


def _tsv(words: Sequence[tuple[str, int, int, int, int, int]]) -> str:
    """(text, block, line, left, top, width) -> Tesseract TSV with height 20."""
    rows = [TSV_HEADER, "1\t1\t0\t0\t0\t0\t0\t0\t2480\t3508\t-1\t\n"]
    for number, (text, block, line, left, top, width) in enumerate(words, start=1):
        rows.append(
            f"5\t1\t{block}\t1\t{line}\t{number}\t{left}\t{top}\t{width}\t20\t95.5\t{text}\n"
        )
    return "".join(rows)


class FakeRunner:
    """Stands in for subprocess.run; records each call and answers by the first argument."""

    def __init__(self, answers: dict[str, tuple[int, bytes, bytes]] | None = None) -> None:
        self.answers = answers or {}
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.images_seen: list[tuple[Path, bool, bytes]] = []
        self.raise_: BaseException | None = None

    def __call__(self, args: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((args, kwargs))
        if self.raise_ is not None:
            raise self.raise_
        key = args[1]
        if key not in self.answers:  # an OCR call: the first argument is the page image
            image = Path(key)
            self.images_seen.append((image, image.exists(), image.read_bytes()))
            key = "ocr"
        code, out, err = self.answers[key]
        return subprocess.CompletedProcess(args, code, out, err)


def _tesseract(runner: FakeRunner) -> Tesseract:
    return Tesseract("tesseract-under-test", runner=runner)


# --- locating and running Tesseract ---------------------------------------------------------


def test_find_executable_prefers_the_environment_variable(tmp_path: Path) -> None:
    program = tmp_path / "tesseract.exe"
    program.write_bytes(b"")
    assert find_executable({ENV_VAR: str(program)}) == str(program)
    with pytest.raises(OcrError, match=ENV_VAR):
        find_executable({ENV_VAR: str(tmp_path / "missing.exe")})


def test_find_executable_reports_a_missing_install(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ledgerlens.extraction.ocr.shutil.which", lambda name: None)
    monkeypatch.setattr(ocr, "WINDOWS_DEFAULT", Path("Z:/nowhere/tesseract.exe"))
    with pytest.raises(OcrError, match="not found"):
        find_executable({})


def test_run_uses_an_argument_list_no_shell_a_timeout_and_one_thread() -> None:
    runner = FakeRunner({"--version": (0, b"tesseract 5.5.3\n", b"")})
    tesseract = Tesseract("C:/Program Files/Tesseract-OCR/tesseract.exe", runner=runner)
    tesseract._run(["--version"])
    args, kwargs = runner.calls[0]
    assert args == ["C:/Program Files/Tesseract-OCR/tesseract.exe", "--version"]
    assert kwargs["shell"] is False and kwargs["check"] is False
    assert kwargs["timeout"] == tesseract.timeout_s
    assert kwargs["env"]["OMP_THREAD_LIMIT"] == "1"


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        (subprocess.TimeoutExpired(["tesseract"], 1.0), "timed out"),
        (FileNotFoundError(), "could not be started"),
    ],
)
def test_run_failures_raise_ocr_error(failure: BaseException, message: str) -> None:
    runner = FakeRunner()
    runner.raise_ = failure
    with pytest.raises(OcrError, match=message):
        _tesseract(runner)._run(["--version"])


def test_a_non_zero_exit_raises_with_the_error_text() -> None:
    runner = FakeRunner({"--version": (1, b"", b"Error opening data file eng.traineddata")})
    with pytest.raises(OcrError, match="code 1: Error opening data file"):
        _tesseract(runner)._run(["--version"])


def _info_runner(
    tessdata: Path, version: bytes = b"tesseract v5.5.3.20260724\n leptonica-1.85.0\n"
) -> FakeRunner:
    listing = f'List of available languages in "{tessdata.as_posix()}/" (2):\neng\nosd\n'
    return FakeRunner({"--version": (0, version, b""), "--list-langs": (0, listing.encode(), b"")})


def test_info_records_the_version_and_the_language_data_hash(tmp_path: Path) -> None:
    (tmp_path / "eng.traineddata").write_bytes(b"trained data")
    info = _tesseract(_info_runner(tmp_path)).info()
    assert info == TesseractInfo(
        "tesseract v5.5.3.20260724", "eng", hashlib.sha256(b"trained data").hexdigest()
    )


def test_info_rejects_another_major_version_or_missing_language(tmp_path: Path) -> None:
    (tmp_path / "eng.traineddata").write_bytes(b"x")
    with pytest.raises(OcrError, match="expected Tesseract 5"):
        _tesseract(_info_runner(tmp_path, b"tesseract 4.1.1\n")).info()
    with pytest.raises(OcrError, match="no 'deu' language"):
        Tesseract("t", language="deu", runner=_info_runner(tmp_path)).info()
    (tmp_path / "eng.traineddata").unlink()
    with pytest.raises(OcrError, match=r"missing eng\.traineddata"):
        _tesseract(_info_runner(tmp_path)).info()


def _png() -> bytes:
    buffer = io.BytesIO()
    Image.new("L", (20, 10), 255).save(buffer, "PNG")
    return buffer.getvalue()


def test_words_passes_explicit_options_and_removes_the_temporary_image() -> None:
    tsv = _tsv([("Invoice", 1, 1, 100, 100, 80), ("No:", 1, 1, 190, 100, 40)])
    runner = FakeRunner({"ocr": (0, tsv.encode(), b"")})
    words = _tesseract(runner).words(_png())

    args, _ = runner.calls[0]
    assert args[2:] == ["stdout", "-l", "eng", "--oem", "1", "--psm", "3", "--dpi", "300", "tsv"]
    image, existed, content = runner.images_seen[0]
    assert existed and content == _png()
    assert not image.exists() and not image.parent.exists()  # cleaned up
    assert [w.text for w in words] == ["Invoice", "No:"]


def test_the_temporary_image_is_removed_when_tesseract_fails() -> None:
    runner = FakeRunner({"ocr": (1, b"", b"failed")})
    with pytest.raises(OcrError):
        _tesseract(runner).words(_png())
    image, existed, _ = runner.images_seen[0]
    assert existed and not image.parent.exists()


def test_malformed_tsv_raises() -> None:
    with pytest.raises(OcrError, match="header"):
        parse_tsv("not\ta\ttsv\n")
    with pytest.raises(OcrError, match="malformed"):
        parse_tsv(TSV_HEADER + "5\t1\t1\t1\t1\t1\tLEFT\t0\t1\t1\t90\tword\n")


# --- rebuilding lines -----------------------------------------------------------------------


def _word(text: str, left: int, top: int, line: int, width: int = 60) -> Word:
    return Word(text, left, top, width, 20, 90.0, (1, line, 1, 1))


def test_rows_are_rebuilt_across_tesseract_blocks_and_skew() -> None:
    # A page rotated so that y grows by 0.03 px per px of x: each visual row drifts by 60 px
    # over 2000 px, three times the word height. Tesseract split each row into two blocks.
    slope = 0.03
    words = []
    for row, top in enumerate((200, 260, 320)):
        for column, left in enumerate((100, 200, 1500, 1600, 2000)):
            block = row * 2 + (column >= 2)
            words.append(_word(f"r{row}c{column}", left, round(top + slope * left), block))
    lines = rebuild_lines(words)
    assert lines == [
        "r0c0 r0c1\tr0c2 r0c3\tr0c4",
        "r1c0 r1c1\tr1c2 r1c3\tr1c4",
        "r2c0 r2c1\tr2c2 r2c3\tr2c4",
    ]


def test_rebuilding_no_words_gives_no_lines() -> None:
    assert rebuild_lines([]) == []


# --- text source and the v2 rules -----------------------------------------------------------


def _documents(quality: str) -> list[tuple[str, bytes]]:
    manifest = json.loads((TUNING / "manifest.json").read_text("utf-8"))
    return [
        (e["template"], (TUNING / e["document"]).read_bytes())
        for e in manifest["documents"]
        if e["quality"] == quality
    ]


def test_text_source_is_decided_from_the_bytes_alone() -> None:
    runner = FakeRunner({"ocr": (0, _tsv([("Bill", 1, 1, 100, 100, 40)]).encode(), b"")})
    tesseract = _tesseract(runner)
    for _, document in _documents("digital"):
        assert rules_v2.has_text_layer(document)
        assert rules_v2.document_text(document, tesseract)[1] == "text_layer"
    assert runner.calls == []  # no OCR for a document with a text layer
    for quality in ("clean_scan", "degraded_scan"):
        for _, document in _documents(quality):
            assert not rules_v2.has_text_layer(document)
            assert rules_v2.document_text(document, tesseract) == ("Bill", "ocr")
            with pytest.raises(ValueError, match="no OCR engine"):
                rules_v2.document_text(document, None)
    # pages are rasterised at the configured dpi before OCR
    _, _, png = runner.images_seen[0]
    with Image.open(io.BytesIO(png)) as image:
        assert image.mode == "L" and round(image.info["dpi"][0]) == 300


def test_v2_rules_read_every_template_from_the_text_layer() -> None:
    for template, document in _documents("digital"):
        parsed, result = validate_raw(rules_v2.extract_invoice(document, None))
        assert parsed is not None, (template, result.issues)
        assert {"invoice_number", "invoice_date", "po_ref", "total"} <= set(
            parsed.model_dump(exclude_none=True)
        )


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("21-11-2026", "2026-11-21"),
        ("21/11/2026", "2026-11-21"),
        ("29 Jun 2026", "2026-06-29"),
        ("September 7, 2026", "2026-09-07"),
        ("Sept 7 2026", "2026-09-07"),
        ("31/02/2026", None),
        ("2026-11-21", None),
        ("\u0662\u0661/11/2026", None),  # non-ASCII digits are not dates
    ],
)
def test_v2_dates(text: str, expected: str | None) -> None:
    assert rules_v2.parse_date(text) == expected


def test_v2_rules_on_ocr_style_lines() -> None:
    text = "\n".join(
        [
            "Deccan Office Solutions\tInvoice / Bill of Supply",
            "Tax registration SYN-TX-62045",
            "Reference DOS/2026/1282\tAmount due 9,71,352.09",
            "Issue date November 5, 2026\tNet value 8,26,422.29",
            "Order reference PO-1738\tGST total 1,44,929.80",
            "Item Details Units Price GST Net amount",
            "MCB-10\tMiniature circuit breaker, 16 A, single pole, C curve, 10"
            "\t175\t240.33\t18 %\t42,057.75",
            "kA breaking capacity, DIN rail mount",
            "Thank you for your business.",
        ]
    )
    raw = rules_v2.extract_fields(text)
    assert raw == {
        "supplier_name": "Deccan Office Solutions",
        "supplier_tax_id": "SYN-TX-62045",
        "invoice_number": "DOS/2026/1282",
        "invoice_date": "2026-11-05",
        "po_ref": "PO-1738",
        "total": "971352.09",
        "subtotal": "826422.29",
        "tax_total": "144929.80",
        "lines": [
            {
                "item_code": "MCB-10",
                "description": "Miniature circuit breaker, 16 A, single pole, C curve, 10 kA "
                "breaking capacity, DIN rail mount",
                "qty": 175,
                "unit_price": "240.33",
                "tax_rate": "0.18",
                "line_net": "42057.75",
            }
        ],
    }


def test_v2_rules_read_description_first_rows() -> None:
    raw = rules_v2.extract_fields(
        "2 LED panel light, 36 W LED-12 12% 411 1,842.58 7,57,300.38 90,876.05\n"
        "Invoice Total INR 14,66,322.66"
    )
    assert raw["lines"] == [
        {
            "item_code": "LED-12",
            "description": "LED panel light, 36 W",
            "qty": 411,
            "unit_price": "1842.58",
            "tax_rate": "0.12",
            "line_net": "757300.38",
            "line_tax": "90876.05",
        }
    ]
    assert raw["total"] == "1466322.66"


# --- provider -------------------------------------------------------------------------------


def test_rules_ocr_provider_records_its_ocr_settings_and_code_fingerprint() -> None:
    info = TesseractInfo("tesseract 5.5.3", "eng", "ab" * 32)
    provider = RulesOcrProvider(Tesseract("t"), info)
    settings = provider.settings()
    assert settings["tesseract_version"] == "tesseract 5.5.3"
    assert settings["traineddata_sha256"] == "ab" * 32
    assert settings["language"] == "eng" and settings["omp_thread_limit"] == 1
    assert settings["rules_sha256"] == rules_v2_sha256()
    assert (provider.model, provider.prompt_version) == ("rules-ocr-baseline", "rules-v2")


def test_rules_v2_run_fails_before_any_document_without_tesseract(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ledgerlens.evaluation import providers
    from ledgerlens.evaluation.harness import load_config, run_experiment

    def missing() -> str:
        raise OcrError("Tesseract was not found")

    monkeypatch.setattr(providers, "find_executable", missing)
    config = tmp_path / "run.toml"
    config.write_text(
        f'experiment = "t"\ndataset = "{TUNING.as_posix()}"\nsplit = "tuning"\n'
        'provider = "rules"\nmodel = "rules-ocr-baseline"\nprompt_version = "rules-v2"\n'
        f'budget_usd = "0"\npricing = "{(REPO / "evaluations/configs/pricing.toml").as_posix()}"\n'
        f'output_dir = "{(tmp_path / "runs").as_posix()}"\n',
        encoding="utf-8",
    )
    assert load_config(config).prompt_version == "rules-v2"
    with pytest.raises(OcrError, match="not found"):
        run_experiment(config)
    assert not (tmp_path / "runs").exists()


# Verbatim rebuilt OCR text (tabs shown as \t) from real Tesseract 5.5.3 runs on tuning scans.
OCR_T1_DOC_0003 = (
    "TAX INVOICE\n"
    "Narmada Electricals and Controls\tInvoice No:\tNEC/2026/2345\n"
    "Tax ID: SYN-TX-73390\tInvoice Date:\t17-08-2026\n"
    "PO Ref:\tPO-1903\n"
    "Period:\tQ1 2026\n"
    "# Item Code Description\tQty\tRate Tax %\tNet\tTax\n"
    "1 TAPE-09\tPacking tape, 48 mm\t87\t47.75\t18%\t4,154.25\t747.77\n"
    "Subtotal\t8,78,846.70\n"
    "Tax\t1,15,259.77\n"
    "Total (INR)\t9,94,106.47\n"
)
OCR_T4_DOC_0001 = (
    "Sahyadri Packaging Works\tInvoice / Bill of Supply\n"
    "Tax registration SYN-TX-84512\n"
    "Reference\tSPW/2026/0883\tAmount due\t40,36,872.55\n"
    "Issue date\tJuly 30, 2026\tNet value\t34,48,553.89\n"
    "Order reference\tPO-1477\tGST total\t5,88,318.66\n"
    "Billing period\tFebruary 2026\n"
    "Item\tDetails\tUnits\tPrice\tGST\tNet amount\n"
    "TNR-O7\tLaser toner cartridge, black, high yield of approximately\t498\t4,763.76\t18%"
    "\t23,72,352.48\n"
    "9,000 pages, compatible remanufactured\n"
)


def test_ocr_labels_separated_from_their_values_by_a_column_gap() -> None:
    raw = rules_v2.extract_fields(OCR_T1_DOC_0003, ocr=True)
    assert {k: raw.get(k) for k in ("invoice_number", "invoice_date", "po_ref")} == {
        "invoice_number": "NEC/2026/2345",
        "invoice_date": "2026-08-17",
        "po_ref": "PO-1903",
    }
    assert (raw["subtotal"], raw["tax_total"], raw["total"]) == (
        "878846.70",
        "115259.77",
        "994106.47",
    )
    assert raw["supplier_name"] == "Narmada Electricals and Controls"
    assert raw["supplier_tax_id"] == "SYN-TX-73390"
    assert raw["service_period"] == "Q1 2026"
    assert [line["item_code"] for line in raw["lines"]] == ["TAPE-09"]


def test_several_label_value_pairs_on_one_ocr_row() -> None:
    raw = rules_v2.extract_fields(OCR_T4_DOC_0001, ocr=True)
    assert {
        k: raw[k]
        for k in ("invoice_number", "invoice_date", "po_ref", "subtotal", "tax_total", "total")
    } == {
        "invoice_number": "SPW/2026/0883",
        "invoice_date": "2026-07-30",
        "po_ref": "PO-1477",
        "subtotal": "3448553.89",
        "tax_total": "588318.66",
        "total": "4036872.55",
    }
    assert raw["service_period"] == "February 2026"
    # the header row's bare "GST" is not glued to "Net amount" as a tax total
    (line,) = raw["lines"]
    assert line["item_code"] == "TNR-07"  # OCR-only repair of the misread O
    assert line["description"].endswith("approximately 9,000 pages, compatible remanufactured")


@pytest.mark.parametrize(
    ("segments", "expected"),
    [
        (["Invoice No:", "A-1", "Total", "1,000.00"], ["Invoice No: A-1", "Total 1,000.00"]),
        (["GST", "Net amount"], ["GST", "Net amount"]),  # a money label needs an amount
        (["Reference", "Amount due", "9.00"], ["Reference", "Amount due 9.00"]),  # label, label
        (["Dated", "30 Oct 2026", "PO-1"], ["Dated 30 Oct 2026", "PO-1"]),  # joined once only
        (["Supplier Ltd", "Invoice"], ["Supplier Ltd", "Invoice"]),  # no label: never joined
    ],
)
def test_bare_labels_join_only_their_own_value(segments: list[str], expected: list[str]) -> None:
    assert rules_v2._segments("\t".join(segments)) == expected


def test_ocr_rows_drop_border_debris_and_misread_row_numbers() -> None:
    rows = [
        "1 BOOT-04\tSafety boots, steel toe\t327\t2,041.38\t18%\t667,531.26} 120,155.63",
        "3. | PPR-06\tA4 copier paper, 75 gsm (ream)\t263\t305.60\t12%\t80,372.80\t9,644.74",
        "A\tLED panel light, 36 W\tLED-12\t12%\t282\t933.52\t263,252.64 31,590.32",
    ]
    lines = rules_v2.extract_fields("\n".join(rows), ocr=True)["lines"]
    assert [(x["item_code"], x["description"], x["line_net"]) for x in lines] == [
        ("BOOT-04", "Safety boots, steel toe", "667531.26"),
        ("PPR-06", "A4 copier paper, 75 gsm (ream)", "80372.80"),
        ("LED-12", "LED panel light, 36 W", "263252.64"),
    ]


def test_ocr_repairs_never_touch_a_text_layer() -> None:
    row = "TNR-O7 Laser toner cartridge 1 10.00 18% 10.00"
    assert rules_v2.extract_fields(row)["lines"][0]["item_code"] == "TNR-O7"
    assert rules_v2.extract_fields(row, ocr=True)["lines"][0]["item_code"] == "TNR-07"
    assert rules_v2.repair_ocr_code("WIRE-1l") == "WIRE-11"
    assert rules_v2.repair_ocr_code("A4-PAPER") == "A4-PAPER"  # not LETTERS-DIGITS


def test_the_fingerprint_covers_every_module_the_rules_depend_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ledgerlens.extraction import rules_baseline

    original = rules_v2_sha256()
    for module in (rules_v2, rules_baseline, ocr):
        changed = tmp_path / f"{module.__name__}.py"
        changed.write_bytes(Path(str(module.__file__)).read_bytes() + b"# changed\n")
        with monkeypatch.context() as patch:
            patch.setattr(module, "__file__", str(changed))
            assert rules_v2_sha256() != original, module.__name__
    assert rules_v2_sha256() == original


# --- integration (only where Tesseract is installed) ----------------------------------------


def _installed() -> Tesseract | None:
    try:
        tesseract = Tesseract(find_executable())
        tesseract.info()
    except OcrError:
        return None
    return tesseract


@pytest.mark.skipif(_installed() is None, reason="Tesseract 5 with eng data is not installed")
def test_tesseract_and_rules_v2_extract_the_tuning_scans() -> None:
    """Real OCR on every tuning scan (tuning data only). Header fields and totals must be exact;
    line items must have the gold codes. Individual OCR digit errors in line values are allowed
    (Tesseract misreads one line tax on a degraded scan), so lines are not asserted exactly."""
    tesseract = _installed()
    assert tesseract is not None
    manifest = json.loads((TUNING / "manifest.json").read_text("utf-8"))
    scans = [e for e in manifest["documents"] if e["quality"] != "digital"]
    assert len(scans) == 8
    for entry in scans:
        document = (TUNING / entry["document"]).read_bytes()
        gold = Invoice.model_validate(
            json.loads((TUNING / entry["ground_truth"]).read_text("utf-8"))["invoice"]
        )
        text, source = rules_v2.document_text(document, tesseract)
        assert source == "ocr"
        parsed, result = validate_raw(rules_v2.extract_invoice(document, tesseract))
        assert parsed is not None, (entry["id"], result.issues)
        for name in HEADER_FIELDS:
            assert getattr(parsed, name) == getattr(gold, name), (entry["id"], name)
        assert [x.item_code for x in parsed.lines] == [x.item_code for x in gold.lines]
        assert ocr.ocr_pdf(document, tesseract) == text, entry["id"]  # repeatable
