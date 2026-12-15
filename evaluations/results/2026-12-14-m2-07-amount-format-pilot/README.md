# M2 step 7: amount-formatting experiment, Phase 2 pilot

**Scope:** the user-approved pilot only. That is 12 runs and 144 paid calls: gpt-5.4-mini round 1 and gpt-6-luna's single round, all six conditions each. The data is the development dataset `dev-amount-format-v1` (12 base invoices × 3 formats). Design and pre-registered hypotheses: `docs/experiments/M2-07-AMOUNT-FORMATTING.md`.

**Status:**
- **Exploratory.** One run per condition, 12 independent invoices, no significance claims. The repeats phase (Phase 3) has **not** been run.
- **How to read this file:** **Measured** marks numbers read from the saved artefacts. **Interpretation** marks explanations, which are hypotheses and not established causes.
- **Superseded by the final results:** `../2026-12-14-m2-07-amount-format/` covers all three rounds of both models. The round-1 figures here are reproduced exactly there.
- **Corrected after GPT's review of `08f7446`:**
  - GPT reproduced every accuracy figure, the 906 raw transcriptions, the 152 errors, the 144 settled calls and the $0.178163 spend, and regenerated the four analysis files byte-identically.
  - Corrected here: pattern 1 in §10 no longer asserts a mechanism, and §14 no longer claims repeats add nothing for conditions at 100%.
  - Added: §10a (identically printed values) and the doc-0006 clue in §10.
  - The analysis files themselves are unchanged.

## Files

| Path | What |
|---|---|
| `series/` | An exact copy of the series directory: `plan.json`, `runs.jsonl`, `ledger.jsonl`, and `runs/<run_id>/` (manifest, metrics, diagnostics, predictions with the **raw model output**, scores, differences, and `normalisation.jsonl` for B) |
| `comparison.md`, `comparison.json` | Generated from `series/` by `python -m ledgerlens.evaluation.amount_analysis` |
| `paired-results.csv` | Every paired field comparison (2,306 rows) |
| `monetary-errors.csv` | Every monetary value not extracted correctly (152 rows) |

**Regenerate** (offline, no call):

```
cd backend
uv run python -m ledgerlens.evaluation.amount_analysis --series ../evaluations/results/2026-12-14-m2-07-amount-format-pilot/series --dataset ../evaluations/datasets/synthetic-invoices/dev-amount-format-v1 --out <dir>
```

## Execution (measured)

- **When and from where:** 2026-12-14, 12:57–13:06 UTC, from clean commit `ae4cc23` (`git_dirty: false` in every manifest).
- **Status:** all 12 runs are `completed`, with no provider errors, no schema failures and no normalisation failures.
- **Leakage:**
  - `scorer_only_paths_untouched` passed in every run;
  - `label_perturbation_invariant` was skipped, which is expected for a live provider (EVALUATION §4).
- **Served models:** `gpt-5.4-mini-2026-03-17` and `gpt-6-luna`.
- **Prompt and schema hashes:**
  - Pipeline A: `8124375a…` / `f1d3ab4b…`, unchanged from the prototype runs;
  - Pipeline B: `0ff87fe9…` / `e29dface…`.
- **Spending:**

  | | Cost | Calls |
  |---|---|---|
  | gpt-5.4-mini | $0.158836 | 72 |
  | gpt-6-luna | $0.019327 | 72 |
  | **Total** | **$0.178163** | 144 |

  - All spending is confirmed: $0 unconfirmed.
  - The series ledger has 1 header + 144 reservations + 144 settlements, and no unsettled calls.
  - The design projected about $0.16; the actual was 11% higher, mainly from Mini's outputs (304 tokens per call on average, against the prototype's 262).
- **Tokens:**
  - Input: 80,270 per model, the same for both (about 1,115 per call).
  - Output: Mini 21,917 (about 304 per call); Luna 22,597 (about 314 per call).
  - The pre-call upper bound was about 10× the actual input.
- **Latency (P50):** 2.8–4.0 s per condition; P95 at most 6.3 s.

## 1. Accuracy of all 12 conditions (measured)

Monetary accuracy, end to end, over the 151 printed money values per run:

| Model | Pipeline | Indian | Western | Ungrouped |
|---|---|---|---|---|
| gpt-5.4-mini | A (model normalises) | **43/151 (28.5%)** | **107/151 (70.9%)** | 151/151 (100%) |
| gpt-5.4-mini | B (raw + Python) | 151/151 (100%) | 151/151 (100%) | 151/151 (100%) |
| gpt-6-luna | A | 151/151 (100%) | 151/151 (100%) | 151/151 (100%) |
| gpt-6-luna | B | 151/151 (100%) | 151/151 (100%) | 151/151 (100%) |

- **Status of every non-correct value:** `incorrect`. None was `missing`, `rejected` or `unavailable`.
- **Primary metrics:**
  - Mini A Indian: header F1 0.713, line F1 0.021, documents exact 0/12.
  - Mini A Western: header F1 1.000, line F1 0.447, documents exact 2/12.
  - Every other condition: header F1, line F1 and document exact match are all 1.000 (12/12).
- **Independent cross-check:** a separate script matched lines by item code and recomputed every run's accuracy from the raw predictions and the ground truth. It reproduced all 12 numbers exactly.

## 2. Accuracy by range (measured; Mini A only, all other conditions 100% in every range)

| Range | Values | Mini A Indian | Mini A Western |
|---|---|---|---|
| below 1,000 | 38 | 33 (86.8%) | 38 (100%) |
| 1,000 – 99,999.99 | 65 | 3 (4.6%) | 28 (43.1%) |
| 1,00,000 and above | 48 | 7 (14.6%) | 41 (85.4%) |

**Errors by field (Mini A):**

| | Indian | Western |
|---|---|---|
| line_net | 46 | 20 |
| unit_price | 19 | 11 |
| line_tax | 16 | 13 |
| subtotal | 9 | 0 |
| tax_total | 9 | 0 |
| total | 9 | 0 |

**Errors by template:**

| | T1 | T2 |
|---|---|---|
| Indian | 65 | 43 |
| Western | 35 | 9 |

## 3. Indian vs Western vs ungrouped (measured, paired)

| Comparison | Model and pipeline | Pairs | First wrong → second right | First right → second wrong | pp | Invoices better / worse / equal |
|---|---|---|---|---|---|---|
| Indian → ungrouped | Mini A | 151 | 108 | 0 | +71.5 | 12 / 0 / 0 |
| Western → ungrouped | Mini A | 151 | 44 | 0 | +29.1 | 10 / 0 / 2 |
| Indian → Western (48 differing values) | Mini A | 48 | 34 | 0 | +70.8 | 10 / 0 / 2 |

- In the last comparison, 7 values were wrong in both formats.
- **Every other model and pipeline:** every format comparison is 0.0 pp, with all values correct in both formats.

## 4. Pipeline A vs B (measured, paired)

| Format | Model | A wrong → B right | A right → B wrong | pp | Invoices better / worse / equal |
|---|---|---|---|---|---|
| Indian | Mini | 108 | 0 | +71.5 | 12 / 0 / 0 |
| Western | Mini | 44 | 0 | +29.1 | 10 / 0 / 2 |
| Ungrouped | Mini | 0 | 0 | 0.0 | 0 / 0 / 12 |
| any | Luna | 0 | 0 | 0.0 | 0 / 0 / 12 |

No regression: no value that A got right was wrong in B.

## 5–9. Transcription, normalisation, unsupported values, validation (measured)

- **5. Raw transcription (B only):** 906/906 values were copied exactly as printed by both models, in all three formats, including the `Rs. ` prefix on T2 totals. No case matched only after ignoring the prefix.
- **6. Normalisation:** 0 rejections out of 906 normalised values, so no reasons to report.
- **7. Unsupported or invented values:**
  - 0 in all 12 runs: no `line_tax` invented on T2, and no extra lines.
  - The secondary diagnostic `unsupported_optional_predictions` is also 0 everywhere.
- **8. Full transcription exact match** (every field, descriptions included):

  | Condition | Documents |
  |---|---|
  | Mini A Indian | 0/12 |
  | Mini A Western | 2/12 |
  | Every other condition | 12/12 |

- **9. Validation outcomes:**

  | Condition | valid | rounding_warning | invalid |
  |---|---|---|---|
  | Mini A Indian | 0 | 0 | 12 |
  | Mini A Western | 2 | 0 | 10 |
  | Every other condition | 11 | 1 | 0 |

  The one `rounding_warning` is doc-0005, which the generator built to produce exactly that outcome (`expected.validation_outcome`), so it is correct behaviour. Deterministic validation flagged every Mini A document that had a wrong amount as `invalid`.

## 10. Representative errors (measured, from `monetary-errors.csv`)

**Pattern 1: prefix preservation (an observed pattern; its mechanism is unknown).**
- It accounts for 137 of the 152 errors: 93 of the 108 Indian errors and all 44 Western errors. The repeated doc-0006 `1.5` values (pattern 2) are counted separately.
- In each case, the printed value has a comma, and the predicted integer part equals the digits before the first comma.
- **Only 104 of the 137 are explained by simple truncation or rounding** of the remaining digits. Those 104 can be produced by putting a decimal point at the first comma, then truncating or rounding (half-up or half-even) to 0, 1 or 2 decimals.
- **The other 33 fit none of those rules,** for example (both formats):

  | Printed | Returned |
  |---|---|
  | `3,328.62` | `3.25` |
  | `1,636.15` | `1.36` |
  | `1,501.36` | `1.36` |
  | `4,48,906.64` | `4.64` |
  | `19,050.90` | `19.50` |
  | `6,639.75` | `6.99` |

- **What the data supports:** the model kept the digits before the first comma as the integer part. **What it does not establish:** how the decimal digits were chosen. Several of the 33 resemble the printed value's own final digits (`.64`, `.36`) or other figures on the page, but that has not been tested.

| Invoice | Field | Printed | Mini A returned |
|---|---|---|---|
| doc-0001 | `lines[0:WIRE-11].line_net` | `8,46,936.60` | `8.46` |
| doc-0001 | `lines[0:WIRE-11].unit_price` | `1,969.62` | `1.97` (Indian), `1.9` (Western) |
| doc-0001 | total | `Rs. 12,45,342.79` | `12.45` |
| doc-0003 | `lines[1:FAK-14].line_net` (Western) | `482,371.20` | `482.0` |
| doc-0004 | `lines[0:BOX-08].line_net` (Western) | `19,050.90` | `19.50` (one of the 33 not explained by truncation or rounding) |
| doc-0003 | total (Indian) | `18,46,745.38` | `18` |

**Pattern 2: a degenerate output.**
- On doc-0006 (T2, Indian variant), Mini A returned `1.5` for every one of the 10 line unit prices and line nets.
- That is 10 errors. They include three amounts with no comma at all (`68.20`, `80.52`, `269.67`).
- Its subtotal, tax total and total were correct.
- **A possible source, not established:** doc-0006's first line is described as `Copper wire, 1.5 sq mm (90 m coil)`. The model may have copied that `1.5` into unrelated money fields.
- **Evidence against a simple version of that explanation (measured):**
  - The same description appears in four other invoices: doc-0001 (also as the first line), doc-0005, doc-0008 and doc-0012.
  - None of them produced a repeated `1.5` in the same run.
  - So the mechanism is unknown.

**Other (5 Indian values, outside both patterns):**

| Invoice | Printed | Returned |
|---|---|---|
| doc-0005 | `4,53,194.16` | `194.16` (the leading groups were dropped) |
| doc-0008 | `919.68` | `0.92` |
| doc-0008 | `239.50` | `1.00` |
| doc-0008 | `2,461.95` | `1.00` |
| doc-0009 | `Rs. 4,83,977.01` | `483.00` |

The 5 errors on amounts below 1,000 are the three from doc-0006 and the two from doc-0008. Both of those invoices are in the Indian variant, whose small amounts print exactly as in the ungrouped variant (where they were correct). So the format may affect how the model handles a whole invoice, not only its comma-grouped values. That is an interpretation, not tested. §10a gives a cleaner comparison.

## 10a. Identically printed values: Indian vs Western invoices (measured, Mini A)

- **Which values:** below 1,00,000, the Indian and Western variants print an amount with the same string. That holds for 103 of the 151 values (38 below 1,000 and 65 from 1,000 to 99,999.99).
- **What differs:** each value's string is the same. The rest of the invoice differs only in how its amounts of 1,00,000 and above are grouped.
- **Results:**

  | Same 103 printed strings | Mini A correct |
  |---|---|
  | inside the Indian-formatted invoices | 36/103 (35.0%) |
  | inside the Western-formatted invoices | 66/103 (64.1%) |

- **Disagreements:** 30 values were correct in the Western invoice and wrong in the Indian one, and none went the other way.
- **Interpretation (a hypothesis):** the formatting of the rest of the document may influence how the model handles an individual value. One round cannot show whether this is stable; Phase 3 measures that.

## 11. Hypotheses (pre-registered criteria: the pp direction plus the per-invoice majority)

| | Verdict on the pilot (one round) | Evidence |
|---|---|---|
| **H1** Grouped amounts produce more errors than ungrouped amounts | **Supported for Mini with Pipeline A only.** Not supported for Mini B or for Luna (no difference: both at 100%). | Indian → ungrouped +71.5 pp, 12/12 invoices; Western → ungrouped +29.1 pp, 10/12 invoices (2 equal, none worse). |
| **H2** Indian and Western differ where their strings differ | **Supported for Mini A**, in the expected direction (Indian worse). No difference for Mini B or Luna. | On the 48 differing values: +70.8 pp, 10/12 invoices. Western errors were not confined to differing values: most fell between 1,000 and 99,999.99, where both formats have one comma. |
| **H3** Raw transcription + Python normalisation reduces errors | **Supported for Mini on grouped formats.** No difference on ungrouped, and none for Luna (A was already at 100%). | Indian +71.5 pp (12/12 invoices), Western +29.1 pp (10/12), no regression. |
| **H4** The format effects differ between the models | **Supported, as a contrast:** Luna showed no format sensitivity in either pipeline, and Mini A showed a large one. | Luna is 100% in all six conditions, so its sensitivity cannot be measured below that ceiling. |
| **H5** Repeated runs are inconsistent | **Not tested.** | Needs Phase 3 (Mini rounds 2–3). |

## 12. Interpretation (hypotheses, not established causes)

- **The failure looks like a normalisation failure, not a reading failure.**
  - Mini in Pipeline B copied every grouped amount exactly (906/906).
  - The same model, given the same documents in Pipeline A, rewrote them wrongly.
  - This suggests that Mini *reads* the grouped figures correctly and errs when *converting* them.
  - The experiment cannot separate which part of B produced the gain: prompt, schema, or post-processing (design §6).
- **The decimal digits of pattern 1 are unexplained.** One untested possibility: Pipeline A's schema allows money only up to 2 decimals (`\d{1,13}(\.\d{1,2})?`). That limit may play a part once the integer prefix is kept, but it cannot account for the 33 values that are not truncations or roundings. Testing it would need a new condition, which is outside this experiment's scope.
- **Document context (from §10a):** the same printed strings were extracted correctly more often in Western invoices than in Indian ones. That is consistent with formatting elsewhere on the page influencing each value, but it is a hypothesis.
- **Indian worse than Western:** consistent with Indian grouping being rarer. But Indian strings also contain more commas, so "more commas" and "less familiar convention" are not separated here.
- **More errors on T1 than T2 (for both formats):** not explained. The templates differ in column layout and label text; this is a possible confound to investigate, not a finding.

## 13. Methodological and implementation notes

- **No implementation problem was found.** Checks done:
  - all runs completed;
  - the ledger is consistent;
  - an independent recount reproduced every accuracy figure;
  - Pipeline A's hashes are unchanged;
  - the commit was clean;
  - doc-0005's `rounding_warning` is the expected outcome.
- **Ceiling effects:** 10 of 12 conditions are at 100%. Luna and Mini B leave no room to show a difference. "No sensitivity" means "none detectable at this difficulty", not "none at all".
- **Single round:** each Mini A figure comes from one run. Whether its errors repeat identically, vary, or sometimes vanish is unknown (H5).
- **Pseudoreplication:** the 151 values per condition come from 12 invoices. The per-invoice counts (12/12 and 10/12) are the more honest summary.
- **Dataset scope:** synthetic, digital PDFs that also carry a text layer, two templates, INR formats only. Development data, not held-out.
- **Estimate calibration:** actual input was about 10× below the conservative pre-call estimate, so the budget guard is very conservative per call.

## 14. Is Phase 3 justified?

**Recommendation: yes, after the deferred ledger edge case is fixed** (a ledger truncated to its header alone). GPT asked for that fix before Phase 3.

**Reasons:**
- H5 is untested.
- The large Mini A effect rests on one run per condition. Two more rounds show whether the effect, and the specific wrong values, are stable. That decides whether "Mini A fails on grouped amounts" is reliable or partly noise.

**Projected cost:**
- 144 Mini calls at the pilot's measured rate: about $0.32.
- Cumulative series spending: about $0.50 of the $1.00 limit.

**Correction (from GPT's review):** an earlier version said Phase 3 could add nothing for conditions already at 100%. That was wrong. Repeating inference is exactly how to measure whether a perfect first result persists. A drop to 87% or 92% in a later round would reveal unreliability that one round concealed.

**Phase 3 also tests:**
- whether Mini B's 100% persists;
- whether the same wrong values recur;
- whether the identical-string gap (§10a) and the doc-0006 failure repeat.

**What Phase 3 does not change:** a ceiling cannot show the size of a format effect for a model that never errs at this difficulty.
