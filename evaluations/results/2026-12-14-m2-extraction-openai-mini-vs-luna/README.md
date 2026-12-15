# gpt-5.4-mini vs gpt-6-luna: invoice extraction on the 8-document prototype

> **Prototype inspection only.** This uses 8 synthetic, digital, one-page invoices from 2 templates, with **one run per model**. It is not a benchmark, and it supports no claim about accuracy on real or scanned invoices or about which model is better in general (EVALUATION §11). Live models are nondeterministic, and no repeat runs were made.

## What was compared (controlled experiment)

Only the model changed. Both manifests record the same:

| Held constant | Value |
|---|---|
| Code | commit `b92b9e0`, `git_dirty: false` |
| Dataset | `synthetic-invoices/v0-prototype`, sha256 `2c96cc65…`, seed 20260313 |
| Prompt | `openai-extract-v1`, prompt sha256 `8124375a…` |
| Output schema | strict Structured Outputs, schema sha256 `f1d3ab4b…` |
| Settings | `max_output_tokens=4000`, `reasoning.effort="none"`, PDF `detail="high"`, `store=false`, SDK retries off |
| Metrics | the same scorer and alignment (EVALUATION §5) |
| Pricing | `pricing.toml@2026-12-14`: gpt-5.4-mini $0.75 / $4.50, gpt-6-luna $0.10 / $0.50 per 1M tokens |

Runs (user-approved, one each, in this order, no retries):

| Run | Model | Cap | Cost |
|---|---|---|---|
| 1 | gpt-5.4-mini (served `gpt-5.4-mini-2026-03-17`) | $0.30 | $0.015871 |
| 2 | gpt-6-luna (served `gpt-6-luna`, no dated snapshot) | $0.10 | $0.001923 |

Both runs: status `completed`, 0 provider errors, `cost_unconfirmed_usd` 0, `scorer_only_paths_untouched` passed, label perturbation **skipped** (live provider; that check is verified with deterministic providers in tests).

## Results

The full tables, including every scorer-aligned field difference, are in [comparison.md](comparison.md). Machine-readable data is in [comparison.json](comparison.json), and each model's raw run outputs are in its own folder.

| Metric | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| Header P / R / F1 | 0.852 / 0.852 / 0.852 (TP 52, FP 9, FN 9) | 1.000 / 1.000 / 1.000 (TP 61) |
| Strict line P / R / F1 | 0.269 / 0.269 / 0.269 (TP 7, FP 19, FN 19) | 1.000 / 1.000 / 1.000 (TP 26) |
| Document exact match | 1/8 | 8/8 |
| Total exact match | 5/8 | 8/8 |
| Schema failures | 0 | 0 |
| Validation outcomes | 7 invalid, 1 valid | 7 valid, 1 rounding_warning |
| Tokens in / out | 8,577 / 2,097 | 8,577 / 2,134 |
| Cost per invoice | $0.001984 | $0.000240 |
| Cost per exactly extracted document | $0.015871 (1 document) | $0.000240 |
| Latency P50 / P95 (8 calls) | 2.95 s / 7.36 s | 2.52 s / 6.78 s |

Per-field (line items): both models got `item_code`, `description`, `qty` and `tax_rate` right on 26/26 lines. Where they differed:

| Field | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| `unit_price` | 20/26 | 26/26 |
| `line_net` | 10/26 | 26/26 |
| `line_tax` | 6/18 | 15/16 |

The `line_tax` denominators differ because the field is counted when gold *or* the prediction has a value. Unscored fields: both models extracted `service_period` and `notes` exactly on every document.

### Secondary diagnostics (added after review; primary metrics above unchanged)

These come from `ledgerlens.evaluation.diagnostics`, which uses the primary scorer's line alignment and normalisation, and are recomputed from the saved predictions. The run folders are unchanged.

| Diagnostic | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| Field differences vs gold | 43: 40 wrong printed amounts + 3 unsupported `line_tax` | 1: 1 unsupported `line_tax` |
| Unsupported optional-field predictions | 3 of 23 opportunities (0.130) | 1 of 23 opportunities (0.043) |
| Full transcription exact match | 1/8 | 7/8 |

- **Unsupported:** an optional field the prediction filled although the document does not print it.
- **Opportunities:** the optional slots gold lacks. That is, the optional header fields gold lacks, plus the aligned lines whose gold line has no `line_tax`. Schema failures are excluded.
- **Full transcription exact match:** every printed field, including `description`, `service_period`, `notes` and `line_tax`, matches; all lines are aligned; and there is no unsupported value.

The two runs differ on 44 fields: 43 where mini is wrong and luna is right, and 1 where luna is wrong and mini is right. The comparison tool reports the configuration as identical except `model`, the served model and the budget cap (a run guard, not an input to the model).

## Observations (what the data shows, not why)

1. **gpt-5.4-mini: 43 differences. 40 are wrong transcriptions of printed amounts, all of ₹1,000 or more, and 3 are unsupported values.**
   - Of the 71 printed amounts of ₹1,000 or more, mini transcribed 40 wrongly and 31 correctly. No printed amount below ₹1,000 was transcribed wrongly.
   - In addition, on doc-0004 (template T2, which prints no per-line tax), mini returned `line_tax` values `0.64`, `0.35` and `0.68`, which the document does not print. Each equals the paise part of that line's printed net amount (`80,972.64`, `26,103.35`, `11,407.68`), for which mini returned `line_net` `80.00`, `26.00` and `11.00`. This is an observed correspondence, not an explanation.
   - Every amount of ₹1,000 or more is printed with thousands separators: Indian grouping on template T1 (`1,15,967.18`), Western grouping on T2 (`1,056,386.10`).
   - The wrong values keep some of the leading digits and lose magnitude: `1,15,967.18` → `1.15`, `5,52,954.00` → `5.52`, `1,056,386.10` → `1`, `80,972.64` → `80.00`.
   - The errors occur on both templates (7 of 8 documents). doc-0008 (T2, with separated amounts such as `355,824.66`) was extracted entirely correctly.
   - So the separators correlate with the errors, but they don't fully predict them. This run does not show why the model produced these values, and one run cannot show whether the pattern is stable.
2. **The validator caught every gpt-5.4-mini error document.**
   - The 7 inexact documents were all marked `invalid`, because the extracted line arithmetic does not reconcile.
   - In 4 of those, the header totals were copied correctly: total exact match is 5/8, against 1/8 for document exact match. Their totals alone would have looked right.
   - Deterministic validation flagged them from the line arithmetic, which is why validation runs after every extraction.
3. **gpt-6-luna matched every scored field.** Its single difference (full transcription 7/8) sits outside the strict metric. On doc-0006, a one-line invoice that prints no per-line tax, luna returned `line_tax = 27251.06`. That equals the invoice's printed *header* tax amount. The strict line match ignores a predicted `line_tax` when gold has none (EVALUATION §5), so the line still counts as correct and only `line_tax` field accuracy shows it (15/16). The prompt asks for null when a value is not printed in that field.
4. **Tokens.** Both runs report exactly the same input tokens (8,577 in total, about 1,072 per invoice), with output tokens within 2%. The conservative pre-run estimate (70,958 input + 32,000 output) was about 8× the actual input and 15× the actual output. It was safe but loose, and the cost cap was never close.
5. **Latency.** The two models are within about 0.5 s at P50 and P95. With 8 calls per model, percentiles are not meaningful beyond inspection.

## doc-0002: the planted rounding discrepancy

The ground-truth generator planted a one-paisa invoice-level rounding difference in doc-0002 (`expected.validation_outcome = rounding_warning`):

| | Tax total | Total |
|---|---|---|
| Printed on the invoice (gold) | 355,721.09 | 2,341,161.46 |
| Recomputed by the validator | 355,721.10 | 2,341,161.47 |

- **gpt-6-luna** copied the printed values as printed: line items, `355721.09` and `2341161.46`. The validator therefore returned `rounding_warning` (tax total and total each 0.01 off, within the ₹1.00 tolerance). This is the intended outcome: the discrepancy is surfaced by deterministic code, not silently "corrected" by the model.
- **gpt-5.4-mini** copied all three header amounts correctly, but returned line amounts such as `line_net = "2"` (printed `2,926.53`) and `"1"` (printed `1,056,386.10`), and a `unit_price` of `"2"` (printed `2,286.55`). The validator therefore returned `invalid`, with line and subtotal mismatches. The rounding discrepancy was masked by the larger extraction errors.

## Cost–quality trade-off on this sample

- gpt-6-luna was **8.3× cheaper per invoice** ($0.000240 vs $0.001984). It was also the more accurate model on every scored metric.
- Cost per exactly extracted document was **66× lower** ($0.000240 vs $0.015871), because mini extracted only one document exactly.
- With one run on 8 easy documents, this is a reason to keep testing luna first. It is not evidence that luna is generally better. The next steps before any claim are repeat runs, development-scale data with shuffled templates, scans and unseen layouts, and FATURA v2 (EVALUATION §11).

## Files

- `gpt-5.4-mini/` and `gpt-6-luna/`: `manifest.json`, `metrics.json`, `predictions.jsonl` (raw untrusted model output, per document) and `scores.jsonl`, copied byte-for-byte from the git-ignored `evaluations/runs/`.
- `comparison.json` and `comparison.md`: generated by `python -m ledgerlens.evaluation.compare` from those folders and the dataset's ground truth.

Regenerate:

```
cd backend
uv run python -m ledgerlens.evaluation.compare ../evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna/gpt-5.4-mini ../evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna/gpt-6-luna --dataset ../evaluations/datasets/synthetic-invoices/v0-prototype --out ../evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna
```
