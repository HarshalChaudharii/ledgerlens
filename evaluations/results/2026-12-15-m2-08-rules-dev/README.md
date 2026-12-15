# m2-08-rules-dev (2026-12-15)

**Stage: development-scale evaluation (EVALUATION §11). This is one arm of the M2 step 8 comparison, not a benchmark claim.**

This is the frozen rules + OCR baseline (`rules-ocr-baseline`, prompt `rules-v2`) on the 50 synthetic invoices of `dev-extraction-v1`. It was run **exactly once**, after the freeze. The Luna arm has not been run.

## Provenance

| Item | Value |
|---|---|
| Frozen commit | `df0e9a3df16bd2cfa283d9da9466d73ec8c894cb` (`git_dirty: false`) |
| Frozen fingerprint | `rules_sha256 = 8f63407286c63f59285c7cc42aa8b92292eb89edc10661cf3c900048b15f3157` (covers `rules_v2.py`, `rules_baseline.py`, `ocr.py`) |
| Fingerprint check | recomputed at HEAD before the run; it matched the frozen value, and the run manifest records the same value |
| Dataset | `synthetic-invoices/dev-extraction-v1`, sha256 `10dd64f48ef0f97841fca0b405fe980c853dcd30a33fc26a5062e5311bf58c09`, seed 20261215 |
| OCR | Tesseract `v5.5.3.20260724`, `eng.traineddata` sha256 `7d4322bd…170b2`, `--oem 1 --psm 3 --dpi 300`, `OMP_THREAD_LIMIT=1` |
| Run | `20261214T191042Z-m2-08-rules-dev` (UTC timestamp), status `completed`, 50 of 50 documents, 0 provider errors, cost $0 |
| Leakage checks | `label_perturbation_invariant`: passed. `scorer_only_paths_untouched`: passed |

Command, from `backend/`:

```
uv run python -m ledgerlens.evaluation --config ../evaluations/configs/m2-08-rules-dev.toml
```

The report was generated offline from the saved artifacts:

```
uv run python -m ledgerlens.evaluation.compare ../evaluations/results/2026-12-15-m2-08-rules-dev/run --dataset ../evaluations/datasets/synthetic-invoices/dev-extraction-v1 --labels rules-v2 --out ../evaluations/results/2026-12-15-m2-08-rules-dev
```

## Files

- **`run/`:** the complete, unmodified run output, copied from the git-ignored `evaluations/runs/`. The copies are sha256-identical to the originals.

  | File | sha256 |
  |---|---|
  | `manifest.json` | `bc19b446d03ab0ccb064efc74a3e8fb9c7dfc9375a8eb0b07f7c9dfa524d4f41` |
  | `predictions.jsonl` | `a41572b1860cef51552a3d9b55be4ecac6e2bbe386f84e7a230a1431e88e17c2` |
  | `scores.jsonl` | `84de3e6fd025891f936095d641e4717ee25e95f0f6026ce11a901ce82474970a` |
  | `metrics.json` | `1fb489e5a6228cf358d1618f04a98e2d1ca60e228782416fa54b6d69a6eefb56` |
  | `diagnostics.json` | `5a6cbd54b9b5ae904613ddf203f02e1a7be0f3562ee260b1c98d87acbd9d3b29` |
  | `differences.jsonl` | `b4089ef7e49ae1c4b5f4a98d8ea2d1cdb37a250a6f62a38c2cb7ceaa0b3cb52e` |

- **`report.json` and `report.md`:** every metric, broken down by template, quality and format. They also list every document that is not exact, and every difference from gold.

## Results

| Metric | Value |
|---|---|
| Document exact match | **45/50 (90.0%)** |
| Full-transcription match (secondary) | 21/50 (42.0%); see below |
| Header P / R / F1 | 1.000 / 0.939 / 0.968 (TP 368, FP 0, FN 24) |
| Strict line P / R / F1 | 0.988 / 0.932 / 0.959 (TP 164, FP 2, FN 12) |
| Monetary accuracy (gold-anchored, end to end; primary) | 554/594 (93.3%) |
| Monetary accuracy among schema-valid documents (secondary) | 554/558 (99.3%) |
| Total correct | 47/50 (94.0%) |
| Schema failures | 3/50 (6.0%) |
| Validation outcomes | valid 43, rounding_warning 2, invalid 5 |
| Validation equal to the generator's expected outcome | 45/50 |
| Silent corruption | **0** of the 5 documents with a money error |
| Unsupported optional-field predictions | 0 of 150 opportunities |
| Latency P50 / P95 | 0.019 s / 2.834 s |
| Silent primary exact-match errors (secondary) | 0: both schema-valid non-exact documents validate `invalid` |
| Validated documents with any transcription difference (secondary) | 23 of 43 documents validating `valid`, all `notes` omissions |
| Unsupported line-tax predictions (secondary) | 0 of 83 aligned lines without a printed line tax |
| Full transcription, digital / scanned (secondary) | 16/30 / 5/20 |

**Conditional monetary accuracy** counts only the 47 schema-valid documents. It was added after GPT's review of this result, as a secondary diagnostic for both systems; the primary figure is unchanged. The 4 wrong values are in doc-0002 (2) and doc-0045 (2).

**Silent corruption** means a document with a wrong money value whose prediction still validates. Each of the 5 documents with a money error either failed the schema (3) or was flagged `invalid` by the arithmetic validation (2).

**Full-transcription match is low because of `notes`.** rules-v2 has no rule for the optional free-text `notes` field, so every printed note in the 47 schema-valid documents (25) is an omission. For 24 of the 29 non-matches, the missing note is the only difference; the other 5 are the failures analysed below. `notes` is not a primary field, so this does not affect the primary metrics.

### By quality

These breakdowns are descriptive: each group holds different invoices.

| | digital (30) | clean scan (10) | degraded scan (10) |
|---|---|---|---|
| Documents exact | 30/30 | 7/10 | 8/10 |
| Money values correct | 361/361 | 70/90 | 123/143 |
| Header F1 / line F1 | 1.000 / 1.000 | 0.887 / 0.884 | 0.947 / 0.894 |
| Schema failures | 0 | 2 | 1 |
| Latency P50 / P95 (s) | 0.012 / 0.077 | 1.465 / 2.347 | 1.985 / 3.459 |

Every error is on a scan. On digital PDFs, the text-layer rules are exact on all 30 documents. That is expected: the rules were written for these templates.

### By template and amount format

| | T1 (13) | T2 (13) | T3 (12) | T4 (12) | Indian (25) | Western (25) |
|---|---|---|---|---|---|---|
| Documents exact | 11 | 13 | 10 | 11 | 21 | 24 |
| Money values correct | 147/177 | 139/139 | 166/174 | 102/104 | 258/296 | 296/298 |
| Schema failures | 2 | 0 | 1 | 0 | 3 | 0 |

Four of the five failures are on Indian-format scans. The cause is the OCR reading of Indian digit grouping (below). The groups are small, so a one-document difference is 8 percentage points.

## Failure analysis (all 5 failures, none excluded)

I diagnosed each failure from the OCR text, which I re-ran on these 5 documents only, and from the saved predictions. **Nothing was changed in response.** rules-v2 stays frozen.

| Document | Template, quality, format | What happened | Outcome |
|---|---|---|---|
| doc-0016 | T1, clean scan, Indian | OCR read the subtotal `2,21,232.31` as `2,21 ,232.31`. The stray space makes it an unparseable amount, so the required `subtotal` is missing. Every other primary field was correct (the optional `notes` was also omitted). | Schema failure (fails closed) |
| doc-0048 | T3, clean scan, Indian | Same cause: `INR 7,31 ,823.99` on the "Taxable Amount" row, so the required `subtotal` is missing. Every other primary field was correct (the optional `notes` was also omitted). | Schema failure (fails closed) |
| doc-0028 | T1, degraded scan, Indian | OCR read the invoice date `14-04-2026` as `44-04-2026`. That is not a valid date, so the required `invoice_date` is missing. Every other primary field was correct (the optional `notes` was also omitted). | Schema failure (fails closed) |
| doc-0002 | T4, clean scan, Indian | OCR read the line net `1,41,827.25` as `1,41 827.25` (a comma lost). The `HAT-02` row no longer matches the row pattern, so it was treated as a continuation of the previous wrapped description. One line is missing, and the description of the line before is corrupted. | Validation `invalid`: caught |
| doc-0045 | T3, degraded scan, Western | OCR read `1` as `4` twice: line net `1,236,744.00` as `4,236,744.00`, and unit price `1,235.07` as `4,235.07`. This is the same confusion seen on tuning doc-0014. | Validation `invalid`: caught |

**What the failures show:**
- **Three failure modes, all from OCR on scans:**
  - a space or missing comma inside Indian digit grouping;
  - `1` read as `4` on degraded scans;
  - a digit misread that produces an impossible date.
- **None are silent.** Missing required fields fail the schema. Wrong values break the invoice arithmetic, so the document is reported `invalid` rather than accepted.
- **The rules do not repair values to satisfy the arithmetic,** by design (ADR-0005).

### OCR-specific repair heuristics: limitation

rules-v2 applies three repairs to OCR text only (never to a text layer). Each was introduced from a tuning-set observation:

1. In a `LETTERS-DIGITS` item code, the letter `O` becomes `0`, and `I` or `l` becomes `1`, in the digit part (`TNR-O7` becomes `TNR-07`).
2. A leading standalone token that is one character, or one to three digits with an optional dot, is dropped as a misread row number (when more tokens follow).
3. Table-border characters `|{}[]` are stripped from token ends.

On this development set, no repair was seen to corrupt a value. Item codes are 166/166 correct **among aligned lines**; relative to all 176 expected lines, 166/176 aligned item codes are correct (the 10 unaligned lines belong to the three schema failures and doc-0002's missing line). The one corrupted description (doc-0002) comes from the row-pattern miss above, not from a repair. **This is not evidence that the repairs are safe.** The development set uses the same four templates, whose codes and descriptions follow these conventions. On unfamiliar invoices, these repairs could corrupt legitimate values, for example:
- a code whose digit part really contains `O` or `I`;
- a description or code that begins with a single character or a short number;
- text that really contains a bracket.

This is to be measured on unseen templates (the Codex-authored held-out split), not by further tuning.

## Reproducibility

- **Re-scoring:** `compare` re-scored all 50 documents from `predictions.jsonl` with the primary scorer. All 50 saved score rows and `metrics.json` reproduced exactly, and the dataset files and fingerprint were hash-verified. Generating the report twice gives a byte-identical `report.json` (tested).
- **Repeatability:** the harness's perturbation check re-extracted every document with the ground truth perturbed, and it passed: repeated extraction produced identical structured predictions (predictions, request hashes and errors). It does not compare the intermediate OCR text directly. Separately, the diagnostic re-OCR of the 5 failing documents gave text consistent with the saved predictions.
- **Not repeated:** the development evaluation itself was run once, as instructed.

Latency was measured on one development machine with `OMP_THREAD_LIMIT=1`. It is not a performance claim.
