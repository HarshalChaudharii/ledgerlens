## Configuration

- **Differs:** `model.model`: gpt-5.4-mini vs gpt-6-luna
- **Differs:** `model.served_models`: ['gpt-5.4-mini-2026-03-17'] vs ['gpt-6-luna']
- **Differs:** `budget_usd`: 0.30 vs 0.10
- Identical: `git_commit`, `git_dirty`, `dataset.sha256`, `dataset.split`, `model.provider`, `model.temperature`, `prompt_version`, `provider_settings.prompt_sha256`, `provider_settings.schema_sha256`, `provider_settings.max_output_tokens`, `provider_settings.reasoning_effort`, `provider_settings.detail`, `pricing_table`

## Primary metrics (EVALUATION §5)

| Metric | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| Served model | gpt-5.4-mini-2026-03-17 | gpt-6-luna |
| Header P / R / F1 | 0.852 / 0.852 / 0.852 (TP 52, FP 9, FN 9) | 1.000 / 1.000 / 1.000 (TP 61, FP 0, FN 0) |
| Strict line P / R / F1 | 0.269 / 0.269 / 0.269 (TP 7, FP 19, FN 19) | 1.000 / 1.000 / 1.000 (TP 26, FP 0, FN 0) |
| Document exact match | 0.125 (1/8) | 1.000 (8/8) |
| Total exact match | 0.625 | 1.000 |
| Schema failure rate | 0.000 | 0.000 |
| Validation outcomes | {'invalid': 7, 'rounding_warning': 0, 'valid': 1} | {'invalid': 0, 'rounding_warning': 1, 'valid': 7} |
| Tokens in / out | 8577 / 2097 | 8577 / 2134 |
| Estimated tokens in / out | 70958 / 32000 | 70958 / 32000 |
| Cost (USD) | 0.015871 | 0.001923 |
| Cost per invoice (USD) | 0.001984 | 0.000240 |
| Cost per exact document (USD) | 0.015871 | 0.000240 |
| Latency P50 / P95 (s) | 2.95 / 7.36 | 2.52 / 6.78 |
| Provider errors | 0 | 0 |

## Secondary diagnostics (reported separately)

| Diagnostic | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| Unsupported optional-field predictions | 3 of 23 opportunities (rate 0.130) | 1 of 23 opportunities (rate 0.043) |
| Full transcription exact match | 0.125 (1/8) | 0.875 (7/8) |
| Differences vs gold, by kind | {'substitution': 40, 'unsupported': 3} | {'unsupported': 1} |

## Per-field results

| Header field F1 | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| invoice_date | 1.000 | 1.000 |
| invoice_number | 1.000 | 1.000 |
| po_ref | 1.000 | 1.000 |
| subtotal | 0.625 | 1.000 |
| supplier_name | 1.000 | 1.000 |
| supplier_tax_id | 1.000 | 1.000 |
| tax_total | 0.625 | 1.000 |
| total | 0.625 | 1.000 |

| Line field accuracy | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| description | 26/26 | 26/26 |
| item_code | 26/26 | 26/26 |
| line_net | 10/26 | 26/26 |
| line_tax | 6/18 | 15/16 |
| qty | 26/26 | 26/26 |
| tax_rate | 26/26 | 26/26 |
| unit_price | 20/26 | 26/26 |

## Differences between the runs (scorer-aligned, by gold line index)

| Document | Field | Gold | gpt-5.4-mini | gpt-6-luna |
|---|---|---|---|---|
| doc-0001 | lines[0].line_net | 115967.18 | 1.15 (substitution) | correct |
| doc-0001 | lines[0].line_tax | 20874.09 | 20.00 (substitution) | correct |
| doc-0001 | lines[1].line_net | 91966.40 | 91.40 (substitution) | correct |
| doc-0001 | lines[1].line_tax | 4598.32 | 4.59 (substitution) | correct |
| doc-0001 | lines[1].unit_price | 1149.58 | 1.15 (substitution) | correct |
| doc-0001 | lines[2].line_net | 231274.80 | 2.31 (substitution) | correct |
| doc-0001 | lines[2].line_tax | 41629.46 | 41.00 (substitution) | correct |
| doc-0001 | lines[3].line_net | 96701.15 | 96.70 (substitution) | correct |
| doc-0001 | lines[3].line_tax | 11604.14 | 11.60 (substitution) | correct |
| doc-0001 | lines[4].line_net | 17044.47 | 17.04 (substitution) | correct |
| doc-0001 | subtotal | 552954.00 | 5.52 (substitution) | correct |
| doc-0001 | tax_total | 78706.01 | 78.01 (substitution) | correct |
| doc-0001 | total | 631660.01 | 6.31 (substitution) | correct |
| doc-0002 | lines[0].line_net | 2926.53 | 2 (substitution) | correct |
| doc-0002 | lines[1].line_net | 1056386.10 | 1 (substitution) | correct |
| doc-0002 | lines[1].unit_price | 2286.55 | 2 (substitution) | correct |
| doc-0002 | lines[2].unit_price | 2441.20 | 2 (substitution) | correct |
| doc-0002 | lines[3].line_net | 8236.54 | 8 (substitution) | correct |
| doc-0003 | lines[0].line_net | 10826.75 | 10.26 (substitution) | correct |
| doc-0003 | lines[0].line_tax | 1948.82 | 1.94 (substitution) | correct |
| doc-0003 | lines[1].unit_price | 1789.62 | 1.00 (substitution) | correct |
| doc-0004 | lines[0].line_net | 80972.64 | 80.00 (substitution) | correct |
| doc-0004 | lines[0].line_tax | — | 0.64 (unsupported) | correct |
| doc-0004 | lines[1].line_net | 26103.35 | 26.00 (substitution) | correct |
| doc-0004 | lines[1].line_tax | — | 0.35 (unsupported) | correct |
| doc-0004 | lines[2].line_net | 11407.68 | 11.00 (substitution) | correct |
| doc-0004 | lines[2].line_tax | — | 0.68 (unsupported) | correct |
| doc-0005 | lines[0].line_net | 128759.40 | 1.28 (substitution) | correct |
| doc-0005 | lines[0].line_tax | 15451.13 | 15.13 (substitution) | correct |
| doc-0005 | lines[1].line_net | 46885.65 | 46.88 (substitution) | correct |
| doc-0005 | lines[1].line_tax | 8439.42 | 8.43 (substitution) | correct |
| doc-0005 | subtotal | 175645.05 | 1.75 (substitution) | correct |
| doc-0005 | tax_total | 23890.55 | 23.89 (substitution) | correct |
| doc-0005 | total | 199535.60 | 1.99 (substitution) | correct |
| doc-0006 | lines[0].line_tax | — | correct | 27251.06 (unsupported) |
| doc-0006 | lines[0].unit_price | 4091.75 | 4.91 (substitution) | correct |
| doc-0007 | lines[0].line_net | 360373.20 | 3.60 (substitution) | correct |
| doc-0007 | lines[0].line_tax | 64867.18 | 64.87 (substitution) | correct |
| doc-0007 | lines[0].unit_price | 1424.40 | 1.42 (substitution) | correct |
| doc-0007 | lines[1].line_net | 26655.28 | 26.66 (substitution) | correct |
| doc-0007 | lines[1].line_tax | 3198.63 | 3.20 (substitution) | correct |
| doc-0007 | subtotal | 387028.48 | 3.87 (substitution) | correct |
| doc-0007 | tax_total | 68065.81 | 68.07 (substitution) | correct |
| doc-0007 | total | 455094.29 | 4.55 (substitution) | correct |
