# M2 step 7: controlled amount-formatting experiment

**Status:** designed and implemented; **no live call made**. Phase 1 (implementation) is complete; Phases 2–3 (paid runs) each need the user's explicit approval.
**Pre-registration:** this document was committed before any live call of the experiment. The research questions, hypotheses, conditions, metrics and analysis rules below are **not changed after results are seen**. A change would need a new experiment version (a new prompt version, dataset version or config), and both would then be reported.
**Classification:** exploratory, on development data. No result from it is a benchmark claim (EVALUATION §11), and it never touches held-out data.

## 1. Motivation

In the prototype comparison (`evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna/`), gpt-5.4-mini got 40 printed amounts wrong, and gpt-6-luna got none wrong. The errors clustered on large, comma-grouped amounts. Two explanations compete:

- **Formatting sensitivity:** the model misreads digit grouping. Indian lakh/crore grouping (`1,15,967.18`) is less common in training text than Western grouping (`115,967.18`).
- **Normalisation burden:** Pipeline A asks the model to *rewrite* the amount, removing separators and currency. A model may copy characters well but rewrite them badly.

These explanations predict different fixes. The first needs a better model or input. The second can be fixed by **deterministic Python**: let the model copy what is printed, and do the normalisation in code (the project's rule that money is deterministic code, never an LLM decision). The prototype could not separate the two: it had 8 invoices, and every template had its own number format, layout and labels at once, so format was **confounded** with template. This experiment changes one thing at a time.

## 2. Research questions

| | Question |
|---|---|
| RQ1 | For gpt-5.4-mini, does the printed number format (Indian, Western, ungrouped) change monetary extraction accuracy? |
| RQ2 | Does asking for the raw printed string and normalising it in Python (Pipeline B) change accuracy compared with asking the model for normalised amounts (Pipeline A)? |
| RQ3 | How consistent is gpt-5.4-mini across three identical repeats of each condition? |
| RQ4 | Does gpt-6-luna show the same format sensitivity (one repeat)? |
| RQ5 | What does each condition cost per invoice, per primary-exact document and per fully transcribed document? |

## 3. Hypotheses (fixed before any result)

Each hypothesis names its measurement. "In the hypothesised direction" is a **descriptive** criterion: the pooled percentage-point (pp) difference points that way **and** more of the 12 invoices move that way than the other way. It is not a significance test (§10).

| | Hypothesis | Measured by |
|---|---|---|
| H1 | Grouped amounts (Indian or Western) produce more monetary errors than ungrouped amounts. | Paired comparisons *Indian vs ungrouped* and *Western vs ungrouped*, per model and pipeline. Expected: ungrouped accuracy higher. |
| H2 | Indian and Western grouping lead to different accuracy **where their printed strings differ** (values of 1,00,000 and above). | Paired *Indian vs Western*, restricted to those values. Expected direction: Indian lower. |
| H3 | Raw transcription plus Python normalisation (B) reduces monetary errors compared with model normalisation (A). | Paired *A vs B* within each format, per model. Expected: B higher, end to end (B's rejections count against B). |
| H4 | The format effects (H1, H2) differ between gpt-5.4-mini and gpt-6-luna. | The same paired comparisons per model, set side by side. Expected: smaller for Luna. |
| H5 | Repeated identical runs of gpt-5.4-mini are not fully consistent. | Consistency categories across the 3 rounds. Expected: at least one value *varies*. |

## 4. Dataset

`evaluations/datasets/synthetic-invoices/dev-amount-format-v1/` (datasheet alongside). Classified **development**. New seed `20261214`, with the prototype's 8 invoices not reused. The held-out split is untouched; it does not exist yet, and it will come from independent authoring (EVALUATION §3).

- **12 base invoices**, each rendered three times: **Indian** `1,15,967.18`, **Western** `115,967.18`, **ungrouped** `115967.18`. That gives 36 PDFs.
- **Templates:** 6 × T1 and 6 × T2, assigned by a seeded shuffle, so the document id reveals nothing.
- **Selection rule.** It is deterministic, documented, and never based on model results. Each invoice is redrawn until all three of these hold:
  - its printed amounts cover all three ranges (below 1,000; 1,000–99,999.99; 1,00,000 and above);
  - at least one Indian and Western string differs;
  - every variant renders without overflowing a cell.

  Two invoices needed a second draw; the rest were accepted on the first.
- **Printed money values per variant: 151**. Of these, **48** differ between Indian and Western (the values ≥ 1,00,000). Amounts below 1,000 print identically in all three variants, so they act as within-document controls.

| Range | Count | T1 | T2 |
|---|---|---|---|
| below 1,000 | 38 | 18 | 20 |
| 1,000 – 99,999.99 | 65 | 38 | 27 |
| 1,00,000 and above | 48 | 25 | 23 |

| Field type | below 1,000 | 1,000 – 99,999.99 | ≥ 1,00,000 |
|---|---|---|---|
| unit_price | 31 | 16 | 0 |
| line_net | 1 | 28 | 18 |
| line_tax (T1 only) | 6 | 14 | 1 |
| subtotal | 0 | 0 | 12 |
| tax_total | 0 | 7 | 5 |
| total | 0 | 0 | 12 |

The cells are uneven (e.g. no unit price ≥ 1,00,000; every subtotal and total ≥ 1,00,000). Range effects are therefore partly field-type effects, and this is reported, not adjusted away.

**Two scorer-only ground truths** per variant (`ground_truth/doc-NNNN.json`):
- `invoice`: the numerical values;
- `printed_amounts`: each money value's field, value, printed figure (`number`) and the whole printed string (`text`, with T2's `Rs. ` prefix on totals).

## 5. Controls

**Identical across the three variants:**
- the invoice: supplier, invoice number and date, PO, descriptions, codes, quantities, rates, values, notes and service period;
- the layout: template, fonts, page size and page count (1);
- every character of non-monetary text.

**How this is verified:**
- **At generation time** (`verify_variants`, which refuses to write otherwise):
  - each variant's PDF text layer, with **only the known printed figures** replaced by a placeholder, is identical across variants (whole-token matches only; no arbitrary number is stripped);
  - the number of replacements equals the number of printed amounts;
  - each PDF has one page.
- **Overflow:** a cell that would overflow raises an error, so no variant is clipped. Each value sits in a single-line cell with a fixed width and right alignment, so neither wrapping nor overlap is possible.
- **Unchanged outputs:** default rendering is byte-identical to before (the prototype dataset hash `2c96cc65…` is unchanged, and pinned in a test).

**Identical across conditions:** the model settings (`max_output_tokens = 4000`, `reasoning_effort = "none"`, `detail = "high"`, strict Structured Outputs, `store = false`, no SDK retries), the neutral file name, the pricing table and the code commit.

**Unavoidable differences, recorded:**
- **Variants:** the money figures differ, and therefore so do the PDF bytes and the request hashes. T2's totals carry `Rs. ` in every variant, because the prefix is part of the template and not of the format.
- **Pipelines** (§6):
  - the prompt's money rule and the schema's money fields differ;
  - B adds Python normalisation;
  - the input-token count differs slightly, because the prompt and schema differ in length.

## 6. Conditions: a 2 × 3 paired factorial

| | Indian | Western | Ungrouped |
|---|---|---|---|
| **A: normalised by the model** (`openai-extract-v1`, unchanged) | A1 | A2 | A3 |
| **B: raw transcription + Python** (`openai-extract-raw-v1`) | B1 | B2 | B3 |

**Pipeline A** is unchanged from the prototype runs. Prompt SHA-256 `8124375a…` and schema SHA-256 `f1d3ab4b…` are pinned in a test.

**Pipeline B:**
- **Prompt.** It is identical to A except for one rule. A's money line reads *"a plain decimal string without currency symbols, spaces or thousands separators"*. B's reads *"the amount exactly as printed … keep its digits, digit-group separators, decimal point and any currency symbol or prefix … never convert, regroup, reformat or round it"*. A test asserts that this is the only changed line.
- **Schema.** It is identical to A except for the six money fields: each becomes a string of 1–40 characters with no pattern, and `line_tax` stays nullable. A test asserts that only these six differ.
- **Post-processing.** Python normalises each amount (`ledgerlens.extraction.amounts`, §7) before the unchanged `validate_raw`.
- **Recorded per run:** the raw model output is kept in `predictions.jsonl`, and every normalised or rejected value goes to `normalisation.jsonl`. The prompt and schema SHA-256 are in the manifest.

**Limitation:** B's effect is the **combined** effect of its prompt, schema and post-processing. The experiment cannot attribute it to any one of them.

No other conditions, no other models, no other prompt changes.

## 7. The normaliser (Pipeline B)

It uses exact string operations on ASCII digits, so the result does not depend on the caller's Decimal context. It validates grouping *before* removing commas, and never repairs anything.

- **Accepts:**
  - Western, Indian or no grouping;
  - 0–2 decimals (`1,000` → `1000.00`; `950.5` → `950.50`; `1.15` stays `1.15`);
  - an optional `₹`, `Rs.`, `Rs` or `INR` prefix with at most one space;
  - surrounding spaces, tabs and no-break spaces;
  - at most 13 integer digits, and non-negative values (as the schema requires).
- **Rejects, with a reason:**

  | Reason | Examples |
  |---|---|
  | `invalid_grouping` | `1,2345.00`, `123,45`, `12,34,56.78`, `1,,000.00` |
  | `malformed_number` | `1.2.3`, `.50` |
  | `invalid_characters` | `12O0.00`, exponents, NaN, Infinity, signs, non-ASCII digits, text |
  | `too_many_decimals` | `1,000.123` |
  | `unsupported_prefix` | `$`, `USD`, `€` |
  | `empty`, `not_a_string`, `out_of_bounds` | |

- **When a value is rejected:**
  - the raw value is preserved;
  - the field and reason are recorded;
  - the document becomes a **schema failure** (the existing policy);
  - it still counts in every end-to-end denominator.

## 8. Measurements

The **unit** is one printed money value of one base invoice, identified by the invoice id and a gold-anchored field id (`lines[2:WIRE-11].unit_price`), never by a predicted position. Predicted lines are matched to gold lines by the primary scorer's alignment.

- **Existing metrics per run.**
  - Primary: header and line F1, document exact match, schema failure rate.
  - Secondary: unsupported optional fields, full transcription match.
- **Monetary accuracy (end to end)** over all 151 printed money values: unit price, line net, printed line tax, subtotal, tax total and total.
  - Every value gets one status:

    | Status | Meaning |
    |---|---|
    | `correct` | the extracted value equals gold |
    | `incorrect` | a different value was extracted |
    | `missing` | the line was not aligned, or no `line_tax` was extracted |
    | `rejected` | B only: the normaliser rejected the printed form |
    | `unavailable` | provider error, schema failure, or not attempted |

    The denominator never shrinks.
  - *Unsupported* values (a value the document does not print, such as a line tax on T2) are counted separately.
  - Breakdowns, with counts and percentages: by model, pipeline, format, range, field type, template and invoice.
- **Raw transcription** (B only; A is not penalised for not copying). Each model string is compared with the printed string: `exact`, or `number_exact` (equal once an INR prefix is ignored), `mismatch`, `missing` or `unavailable`.
- **Normalisation:** rejected values, rejection rate, reasons and affected documents. These are counted from *every* normalisation record, independent of line alignment, so a rejected amount on an extra or misidentified line still counts. Such a rejection is also listed in `monetary-errors.csv` as `rejected_unaligned`. *(Corrected after the GPT review of `5d4a6f2`.)*
- **Record integrity** *(added after GPT's review of `c742e10`)*: before analysis, each run's predictions must cover the planned invoices exactly once, in the recorded order, match the manifest's count and the plan's identity, and reproduce the saved primary metrics. Otherwise the analysis refuses to run.
- **Which runs are measured:** only `completed` runs. A run that stopped early (`aborted_budget`, or refused before any call) is no evidence of model performance. It is excluded from every accuracy, paired, consistency and cost-quality figure, and reported separately with its status, calls, spending and reason. Inside completed runs, provider errors, schema failures and normalisation rejections still count. *(Added after the GPT review.)*
- **Paired analysis**, on the same field identity in the same model and round:
  - **Categories:** both correct, both wrong, first wrong / second right, first right / second wrong, and missing (either side without a value).
  - **Also reported:** the pp difference (second minus first) and per-invoice counts (second better / first better / equal).
  - **Comparisons:**
    - within each pipeline: Indian vs ungrouped, Western vs ungrouped, and Indian vs Western restricted to differing strings;
    - within each format: A vs B.
- **Consistency** (Mini, 3 rounds), per condition and value:
  - categories: identical and correct, identical and wrong (the same wrong value), varies, or missing (any round without a value). "Same" means numerically equal (`7.0` = `7.00`), with exact-string (*lexical*) counts reported alongside. *(Corrected after GPT's review of `c742e10`; the first analysis compared strings.)*;
  - accuracy per round, mean, minimum and maximum.
- **Cost and latency** per run and per model × condition:
  - tokens, confirmed and unconfirmed cost;
  - cost per invoice, per primary-exact document and per fully transcribed document (undefined when zero);
  - P50 and P95 latency;
  - provider errors, schema failures and normalisation failures.

## 9. Execution order, budget and stopping

**Models.** Both were verified on the official OpenAI pages on 2026-12-14.

| Model | Input | Output | Repeats | Runs | Calls |
|---|---|---|---|---|---|
| `gpt-5.4-mini` | $0.75 / M tokens | $4.50 / M tokens | 3 | 18 | 216 |
| `gpt-6-luna` | $0.10 / M tokens | $0.50 / M tokens | 1 | 6 | 72 |

That gives at most **24 runs and 288 calls**, with no retries. The manifest records both the requested and the served model.

**Plan** (`evaluations/configs/m2-07-amount-format-series.toml`; `plan.json` is written once and recomputed identically on restart). It is derived from `order_seed = 20261215`, with independent random streams per shuffle.

| Position | Phase | Contents |
|---|---|---|
| 1–12 | **Pilot** | Mini round 1 and Luna's only round (all six conditions each), shuffled together. 144 calls. |
| 13–18 | **Repeats** | Mini round 2 (all six conditions), shuffled. |
| 19–24 | **Repeats** | Mini round 3 (all six conditions), shuffled. |

The repeats phase is 144 calls in total. Within each run the 12 invoices follow their own seeded order. Each call records its timestamp, and the manifest records the executed order.

**Budget.**
- **Proposed limit:** $1.00 for the whole series.
- **Per-run caps:** $0.35 (Mini) and $0.05 (Luna).
- **Upper bounds** from the provider's conservative estimate on the actual documents (`--dry-run`, which makes no call and reads no key):

  | Run | Upper bound | Cap |
  |---|---|---|
  | Mini | $0.296 | $0.35 |
  | Luna | $0.035 | $0.05 |

  This gives about $1.99 for the pilot and $3.56 for the repeats. The upper bounds assume all 4,000 output tokens and a 4,000-token image allowance per page, so they far exceed expected spending.
- **Expected spending.** Measured on the prototype: about 1,072 input and 262–267 output tokens per document. That projects about $0.002 per Mini call and $0.00024 per Luna call, so roughly **$0.16 for the pilot** and **$0.29 for the repeats** (about **$0.45 in total**). This is a projection, not a measurement. B's outputs may be slightly longer.
- **Series guard** (`series_budget.py`, an append-only, fsynced JSONL ledger):
  - Before every paid call: confirmed + unconfirmed + this call's estimate ≤ $1.00, or the call is not made. The total is rechecked after every response.
  - Calls with uncertain billing count at their estimate, and so does a call interrupted by a crash.
  - A call id can be reserved only once, so a restart never double-counts or repeats a call.
  - **Fails closed:** an existing ledger that is empty, cut short or lacks its initial series event is refused. A missing ledger is created only for a genuinely new series (no run events and no run directories).
  - **Reconciled before any call** (added after GPT's review of the pilot): a ledger cut short at a line boundary still parses, even when only its header is left. So before a phase makes any call, the runner checks the ledger against the run records:
    - every call in a finished run's `predictions.jsonl` must be settled in the ledger at the same cost and cost basis, and the run's calls must sum to its manifest's `cost_usd`;
    - a run that started but never finished must have left calls in the ledger;
    - every run directory, and every ledger call, must belong to a run that `runs.jsonl` records as started.

    Any mismatch refuses the phase with no call made (exit 7). `--dry-run` prints the same reconciliation, read-only.
  - **This is a local guard, not a provider-side ceiling:** one call can still cost more than its estimate.

**Stopping conditions.** The series stops at:
- any run that is not `completed`:
  - `aborted_budget`: its own cap or the series limit;
  - `invalid_leakage`;
- a run whose every call failed (for example, a bad key);
- the series ledger refusing a call.

A run that has started is never started again, so there are no retries. After the pilot, results are reported and the work **stops for review** before the repeats phase is requested. The repeats phase refuses to start unless every pilot run's manifest says `completed` and at least one of its calls succeeded; an end event alone is not enough.

## 10. Statistics

- **Independent units:** 12 base invoices.
- **Not independent:**
  - the 151 values within those invoices (clustered by invoice);
  - the three variants of one invoice (paired by design);
  - repeated runs of one condition.

  Pooling values across invoices or rounds and treating them as independent would be **pseudoreplication**. So:
  - every pooled count is shown with its per-invoice breakdown and per-invoice signs;
  - no p-values, confidence intervals or significance claims are made;
  - the findings are exploratory: they can suggest a hypothesis for a larger held-out test, and they cannot confirm one.

## 11. Limitations

- **Data:**
  - Synthetic, digital, one-page PDFs with clean text layers, two templates and one font.
  - The models also receive extracted text (the API sends text and page images), so this tests reading the text layer as much as reading the image.
  - Uneven range × field-type cells (§4).
  - Only INR formats; no scans; no other locales (e.g. `1.234,56`).
- **Design:**
  - B's effect combines prompt, schema and post-processing (§6).
  - Only two models. Luna originally got one repeat; it was raised to three before Phase 3 (§14).
  - Model versions behind unpinned aliases can change between runs; the served model is recorded.
- **Unicode digits differ between the pipelines:** the existing schema's money pattern uses `\d`, which in Python also matches non-ASCII digits (e.g. Devanagari), so Pipeline A's validation would accept them, while B's normaliser rejects them. The dataset prints only ASCII digits. Pipeline A is frozen for this experiment, so this is documented, not changed, and should later be made consistent in both pipelines.
- **Normaliser:** it is deliberately strict. A model that prints a valid amount in an unlisted form (e.g. `INR.`) is counted as rejected.
- **Cost:** it uses list prices with cached-input discounts ignored, so recorded costs are conservative.

## 12. Artefacts

- **During the runs** (git-ignored): `evaluations/runs/m2-07-amount-format/`, containing:
  - `plan.json`, `runs.jsonl` and `ledger.jsonl`;
  - `runs/<run_id>/` with the standard harness outputs plus `normalisation.jsonl` for B.
- **Results** (committed, Phase 4): `evaluations/results/2026-12-14-m2-07-amount-format/`, containing:
  - the run artefacts;
  - `comparison.json`, `comparison.md`, `paired-results.csv` and `monetary-errors.csv`, all generated by `python -m ledgerlens.evaluation.amount_analysis`;
  - a written `README.md` that interprets them against H1–H5.

## 13. Commands

```
cd backend
uv run python -m ledgerlens.evaluation.series --config ../evaluations/configs/m2-07-amount-format-series.toml --phase pilot --dry-run
# Phase 2 (only with approval):
uv run python -m ledgerlens.evaluation.series --config ../evaluations/configs/m2-07-amount-format-series.toml --phase pilot --allow-live
# Phase 3 (only with approval):
uv run python -m ledgerlens.evaluation.series --config ../evaluations/configs/m2-07-amount-format-series.toml --phase repeats --allow-live
# Phase 4 (offline):
uv run python -m ledgerlens.evaluation.amount_analysis --series ../evaluations/runs/m2-07-amount-format --dataset ../evaluations/datasets/synthetic-invoices/dev-amount-format-v1 --out ../evaluations/results/<date>-m2-07-amount-format
```

The series exits with 0 when the phase finished, 3 when it stopped early, 6 when the repeats phase is requested before the pilot has finished, and 7 when the ledger is damaged or does not reconcile with the run records (no call made).

## 14. Deviations from the pre-registered design

**1. Luna repeats raised from 1 to 3 (user decision, 2026-12-14, after the pilot and before any repeat run).**
- **Why:**
  - H5 asks whether repeated runs are consistent. With one Luna round, it was testable for Mini only.
  - The pilot measured Luna at about $0.0016 per run of 12 calls, so two more rounds of six conditions cost about $0.04.
  - GPT's review also noted that a perfect first round does not show that accuracy persists. That applies to every Luna condition.
- **What changed:**
  - `repeats = 3` for Luna in the series config.
  - The repeats phase therefore holds 24 runs (288 calls), not 12 (144). Luna's rounds 2 and 3 are shuffled in with Mini's.
- **What did not change:**
  - prompts, schemas, normaliser, scoring, dataset, model settings, run caps and the $1.00 series limit;
  - the hypotheses and their criteria;
  - the pilot. Round 1 of the new plan is identical, row for row, to the plan the pilot executed, and a test pins this.
- **Provenance:**
  - The runner refuses a `plan.json` that differs from the config's plan. So the plan the pilot executed was kept as `plan-pilot.json`, and the series directory now holds the new plan.
  - The pilot's manifests record the hash of `plan-pilot.json`.
- **Interpretation risk:** the decision was made after seeing the pilot results. It adds data and leaves every criterion unchanged, so it cannot make a hypothesis easier to support. It is recorded here anyway, as every deviation should be.

**2. An interrupted run is replaced (2026-12-14, user decision).**
- **What happened:** the Phase 3 process was killed when the agent session ended, at 15:17 UTC, during run 34 of 36 (`mini-r3-b1`, Mini B1 round 3).
  - 5 of its calls had completed and are settled in the ledger. Their responses were lost, because predictions are written when a run finishes.
  - A 6th call (doc-0004) was in flight. It stays charged at its estimate ($0.024752, unconfirmed), because whether it was billed is unknown.
  - Runs 35 and 36 had not started.
- **What changed:**
  - `replacements = ["mini-r3-b1"]` in the series config appends one run, `mini-r3-b1-rerun`, with the same condition, round and invoice order.
  - The runner accepts a plan that grows only by such runs, and it keeps the previous plan as `plan-<sha>.json`.
  - It refuses to replace a run that was not interrupted (started and never ended).
  - The original's call ids stay spent, so nothing is called twice under the same id.
- **Why this is a deviation:** the design says a started run is never retried. This re-runs a condition that has no usable results, so that every condition has three rounds. The interrupted run contributes no measurements, and it is reported in `runs_interrupted_and_replaced`.
- **Provenance note:** all 21 Phase 3 runs before the interruption record `git_dirty: true` at commit `242a4f1`.
  - The cause: while they ran, I edited `amount_analysis.py` and its tests, which were committed later as `3235e33`. The manifest reads the git state when each run finishes.
  - **What the evidence supports:** the 432 saved request hashes match the committed request implementation, as GPT reconstructed independently. Every run's primary metrics reproduce exactly from its predictions. The series process does not import `amount_analysis`.
  - **What it cannot prove:** that every source file executed during those runs was identical to `242a4f1`.
  - The remaining runs start from a clean, committed tree.
- **Lesson recorded, and fixed after the experiment:** the crash lost the running run's completed responses, because predictions were written only when a run ended.
  - The harness now journals each finished call to `predictions.partial.jsonl` before settling it, and the runner reconciles an interrupted run's journal against the ledger in both directions.
  - This applies to future runs. The historical interrupted run has no journal, and its lost responses are not reconstructed.
