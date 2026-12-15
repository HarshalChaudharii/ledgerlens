# OCR setup: Tesseract 5 (for the rules-v2 baseline)

The rule-based baseline version 2 (`rules-v2`) reads image-only (scanned) PDFs with **Tesseract 5**, through its command-line program. Tesseract is an external program, not a Python package. **Normal tests do not need it:** they mock it, and the one integration test is skipped when it is absent. A rules-v2 evaluation run does need it, and checks it before reading any document. See ADR-0005.

## Install (Windows)

1. Download the UB Mannheim 64-bit installer for Tesseract **5.5.3**: `tesseract-ocr-w64-setup-5.5.3.20260724.exe`. It is linked from <https://github.com/UB-Mannheim/tesseract/wiki> and hosted on the tesseract-ocr GitHub releases page.
2. Run it and keep the default location, `C:\Program Files\Tesseract-OCR`. **English** language data is included by default, so no extra languages are needed.
3. Adding it to `PATH` is optional. LedgerLens looks for Tesseract in this order:
   1. the `LEDGERLENS_TESSERACT_CMD` environment variable, which is the full path to `tesseract.exe`;
   2. `tesseract` on `PATH`;
   3. `C:\Program Files\Tesseract-OCR\tesseract.exe`.

On Linux or macOS, install Tesseract 5 and its English data with the system package manager (for example `apt install tesseract-ocr tesseract-ocr-eng`). The installed version is recorded with every run, so results from a different build are distinguishable.

## Verify

```
"C:\Program Files\Tesseract-OCR\tesseract.exe" --version      # first line: tesseract v5.5.3...
"C:\Program Files\Tesseract-OCR\tesseract.exe" --list-langs   # must list: eng
cd backend
uv run pytest tests/extraction/test_ocr_and_rules_v2.py -W error   # the integration test now runs instead of being skipped
```

The integration test OCRs all 8 tuning scans. It requires exact header fields, totals and item codes, and identical output on a repeat. It was verified with 5.5.3; another build may read some characters differently.

## How it is run

- **Program call:** an argument list with `shell=False`, explicit `-l eng --oem 1 --psm 3 --dpi 300` and TSV output, a timeout of 120 s per page, and `OMP_THREAD_LIMIT=1`. Single-threaded runs give repeatable output.
- **Page images:** pages are rasterised by pypdfium2 at 300 dpi in grayscale. They are written to a private temporary directory, which is removed on every path, including failures.
- **Failures:** a non-zero exit, a timeout or malformed output fails that document (recorded as a provider error and scored as a failure). Nothing is retried.
- **Recorded in each run manifest (`provider_settings`):**
  - the `tesseract --version` first line;
  - the SHA-256 of `eng.traineddata`, because the installer does not document which English model variant it ships;
  - the OCR settings;
  - a SHA-256 of the rules-v2 and OCR source code (`rules_sha256`), proving which frozen version ran.

  The executable's path is not recorded.
- **When OCR is used:** a document goes to OCR only when **no page has a text layer**, decided from the PDF bytes alone. Dataset metadata such as `quality` is scorer-side and is never consulted.
