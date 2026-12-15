# Extraction report: rules-v2

## Provenance

- `git_commit`: df0e9a3df16bd2cfa283d9da9466d73ec8c894cb
- `git_dirty`: False
- `dataset.sha256`: 10dd64f48ef0f97841fca0b405fe980c853dcd30a33fc26a5062e5311bf58c09
- `dataset.split`: development
- `model.provider`: rules
- `model.model`: rules-ocr-baseline
- `model.served_models`: []
- `model.temperature`: —
- `prompt_version`: rules-v2
- `amount_mode`: normalised
- `provider_settings.prompt_sha256`: —
- `provider_settings.schema_sha256`: —
- `provider_settings.max_output_tokens`: —
- `provider_settings.reasoning_effort`: —
- `provider_settings.detail`: —
- `pricing_table`: pricing.toml@2026-12-14
- `budget_usd`: 0
- `status`: completed
- `experiment`: m2-08-rules-dev
- `config_file`: m2-08-rules-dev.toml
- `seed`: 20261215
- `started_at`: 2026-12-14T19:10:42.317622+00:00
- `leakage_checks`: {'label_perturbation_invariant': {'reason': None, 'status': 'passed'}, 'scorer_only_paths_untouched': {'reason': None, 'status': 'passed'}}
- `provider_settings.dpi`: 300
- `provider_settings.language`: eng
- `provider_settings.ocr_engine`: tesseract
- `provider_settings.oem`: 1
- `provider_settings.omp_thread_limit`: 1
- `provider_settings.psm`: 3
- `provider_settings.rules_sha256`: 8f63407286c63f59285c7cc42aa8b92292eb89edc10661cf3c900048b15f3157
- `provider_settings.tesseract_version`: tesseract v5.5.3.20260724
- `provider_settings.text_source`: the PDF text layer if any page has one, otherwise Tesseract OCR
- `provider_settings.timeout_s`: 120.000
- `provider_settings.traineddata_sha256`: 7d4322bd2a7749724879683fc3912cb542f19906c83bcc1a52132556427170b2

Re-scored from the saved predictions: 50 saved score rows and `metrics.json` reproduced exactly.

## Primary metrics (EVALUATION §5)

| Metric | rules-v2 |
|---|---|
| Served model |  |
| Header P / R / F1 | 1.000 / 0.939 / 0.968 (TP 368, FP 0, FN 24) |
| Strict line P / R / F1 | 0.988 / 0.932 / 0.959 (TP 164, FP 2, FN 12) |
| Document exact match | 0.900 (45/50) |
| Total exact match | 0.940 |
| Schema failure rate | 0.060 |
| Validation outcomes | {'invalid': 5, 'rounding_warning': 2, 'valid': 43} |
| Tokens in / out | 0 / 0 |
| Estimated tokens in / out | 0 / 0 |
| Cost (USD) | 0.000000 |
| Cost per invoice (USD) | 0.000000 |
| Cost per exact document (USD) | 0.000000 |
| Latency P50 / P95 (s) | 0.02 / 2.83 |
| Provider errors | 0 |

| Diagnostic | rules-v2 |
|---|---|
| Unsupported optional-field predictions | 0 of 150 opportunities (rate 0.000) |
| Full transcription exact match | 0.420 (21/50) |
| Differences vs gold, by kind | {'missing_line': 1, 'omission': 25, 'schema_failure': 3, 'substitution': 3} |

| Extraction metric | rules-v2 |
|---|---|
| Documents exact | 45/50 (90.0%) |
| Total correct | 47/50 (94.0%) |
| Money values correct | 554/594 (93.3%) |
| Money correct, schema-valid only (secondary) | 554/558 (99.3%) |
| Header F1 / line F1 | 0.968 / 0.959 |
| Schema failures | 3/50 (6.0%) |
| Provider errors | 0 |
| Validation = expected | 45/50 (90.0%) |
| Silent corruption | 0/5 (0.0%) of documents with a money error |
| Latency P50 / P95 (s) | 0.019 / 2.834 |
| Full transcription match (secondary) | 21/50 (42.0%) |
| Silent primary exact-match errors (secondary) | 0 of 50 documents; schema-valid non-exact by validation: {'invalid': 2} |
| Validated with any transcription difference (secondary) | 23/43 (53.5%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 83 aligned lines without a printed line tax |

Silently corrupted documents: none.

| Header field F1 | value |
|---|---|
| invoice_date | 0.969 |
| invoice_number | 0.969 |
| po_ref | 0.969 |
| subtotal | 0.969 |
| supplier_name | 0.969 |
| supplier_tax_id | 0.963 |
| tax_total | 0.969 |
| total | 0.969 |

| Line field accuracy | correct / total |
|---|---|
| description | 165/166 |
| item_code | 166/166 |
| line_net | 165/166 |
| line_tax | 83/83 |
| qty | 166/166 |
| tax_rate | 166/166 |
| unit_price | 165/166 |

## Breakdowns

Descriptive: each group holds different invoices, so a difference between groups is not the isolated effect of the grouping variable.

### By template

| template | T1 | T2 | T3 | T4 |
|---|---|---|---|---|
| Documents exact | 11/13 (84.6%) | 13/13 (100.0%) | 10/12 (83.3%) | 11/12 (91.7%) |
| Total correct | 11/13 (84.6%) | 13/13 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) |
| Money values correct | 147/177 (83.1%) | 139/139 (100.0%) | 166/174 (95.4%) | 102/104 (98.1%) |
| Money correct, schema-valid only (secondary) | 147/147 (100.0%) | 139/139 (100.0%) | 166/168 (98.8%) | 102/104 (98.1%) |
| Header F1 / line F1 | 0.916 / 0.905 | 1.000 / 1.000 | 0.957 / 0.945 | 1.000 / 0.985 |
| Schema failures | 2/13 (15.4%) | 0/13 (0.0%) | 1/12 (8.3%) | 0/12 (0.0%) |
| Provider errors | 0 | 0 | 0 | 0 |
| Validation = expected | 11/13 (84.6%) | 13/13 (100.0%) | 10/12 (83.3%) | 11/12 (91.7%) |
| Silent corruption | 0/2 (0.0%) of documents with a money error | 0/0 of documents with a money error | 0/2 (0.0%) of documents with a money error | 0/1 (0.0%) of documents with a money error |
| Latency P50 / P95 (s) | 0.016 / 3.216 | 0.077 / 1.985 | 0.014 / 2.103 | 0.014 / 3.459 |
| Full transcription match (secondary) | 6/13 (46.2%) | 5/13 (38.5%) | 4/12 (33.3%) | 6/12 (50.0%) |
| Silent primary exact-match errors (secondary) | 0 of 13 documents; schema-valid non-exact by validation: none | 0 of 13 documents; schema-valid non-exact by validation: none | 0 of 12 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 12 documents; schema-valid non-exact by validation: {'invalid': 1} |
| Validated with any transcription difference (secondary) | 5/11 (45.5%) of documents validating `valid` | 7/11 (63.6%) of documents validating `valid` | 6/10 (60.0%) of documents validating `valid` | 5/11 (45.5%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 0 aligned lines without a printed line tax | 0 of 50 aligned lines without a printed line tax | 0 of 0 aligned lines without a printed line tax | 0 of 33 aligned lines without a printed line tax |

### By quality

| quality | clean_scan | degraded_scan | digital |
|---|---|---|---|
| Documents exact | 7/10 (70.0%) | 8/10 (80.0%) | 30/30 (100.0%) |
| Total correct | 8/10 (80.0%) | 9/10 (90.0%) | 30/30 (100.0%) |
| Money values correct | 70/90 (77.8%) | 123/143 (86.0%) | 361/361 (100.0%) |
| Money correct, schema-valid only (secondary) | 70/72 (97.2%) | 123/125 (98.4%) | 361/361 (100.0%) |
| Header F1 / line F1 | 0.887 / 0.884 | 0.947 / 0.894 | 1.000 / 1.000 |
| Schema failures | 2/10 (20.0%) | 1/10 (10.0%) | 0/30 (0.0%) |
| Provider errors | 0 | 0 | 0 |
| Validation = expected | 7/10 (70.0%) | 8/10 (80.0%) | 30/30 (100.0%) |
| Silent corruption | 0/3 (0.0%) of documents with a money error | 0/2 (0.0%) of documents with a money error | 0/0 of documents with a money error |
| Latency P50 / P95 (s) | 1.465 / 2.347 | 1.985 / 3.459 | 0.012 / 0.077 |
| Full transcription match (secondary) | 1/10 (10.0%) | 4/10 (40.0%) | 16/30 (53.3%) |
| Silent primary exact-match errors (secondary) | 0 of 10 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 10 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 30 documents; schema-valid non-exact by validation: none |
| Validated with any transcription difference (secondary) | 5/6 (83.3%) of documents validating `valid` | 4/8 (50.0%) of documents validating `valid` | 14/29 (48.3%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 11 aligned lines without a printed line tax | 0 of 22 aligned lines without a printed line tax | 0 of 50 aligned lines without a printed line tax |

### By amount_format

| amount_format | indian | western |
|---|---|---|
| Documents exact | 21/25 (84.0%) | 24/25 (96.0%) |
| Total correct | 22/25 (88.0%) | 25/25 (100.0%) |
| Money values correct | 258/296 (87.2%) | 296/298 (99.3%) |
| Money correct, schema-valid only (secondary) | 258/260 (99.2%) | 296/298 (99.3%) |
| Header F1 / line F1 | 0.934 / 0.938 | 1.000 / 0.978 |
| Schema failures | 3/25 (12.0%) | 0/25 (0.0%) |
| Provider errors | 0 | 0 |
| Validation = expected | 21/25 (84.0%) | 24/25 (96.0%) |
| Silent corruption | 0/4 (0.0%) of documents with a money error | 0/1 (0.0%) of documents with a money error |
| Latency P50 / P95 (s) | 0.024 / 3.216 | 0.019 / 2.361 |
| Full transcription match (secondary) | 8/25 (32.0%) | 13/25 (52.0%) |
| Silent primary exact-match errors (secondary) | 0 of 25 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 25 documents; schema-valid non-exact by validation: {'invalid': 1} |
| Validated with any transcription difference (secondary) | 12/20 (60.0%) of documents validating `valid` | 11/23 (47.8%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 36 aligned lines without a printed line tax | 0 of 47 aligned lines without a printed line tax |

### By medium

| medium | digital | scanned |
|---|---|---|
| Documents exact | 30/30 (100.0%) | 15/20 (75.0%) |
| Total correct | 30/30 (100.0%) | 17/20 (85.0%) |
| Money values correct | 361/361 (100.0%) | 193/233 (82.8%) |
| Money correct, schema-valid only (secondary) | 361/361 (100.0%) | 193/197 (98.0%) |
| Header F1 / line F1 | 1.000 / 1.000 | 0.918 / 0.891 |
| Schema failures | 0/30 (0.0%) | 3/20 (15.0%) |
| Provider errors | 0 | 0 |
| Validation = expected | 30/30 (100.0%) | 15/20 (75.0%) |
| Silent corruption | 0/0 of documents with a money error | 0/5 (0.0%) of documents with a money error |
| Latency P50 / P95 (s) | 0.012 / 0.077 | 1.836 / 3.216 |
| Full transcription match (secondary) | 16/30 (53.3%) | 5/20 (25.0%) |
| Silent primary exact-match errors (secondary) | 0 of 30 documents; schema-valid non-exact by validation: none | 0 of 20 documents; schema-valid non-exact by validation: {'invalid': 2} |
| Validated with any transcription difference (secondary) | 14/29 (48.3%) of documents validating `valid` | 9/14 (64.3%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 50 aligned lines without a printed line tax | 0 of 33 aligned lines without a printed line tax |

## Documents that are not an exact match (5)

| Document | Template | Quality | Format | Schema failure | Validation (expected) | Money correct | Lines TP/FP/FN |
|---|---|---|---|---|---|---|---|
| doc-0002 | T4 | clean_scan | indian | False | invalid (valid) | 5/7 | 1/0/1 |
| doc-0016 | T1 | clean_scan | indian | True | invalid (valid) | 0/12 | 0/0/3 |
| doc-0028 | T1 | degraded_scan | indian | True | invalid (valid) | 0/18 | 0/0/5 |
| doc-0045 | T3 | degraded_scan | western | False | invalid (valid) | 19/21 | 4/2/2 |
| doc-0048 | T3 | clean_scan | indian | True | invalid (valid) | 0/6 | 0/0/1 |

## Every difference from gold (scorer-aligned, by gold line index)

| Document | Field | Gold | Predicted | Kind |
|---|---|---|---|---|
| doc-0001 | notes | payment due within 30 days of the invoice date. | — | omission |
| doc-0002 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0002 | lines[0].description | high-visibility vest, fluorescent orange, two reflective bands, front zip, size xl | high-visibility vest, fluorescent orange, two reflective bands, front zip, size xl hat-02 hard hat with chin strap, hdpe shell, six-point ratchet 381 372.25 18% 1,41 827.25 harness, white, with sweatband | substitution |
| doc-0002 | lines[1] | HAT-02 | — | missing_line |
| doc-0006 | notes | please quote the invoice number with your payment. | — | omission |
| doc-0007 | notes | thank you for your business. | — | omission |
| doc-0008 | notes | thank you for your business. | — | omission |
| doc-0010 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0011 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0012 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0013 | notes | please quote the invoice number with your payment. | — | omission |
| doc-0016 | document | — | — | schema_failure |
| doc-0018 | notes | thank you for your business. | — | omission |
| doc-0022 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0024 | notes | thank you for your business. | — | omission |
| doc-0025 | notes | thank you for your business. | — | omission |
| doc-0026 | notes | payment due within 30 days of the invoice date. | — | omission |
| doc-0028 | document | — | — | schema_failure |
| doc-0029 | notes | thank you for your business. | — | omission |
| doc-0030 | notes | payment due within 30 days of the invoice date. | — | omission |
| doc-0032 | notes | payment due within 30 days of the invoice date. | — | omission |
| doc-0034 | notes | thank you for your business. | — | omission |
| doc-0036 | notes | thank you for your business. | — | omission |
| doc-0037 | notes | please quote the invoice number with your payment. | — | omission |
| doc-0038 | notes | payment due within 30 days of the invoice date. | — | omission |
| doc-0039 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0042 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0043 | notes | goods delivered to the pune warehouse. | — | omission |
| doc-0045 | lines[1].line_net | 1236744.00 | 4236744.00 | substitution |
| doc-0045 | lines[5].unit_price | 1235.07 | 4235.07 | substitution |
| doc-0048 | document | — | — | schema_failure |
| doc-0049 | notes | payment due within 30 days of the invoice date. | — | omission |
