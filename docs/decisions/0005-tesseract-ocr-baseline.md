# ADR-0005: Tesseract 5 (command line) as the OCR engine of the rules baseline

- Status: Accepted (approved for M2 step 8, 2026-12-14)
- Date: 2026-12-14

## Context

M2 compares multimodal LLM extraction with a "traditional" baseline: the text layer plus rules, and OCR plus rules for scanned (image-only) PDFs. The baseline needs an OCR engine that:
- is free and local, with no paid API;
- is widely used, so the comparison is credible;
- has reproducible output;
- adds as little to the dependency tree as possible.

The candidates checked on 2026-12-14:
- **Tesseract 5.5.3:** C++, Apache-2.0, verified from the upstream LICENSE. The Windows build comes from UB Mannheim.
- **RapidOCR 3.10.1:** ONNX models; pulls opencv-headless, numpy, shapely, omegaconf and requests, with onnxruntime added separately.
- **EasyOCR:** needs PyTorch.
- **pytesseract 0.3.13:** only a wrapper around the same Tesseract program. It adds nothing we need and has no Python 3.13 classifier.

## Decision

- **Engine:** Tesseract **5.x** with English data (5.5.3 on the primary dev machine).
- **Integration:** called directly through `subprocess`: an argument list, no shell, a timeout, explicit language, `OMP_THREAD_LIMIT=1`, exit-code checks and safe temporary-file cleanup (`backend/src/ledgerlens/extraction/ocr.py`).
- **No Python OCR package** is added. Pillow becomes an explicit direct dependency, for rasterising and the synthetic scans.
- **Provenance:** the version line, the language-data SHA-256 and the OCR settings are recorded in each run manifest.
- **Installation:** documented in `docs/OCR-SETUP.md`. Normal tests mock the program.
- **Scope:** no other OCR engine is added in M2. The comparison measures one credible traditional baseline, not an OCR benchmark.

## Consequences

- No new Python dependencies or model downloads. However, a rules-v2 run requires a system install, which the harness checks before reading any document.
- **Output can change** between Tesseract builds or language-data variants. The recorded version and traineddata hash make such a change visible. They do not prevent it.
- The baseline's quality on scans is bounded by Tesseract with default page segmentation and our line reconstruction. A stronger OCR engine could narrow the gap to the LLM, so claims name the engine.
- CI does not install Tesseract. The OCR integration test is skipped there, while the mocked wrapper tests always run.
