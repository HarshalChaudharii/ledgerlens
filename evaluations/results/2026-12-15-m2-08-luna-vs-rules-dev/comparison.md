## Configuration

- **Differs:** `git_commit`: df0e9a3df16bd2cfa283d9da9466d73ec8c894cb vs fdab5108c4e2a19dd7e04362d472c278666bb502
- **Differs:** `model.provider`: rules vs openai
- **Differs:** `model.model`: rules-ocr-baseline vs gpt-6-luna
- **Differs:** `model.served_models`: [] vs ['gpt-6-luna']
- **Differs:** `prompt_version`: rules-v2 vs openai-extract-raw-v1
- **Differs:** `amount_mode`: normalised vs raw
- **Differs:** `provider_settings.prompt_sha256`: None vs 0ff87fe9ef1b9b2ea02ef7207c38e0333199376bdea6d6ec34f28dc3032e385a
- **Differs:** `provider_settings.schema_sha256`: None vs e29dfacedef97230001dc30c07c30e2092f0e6219f69f275f0e90349a4f131db
- **Differs:** `provider_settings.max_output_tokens`: None vs 4000
- **Differs:** `provider_settings.reasoning_effort`: None vs none
- **Differs:** `provider_settings.detail`: None vs high
- **Differs:** `budget_usd`: 0 vs 0.20
- Identical: `git_dirty`, `dataset.sha256`, `dataset.split`, `model.temperature`, `pricing_table`

## Primary metrics (EVALUATION §5)

| Metric | rules-ocr | luna-b |
|---|---|---|
| Served model |  | gpt-6-luna |
| Header P / R / F1 | 1.000 / 0.939 / 0.968 (TP 368, FP 0, FN 24) | 0.997 / 0.997 / 0.997 (TP 391, FP 1, FN 1) |
| Strict line P / R / F1 | 0.988 / 0.932 / 0.959 (TP 164, FP 2, FN 12) | 1.000 / 1.000 / 1.000 (TP 176, FP 0, FN 0) |
| Document exact match | 0.900 (45/50) | 0.980 (49/50) |
| Total exact match | 0.940 | 1.000 |
| Schema failure rate | 0.060 | 0.000 |
| Validation outcomes | {'invalid': 5, 'rounding_warning': 2, 'valid': 43} | {'invalid': 0, 'rounding_warning': 2, 'valid': 48} |
| Tokens in / out | 0 / 0 | 109706 / 16398 |
| Estimated tokens in / out | 0 / 0 | 435358 / 200000 |
| Cost (USD) | 0.000000 | 0.019178 |
| Cost per invoice (USD) | 0.000000 | 0.000384 |
| Cost per exact document (USD) | 0.000000 | 0.000391 |
| Latency P50 / P95 (s) | 0.02 / 2.83 | 4.61 / 8.07 |
| Provider errors | 0 | 0 |

## Secondary diagnostics (reported separately)

| Diagnostic | rules-ocr | luna-b |
|---|---|---|
| Unsupported optional-field predictions | 0 of 150 opportunities (rate 0.000) | 3 of 154 opportunities (rate 0.019) |
| Full transcription exact match | 0.420 (21/50) | 0.920 (46/50) |
| Differences vs gold, by kind | {'missing_line': 1, 'omission': 25, 'schema_failure': 3, 'substitution': 3} | {'substitution': 1, 'unsupported': 3} |

## Per-field results

| Header field F1 | rules-ocr | luna-b |
|---|---|---|
| invoice_date | 0.969 | 0.980 |
| invoice_number | 0.969 | 1.000 |
| po_ref | 0.969 | 1.000 |
| subtotal | 0.969 | 1.000 |
| supplier_name | 0.969 | 1.000 |
| supplier_tax_id | 0.963 | 1.000 |
| tax_total | 0.969 | 1.000 |
| total | 0.969 | 1.000 |

| Line field accuracy | rules-ocr | luna-b |
|---|---|---|
| description | 165/166 | 176/176 |
| item_code | 166/166 | 176/176 |
| line_net | 165/166 | 176/176 |
| line_tax | 83/83 | 92/95 |
| qty | 166/166 | 176/176 |
| tax_rate | 166/166 | 176/176 |
| unit_price | 165/166 | 176/176 |

## Extraction comparison (M2 step 8)

| Overall | rules-ocr | luna-b |
|---|---|---|
| Documents exact | 45/50 (90.0%) | 49/50 (98.0%) |
| Total correct | 47/50 (94.0%) | 50/50 (100.0%) |
| Money values correct | 554/594 (93.3%) | 594/594 (100.0%) |
| Money correct, schema-valid only (secondary) | 554/558 (99.3%) | 594/594 (100.0%) |
| Header F1 / line F1 | 0.968 / 0.959 | 0.997 / 1.000 |
| Schema failures | 3/50 (6.0%) | 0/50 (0.0%) |
| Provider errors | 0 | 0 |
| Validation = expected | 45/50 (90.0%) | 50/50 (100.0%) |
| Silent corruption | 0/5 (0.0%) of documents with a money error | 0/0 of documents with a money error |
| Latency P50 / P95 (s) | 0.019 / 2.834 | 4.611 / 8.070 |
| Full transcription match (secondary) | 21/50 (42.0%) | 46/50 (92.0%) |
| Silent primary exact-match errors (secondary) | 0 of 50 documents; schema-valid non-exact by validation: {'invalid': 2} | 1 of 50 documents; schema-valid non-exact by validation: {'valid': 1} |
| Validated with any transcription difference (secondary) | 23/43 (53.5%) of documents validating `valid` | 4/48 (8.3%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 83 aligned lines without a printed line tax | 3 of 84 aligned lines without a printed line tax |

| Paired (rules-ocr = A, luna-b = B) | n | both | only A | only B | neither | exact p |
|---|---|---|---|---|---|---|
| document_exact_match | 50 | 44 | 1 | 5 | 0 | 0.219 |
| total_match | 50 | 47 | 0 | 3 | 0 | 0.250 |
| money_values | 594 | 554 | 0 | 40 | 0 | n/a |

Money values are counted without a test: values within one invoice are correlated.

Breakdowns are descriptive: each group holds different invoices, so a difference between groups is not the isolated effect of the grouping variable.

### By template

| template | T1: rules-ocr | T1: luna-b | T2: rules-ocr | T2: luna-b | T3: rules-ocr | T3: luna-b | T4: rules-ocr | T4: luna-b |
|---|---|---|---|---|---|---|---|---|
| Documents exact | 11/13 (84.6%) | 13/13 (100.0%) | 13/13 (100.0%) | 13/13 (100.0%) | 10/12 (83.3%) | 11/12 (91.7%) | 11/12 (91.7%) | 12/12 (100.0%) |
| Total correct | 11/13 (84.6%) | 13/13 (100.0%) | 13/13 (100.0%) | 13/13 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) | 12/12 (100.0%) | 12/12 (100.0%) |
| Money values correct | 147/177 (83.1%) | 177/177 (100.0%) | 139/139 (100.0%) | 139/139 (100.0%) | 166/174 (95.4%) | 174/174 (100.0%) | 102/104 (98.1%) | 104/104 (100.0%) |
| Money correct, schema-valid only (secondary) | 147/147 (100.0%) | 177/177 (100.0%) | 139/139 (100.0%) | 139/139 (100.0%) | 166/168 (98.8%) | 174/174 (100.0%) | 102/104 (98.1%) | 104/104 (100.0%) |
| Header F1 / line F1 | 0.916 / 0.905 | 1.000 / 1.000 | 1.000 / 1.000 | 1.000 / 1.000 | 0.957 / 0.945 | 0.990 / 1.000 | 1.000 / 0.985 | 1.000 / 1.000 |
| Schema failures | 2/13 (15.4%) | 0/13 (0.0%) | 0/13 (0.0%) | 0/13 (0.0%) | 1/12 (8.3%) | 0/12 (0.0%) | 0/12 (0.0%) | 0/12 (0.0%) |
| Provider errors | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| Validation = expected | 11/13 (84.6%) | 13/13 (100.0%) | 13/13 (100.0%) | 13/13 (100.0%) | 10/12 (83.3%) | 12/12 (100.0%) | 11/12 (91.7%) | 12/12 (100.0%) |
| Silent corruption | 0/2 (0.0%) of documents with a money error | 0/0 of documents with a money error | 0/0 of documents with a money error | 0/0 of documents with a money error | 0/2 (0.0%) of documents with a money error | 0/0 of documents with a money error | 0/1 (0.0%) of documents with a money error | 0/0 of documents with a money error |
| Latency P50 / P95 (s) | 0.016 / 3.216 | 4.912 / 8.070 | 0.077 / 1.985 | 3.843 / 7.582 | 0.014 / 2.103 | 4.342 / 6.331 | 0.014 / 3.459 | 4.599 / 10.169 |
| Full transcription match (secondary) | 6/13 (46.2%) | 13/13 (100.0%) | 5/13 (38.5%) | 11/13 (84.6%) | 4/12 (33.3%) | 11/12 (91.7%) | 6/12 (50.0%) | 11/12 (91.7%) |
| Silent primary exact-match errors (secondary) | 0 of 13 documents; schema-valid non-exact by validation: none | 0 of 13 documents; schema-valid non-exact by validation: none | 0 of 13 documents; schema-valid non-exact by validation: none | 0 of 13 documents; schema-valid non-exact by validation: none | 0 of 12 documents; schema-valid non-exact by validation: {'invalid': 1} | 1 of 12 documents; schema-valid non-exact by validation: {'valid': 1} | 0 of 12 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 12 documents; schema-valid non-exact by validation: none |
| Validated with any transcription difference (secondary) | 5/11 (45.5%) of documents validating `valid` | 0/13 (0.0%) of documents validating `valid` | 7/11 (63.6%) of documents validating `valid` | 2/11 (18.2%) of documents validating `valid` | 6/10 (60.0%) of documents validating `valid` | 1/12 (8.3%) of documents validating `valid` | 5/11 (45.5%) of documents validating `valid` | 1/12 (8.3%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 0 aligned lines without a printed line tax | 0 of 0 aligned lines without a printed line tax | 0 of 50 aligned lines without a printed line tax | 2 of 50 aligned lines without a printed line tax | 0 of 0 aligned lines without a printed line tax | 0 of 0 aligned lines without a printed line tax | 0 of 33 aligned lines without a printed line tax | 1 of 34 aligned lines without a printed line tax |

| Paired document exact match | n | both | only A | only B | neither | exact p |
|---|---|---|---|---|---|---|
| T1 | 13 | 11 | 0 | 2 | 0 | 0.500 |
| T2 | 13 | 13 | 0 | 0 | 0 | — |
| T3 | 12 | 9 | 1 | 2 | 0 | 1.000 |
| T4 | 12 | 11 | 0 | 1 | 0 | 1.000 |

### By quality

| quality | clean_scan: rules-ocr | clean_scan: luna-b | degraded_scan: rules-ocr | degraded_scan: luna-b | digital: rules-ocr | digital: luna-b |
|---|---|---|---|---|---|---|
| Documents exact | 7/10 (70.0%) | 10/10 (100.0%) | 8/10 (80.0%) | 10/10 (100.0%) | 30/30 (100.0%) | 29/30 (96.7%) |
| Total correct | 8/10 (80.0%) | 10/10 (100.0%) | 9/10 (90.0%) | 10/10 (100.0%) | 30/30 (100.0%) | 30/30 (100.0%) |
| Money values correct | 70/90 (77.8%) | 90/90 (100.0%) | 123/143 (86.0%) | 143/143 (100.0%) | 361/361 (100.0%) | 361/361 (100.0%) |
| Money correct, schema-valid only (secondary) | 70/72 (97.2%) | 90/90 (100.0%) | 123/125 (98.4%) | 143/143 (100.0%) | 361/361 (100.0%) | 361/361 (100.0%) |
| Header F1 / line F1 | 0.887 / 0.884 | 1.000 / 1.000 | 0.947 / 0.894 | 1.000 / 1.000 | 1.000 / 1.000 | 0.996 / 1.000 |
| Schema failures | 2/10 (20.0%) | 0/10 (0.0%) | 1/10 (10.0%) | 0/10 (0.0%) | 0/30 (0.0%) | 0/30 (0.0%) |
| Provider errors | 0 | 0 | 0 | 0 | 0 | 0 |
| Validation = expected | 7/10 (70.0%) | 10/10 (100.0%) | 8/10 (80.0%) | 10/10 (100.0%) | 30/30 (100.0%) | 30/30 (100.0%) |
| Silent corruption | 0/3 (0.0%) of documents with a money error | 0/0 of documents with a money error | 0/2 (0.0%) of documents with a money error | 0/0 of documents with a money error | 0/0 of documents with a money error | 0/0 of documents with a money error |
| Latency P50 / P95 (s) | 1.465 / 2.347 | 3.843 / 5.855 | 1.985 / 3.459 | 5.366 / 10.169 | 0.012 / 0.077 | 4.212 / 7.023 |
| Full transcription match (secondary) | 1/10 (10.0%) | 10/10 (100.0%) | 4/10 (40.0%) | 8/10 (80.0%) | 16/30 (53.3%) | 28/30 (93.3%) |
| Silent primary exact-match errors (secondary) | 0 of 10 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 10 documents; schema-valid non-exact by validation: none | 0 of 10 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 10 documents; schema-valid non-exact by validation: none | 0 of 30 documents; schema-valid non-exact by validation: none | 1 of 30 documents; schema-valid non-exact by validation: {'valid': 1} |
| Validated with any transcription difference (secondary) | 5/6 (83.3%) of documents validating `valid` | 0/9 (0.0%) of documents validating `valid` | 4/8 (50.0%) of documents validating `valid` | 2/10 (20.0%) of documents validating `valid` | 14/29 (48.3%) of documents validating `valid` | 2/29 (6.9%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 11 aligned lines without a printed line tax | 0 of 12 aligned lines without a printed line tax | 0 of 22 aligned lines without a printed line tax | 2 of 22 aligned lines without a printed line tax | 0 of 50 aligned lines without a printed line tax | 1 of 50 aligned lines without a printed line tax |

| Paired document exact match | n | both | only A | only B | neither | exact p |
|---|---|---|---|---|---|---|
| clean_scan | 10 | 7 | 0 | 3 | 0 | 0.250 |
| degraded_scan | 10 | 8 | 0 | 2 | 0 | 0.500 |
| digital | 30 | 29 | 1 | 0 | 0 | 1.000 |

### By amount_format

| amount_format | indian: rules-ocr | indian: luna-b | western: rules-ocr | western: luna-b |
|---|---|---|---|---|
| Documents exact | 21/25 (84.0%) | 24/25 (96.0%) | 24/25 (96.0%) | 25/25 (100.0%) |
| Total correct | 22/25 (88.0%) | 25/25 (100.0%) | 25/25 (100.0%) | 25/25 (100.0%) |
| Money values correct | 258/296 (87.2%) | 296/296 (100.0%) | 296/298 (99.3%) | 298/298 (100.0%) |
| Money correct, schema-valid only (secondary) | 258/260 (99.2%) | 296/296 (100.0%) | 296/298 (99.3%) | 298/298 (100.0%) |
| Header F1 / line F1 | 0.934 / 0.938 | 0.995 / 1.000 | 1.000 / 0.978 | 1.000 / 1.000 |
| Schema failures | 3/25 (12.0%) | 0/25 (0.0%) | 0/25 (0.0%) | 0/25 (0.0%) |
| Provider errors | 0 | 0 | 0 | 0 |
| Validation = expected | 21/25 (84.0%) | 25/25 (100.0%) | 24/25 (96.0%) | 25/25 (100.0%) |
| Silent corruption | 0/4 (0.0%) of documents with a money error | 0/0 of documents with a money error | 0/1 (0.0%) of documents with a money error | 0/0 of documents with a money error |
| Latency P50 / P95 (s) | 0.024 / 3.216 | 4.646 / 6.451 | 0.019 / 2.361 | 4.611 / 8.070 |
| Full transcription match (secondary) | 8/25 (32.0%) | 21/25 (84.0%) | 13/25 (52.0%) | 25/25 (100.0%) |
| Silent primary exact-match errors (secondary) | 0 of 25 documents; schema-valid non-exact by validation: {'invalid': 1} | 1 of 25 documents; schema-valid non-exact by validation: {'valid': 1} | 0 of 25 documents; schema-valid non-exact by validation: {'invalid': 1} | 0 of 25 documents; schema-valid non-exact by validation: none |
| Validated with any transcription difference (secondary) | 12/20 (60.0%) of documents validating `valid` | 4/24 (16.7%) of documents validating `valid` | 11/23 (47.8%) of documents validating `valid` | 0/24 (0.0%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 36 aligned lines without a printed line tax | 3 of 37 aligned lines without a printed line tax | 0 of 47 aligned lines without a printed line tax | 0 of 47 aligned lines without a printed line tax |

| Paired document exact match | n | both | only A | only B | neither | exact p |
|---|---|---|---|---|---|---|
| indian | 25 | 20 | 1 | 4 | 0 | 0.375 |
| western | 25 | 24 | 0 | 1 | 0 | 1.000 |

### By medium

| medium | digital: rules-ocr | digital: luna-b | scanned: rules-ocr | scanned: luna-b |
|---|---|---|---|---|
| Documents exact | 30/30 (100.0%) | 29/30 (96.7%) | 15/20 (75.0%) | 20/20 (100.0%) |
| Total correct | 30/30 (100.0%) | 30/30 (100.0%) | 17/20 (85.0%) | 20/20 (100.0%) |
| Money values correct | 361/361 (100.0%) | 361/361 (100.0%) | 193/233 (82.8%) | 233/233 (100.0%) |
| Money correct, schema-valid only (secondary) | 361/361 (100.0%) | 361/361 (100.0%) | 193/197 (98.0%) | 233/233 (100.0%) |
| Header F1 / line F1 | 1.000 / 1.000 | 0.996 / 1.000 | 0.918 / 0.891 | 1.000 / 1.000 |
| Schema failures | 0/30 (0.0%) | 0/30 (0.0%) | 3/20 (15.0%) | 0/20 (0.0%) |
| Provider errors | 0 | 0 | 0 | 0 |
| Validation = expected | 30/30 (100.0%) | 30/30 (100.0%) | 15/20 (75.0%) | 20/20 (100.0%) |
| Silent corruption | 0/0 of documents with a money error | 0/0 of documents with a money error | 0/5 (0.0%) of documents with a money error | 0/0 of documents with a money error |
| Latency P50 / P95 (s) | 0.012 / 0.077 | 4.212 / 7.023 | 1.836 / 3.216 | 4.685 / 8.689 |
| Full transcription match (secondary) | 16/30 (53.3%) | 28/30 (93.3%) | 5/20 (25.0%) | 18/20 (90.0%) |
| Silent primary exact-match errors (secondary) | 0 of 30 documents; schema-valid non-exact by validation: none | 1 of 30 documents; schema-valid non-exact by validation: {'valid': 1} | 0 of 20 documents; schema-valid non-exact by validation: {'invalid': 2} | 0 of 20 documents; schema-valid non-exact by validation: none |
| Validated with any transcription difference (secondary) | 14/29 (48.3%) of documents validating `valid` | 2/29 (6.9%) of documents validating `valid` | 9/14 (64.3%) of documents validating `valid` | 2/19 (10.5%) of documents validating `valid` |
| Unsupported line_tax (secondary) | 0 of 50 aligned lines without a printed line tax | 1 of 50 aligned lines without a printed line tax | 0 of 33 aligned lines without a printed line tax | 2 of 34 aligned lines without a printed line tax |

| Paired document exact match | n | both | only A | only B | neither | exact p |
|---|---|---|---|---|---|---|
| digital | 30 | 29 | 1 | 0 | 0 | 1.000 |
| scanned | 20 | 15 | 0 | 5 | 0 | 0.062 |

### Representative errors (first 5 per run and quality)

- rules-ocr, clean_scan: doc-0002 `notes` gold goods delivered to the pune warehouse., predicted — (omission)
- rules-ocr, clean_scan: doc-0002 `lines[0].description` gold high-visibility vest, fluorescent orange, two reflective bands, front zip, size xl, predicted high-visibility vest, fluorescent orange, two reflective bands, front zip, size xl hat-02 hard hat with chin strap, hdpe shell, six-point ratchet 381 372.25 18% 1,41 827.25 harness, white, with sweatband (substitution)
- rules-ocr, clean_scan: doc-0002 `lines[1]` gold HAT-02, predicted — (missing_line)
- rules-ocr, clean_scan: doc-0010 `notes` gold goods delivered to the pune warehouse., predicted — (omission)
- rules-ocr, clean_scan: doc-0012 `notes` gold goods delivered to the pune warehouse., predicted — (omission)
- rules-ocr, degraded_scan: doc-0011 `notes` gold goods delivered to the pune warehouse., predicted — (omission)
- rules-ocr, degraded_scan: doc-0022 `notes` gold goods delivered to the pune warehouse., predicted — (omission)
- rules-ocr, degraded_scan: doc-0024 `notes` gold thank you for your business., predicted — (omission)
- rules-ocr, degraded_scan: doc-0028 `document` gold —, predicted — (schema_failure)
- rules-ocr, degraded_scan: doc-0034 `notes` gold thank you for your business., predicted — (omission)
- rules-ocr, digital: doc-0001 `notes` gold payment due within 30 days of the invoice date., predicted — (omission)
- rules-ocr, digital: doc-0006 `notes` gold please quote the invoice number with your payment., predicted — (omission)
- rules-ocr, digital: doc-0007 `notes` gold thank you for your business., predicted — (omission)
- rules-ocr, digital: doc-0008 `notes` gold thank you for your business., predicted — (omission)
- rules-ocr, digital: doc-0013 `notes` gold please quote the invoice number with your payment., predicted — (omission)
- luna-b, degraded_scan: doc-0024 `lines[0].line_tax` gold —, predicted 26324.87 (unsupported)
- luna-b, degraded_scan: doc-0034 `lines[0].line_tax` gold —, predicted 1182.38 (unsupported)
- luna-b, digital: doc-0004 `invoice_date` gold 2026-05-03, predicted 2026-03-05 (substitution)
- luna-b, digital: doc-0044 `lines[0].line_tax` gold —, predicted 0.00 (unsupported)

## Differences between the runs (scorer-aligned, by gold line index)

| Document | Field | Gold | rules-ocr | luna-b |
|---|---|---|---|---|
| doc-0001 | notes | payment due within 30 days of the invoice date. | — (omission) | correct |
| doc-0002 | lines[0].description | high-visibility vest, fluorescent orange, two reflective bands, front zip, size xl | high-visibility vest, fluorescent orange, two reflective bands, front zip, size xl hat-02 hard hat with chin strap, hdpe shell, six-point ratchet 381 372.25 18% 1,41 827.25 harness, white, with sweatband (substitution) | correct |
| doc-0002 | lines[1] | HAT-02 | — (missing_line) | correct |
| doc-0002 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0004 | invoice_date | 2026-05-03 | correct | 2026-03-05 (substitution) |
| doc-0006 | notes | please quote the invoice number with your payment. | — (omission) | correct |
| doc-0007 | notes | thank you for your business. | — (omission) | correct |
| doc-0008 | notes | thank you for your business. | — (omission) | correct |
| doc-0010 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0011 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0012 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0013 | notes | please quote the invoice number with your payment. | — (omission) | correct |
| doc-0016 | document | — | — (schema_failure) | correct |
| doc-0018 | notes | thank you for your business. | — (omission) | correct |
| doc-0022 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0024 | lines[0].line_tax | — | correct | 26324.87 (unsupported) |
| doc-0024 | notes | thank you for your business. | — (omission) | correct |
| doc-0025 | notes | thank you for your business. | — (omission) | correct |
| doc-0026 | notes | payment due within 30 days of the invoice date. | — (omission) | correct |
| doc-0028 | document | — | — (schema_failure) | correct |
| doc-0029 | notes | thank you for your business. | — (omission) | correct |
| doc-0030 | notes | payment due within 30 days of the invoice date. | — (omission) | correct |
| doc-0032 | notes | payment due within 30 days of the invoice date. | — (omission) | correct |
| doc-0034 | lines[0].line_tax | — | correct | 1182.38 (unsupported) |
| doc-0034 | notes | thank you for your business. | — (omission) | correct |
| doc-0036 | notes | thank you for your business. | — (omission) | correct |
| doc-0037 | notes | please quote the invoice number with your payment. | — (omission) | correct |
| doc-0038 | notes | payment due within 30 days of the invoice date. | — (omission) | correct |
| doc-0039 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0042 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0043 | notes | goods delivered to the pune warehouse. | — (omission) | correct |
| doc-0044 | lines[0].line_tax | — | correct | 0.00 (unsupported) |
| doc-0045 | lines[1].line_net | 1236744.00 | 4236744.00 (substitution) | correct |
| doc-0045 | lines[5].unit_price | 1235.07 | 4235.07 (substitution) | correct |
| doc-0048 | document | — | — (schema_failure) | correct |
| doc-0049 | notes | payment due within 30 days of the invoice date. | — (omission) | correct |
