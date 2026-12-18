# M3 matching detection: clean input and end to end

- Scenario set `dev-matching-v2` (spec version 2), fingerprint `fb288e7ab4fddd9fef3d47e2c7e3a9b2fdb50b523c4870a76c76e81a18cf267b`.
- Dataset `dev-extraction-v1` `10dd64f48ef0f97841fca0b405fe980c853dcd30a33fc26a5062e5311bf58c09`.
- Runs: `rules-v2` = `../evaluations/results/2026-12-15-m2-08-rules-dev/run` (manifest sha256 `bc19b446d03a…`); `luna` = `../evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/luna-run` (manifest sha256 `b5f6faeb7c7b…`).
- Leakage audit: 50 files opened during detection, none on the scorer side.
- Labels are not scored here (M5). Failed extractions are kept: routed to manual review, no flags.

## Overview

| | clean | rules-v2 | luna |
|---|---|---|---|
| Extraction coverage (schema-valid invoices) | 50/50 | 47/50 | 50/50 |
| Extraction identical to ground truth in every field (†) | n/a | 21/50 | 46/50 |
| Status agrees | 50/50 | 45/50 | 50/50 |
| Route agrees | 50/50 | 46/50 | 50/50 |
| Status, route and all four flags agree | 50/50 | 45/50 | 50/50 |
| Extraction failures | none | doc-0016, doc-0028, doc-0048 | none |

(†) Every schema field, descriptions and notes included: stricter than M2's scored fields, so it is not M2's exact-match rate. A difference may not affect matching.

## Per rule

### `price_discrepancy`

| Source | TP | FP | FN | TN | Precision | Recall |
|---|---|---|---|---|---|---|
| clean | 10 | 0 | 0 | 40 | 1.0 | 1.0 |
| rules-v2 | 8 | 0 | 2 | 40 | 1.0 | 0.8 |
| luna | 10 | 0 | 0 | 40 | 1.0 | 1.0 |

### `quantity_discrepancy`

| Source | TP | FP | FN | TN | Precision | Recall |
|---|---|---|---|---|---|---|
| clean | 7 | 0 | 0 | 43 | 1.0 | 1.0 |
| rules-v2 | 7 | 0 | 0 | 43 | 1.0 | 1.0 |
| luna | 7 | 0 | 0 | 43 | 1.0 | 1.0 |

### `potential_duplicate`

| Source | TP | FP | FN | TN | Precision | Recall |
|---|---|---|---|---|---|---|
| clean | 8 | 0 | 0 | 42 | 1.0 | 1.0 |
| rules-v2 | 7 | 0 | 1 | 42 | 1.0 | 0.875 |
| luna | 8 | 0 | 0 | 42 | 1.0 | 1.0 |

### `missing_authorization`

| Source | TP | FP | FN | TN | Precision | Recall |
|---|---|---|---|---|---|---|
| clean | 6 | 0 | 0 | 44 | 1.0 | 1.0 |
| rules-v2 | 6 | 0 | 0 | 44 | 1.0 | 1.0 |
| luna | 6 | 0 | 0 | 44 | 1.0 | 1.0 |

## Statuses

| Source | Counts |
|---|---|
| clean | matched 47, supplier_conflict 1, unknown_supplier 1, unmatched_po 1 |
| rules-v2 | extraction_failed 3, invalid_arithmetic 2, matched 43, supplier_conflict 1, unknown_supplier 1 |
| luna | matched 47, supplier_conflict 1, unknown_supplier 1, unmatched_po 1 |

## End-to-end errors and their cause

### rules-v2: 5 documents wrong

| Document | Cause | Extraction differs in | §5 | Got | Expected |
|---|---|---|---|---|---|
| doc-0002 | extraction | lines, notes | invalid | invalid_arithmetic, manual_review, - | matched, clear, - |
| doc-0016 | extraction | failed | n/a | extraction_failed, manual_review, - | matched, exceptions, price_discrepancy |
| doc-0028 | extraction | failed | n/a | extraction_failed, manual_review, - | matched, exceptions, potential_duplicate |
| doc-0045 | extraction | lines | invalid | invalid_arithmetic, manual_review, - | matched, exceptions, price_discrepancy |
| doc-0048 | extraction | failed | n/a | extraction_failed, manual_review, - | unmatched_po, manual_review, - |

### luna: 0 documents wrong
