# m2-08 development comparison: rules + OCR vs gpt-6-luna Pipeline B (2026-12-15)

**Stage: development-scale evaluation (EVALUATION §11).** These are point estimates with paired counts on 50 synthetic invoices. They are not a benchmark claim and not a claim about real documents.

This compares the two systems fixed before the development set was seen (`docs/experiments/M2-08-EXTRACTION-COMPARISON.md`):

- **rules-ocr:** rules-v2, frozen at `df0e9a3`, with `rules_sha256 8f634072…`. Its single run and full analysis are in `../2026-12-15-m2-08-rules-dev/`.
- **luna-b:** `gpt-6-luna`, Pipeline B (`openai-extract-raw-v1`), unchanged since step 7. **One paid run**, user-authorised with a $0.20 cap. The artifacts are in `luna-run/`.

**The authorised Luna development run has been consumed.** No further paid run is authorised. `m2-08-luna-dev.toml` is kept exactly as it was when run, including its pre-authorisation header comment, because it is the historical configuration of this run.

Neither system was changed after its development result was seen.

## Luna run provenance

| Item | Value |
|---|---|
| Run | `20261215T111127Z-m2-08-luna-dev`, status `completed`, 50/50 documents, 0 provider errors |
| Commit | `fdab5108c4e2a19dd7e04362d472c278666bb502` (`git_dirty: false`) |
| Config | `evaluations/configs/m2-08-luna-dev.toml`: effort `none`, detail `high`, `max_output_tokens` 4000, cap $0.20 |
| Served model | `gpt-6-luna` (an unpinned alias; no dated snapshot is published) |
| Prompt / schema | `prompt_sha256 0ff87fe9…`, `schema_sha256 e29dface…`, amount mode `raw` (all 597 returned amounts normalised, none rejected) |
| Dataset | `dev-extraction-v1`, sha256 `10dd64f48ef0f97841fca0b405fe980c853dcd30a33fc26a5062e5311bf58c09`, the same 50 files as the rules run |
| Leakage | `scorer_only_paths_untouched`: passed. `label_perturbation_invariant`: skipped by design for a nondeterministic live provider. It is verified with deterministic providers in tests. |

**Pre-flight checks** (all done before the paid call):
- **Pricing:** `pricing.toml@2026-12-14` gives $0.10 input and $0.50 output per 1M tokens. This was re-checked against the OpenAI pricing page on 2026-12-15. Long-context rates apply only above 272K input tokens per request, which one invoice never reaches.
- **Dataset fingerprint:** matched.
- **Configuration:** checked against the step-7 default.
- **Upper-bound estimate:** 435,358 input + 200,000 output tokens = $0.1435, under the $0.20 cap.

Command, from `backend/`:

```
uv run python -m ledgerlens.evaluation --config ../evaluations/configs/m2-08-luna-dev.toml --allow-live
```

The comparison was generated offline from the saved artifacts of both runs:

```
uv run python -m ledgerlens.evaluation.compare ../evaluations/results/2026-12-15-m2-08-rules-dev/run ../evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/luna-run --dataset ../evaluations/datasets/synthetic-invoices/dev-extraction-v1 --labels rules-ocr luna-b --extraction --out ../evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev
```

The comparison re-scores both runs from their saved predictions. Every saved score row and both `metrics.json` files reproduced exactly.

**Luna artifacts** (`luna-run/`), copied unmodified from the git-ignored `evaluations/runs/`, sha256-identical:

| File | sha256 |
|---|---|
| `manifest.json` | `b5f6faeb7c7bb474e6bc3f268585decbf557ec29a2ba26ef4d744f25bc075f52` |
| `predictions.jsonl` | `62d090453940d35306315c119312c4701b0027f9123997494f01c17ec755d04a` |
| `normalisation.jsonl` | `1fbcb4d91aec49862e636bf6cb660bee737b6f208e12c9b6d7c198eb0ab849b8` |
| `scores.jsonl` | `d64d49c87dc53871568a58f24381462b79718208961cbe1bdb5cb0dda012df81` |
| `metrics.json` | `9927018442726723d06e6caa4e4cb1977bd1b057a9d832a74b2dd9976a1964b6` |
| `diagnostics.json` | `e313a344b2b8df04d5d793761058c3386b1bea3d0682441a4be8abbfd3543fbc` |
| `differences.jsonl` | `672a8ef411bde63c786287dcb73f5c6a21953986b51016c3fb4de93e8c2eace7` |

No API key is in any artifact: a key-pattern scan of `luna-run/` found nothing.

## Results

| Metric | rules-ocr | luna-b |
|---|---|---|
| Document exact match | 45/50 (90%) | **49/50 (98%)** |
| Full-transcription match (secondary) | 21/50 | 46/50 |
| Header F1 | 0.968 | 0.997 |
| Strict line F1 | 0.959 | 1.000 (176/176 lines) |
| Monetary accuracy (primary, end to end) | 554/594 (93.3%) | **594/594 (100%)** |
| Monetary accuracy, schema-valid only (secondary) | 554/558 (99.3%) | 594/594 (100%) |
| Total correct | 47/50 | 50/50 |
| Schema failures | 3 | 0 |
| Validation = expected | 45/50 | 50/50 |
| Silent corruption (money) | 0 of 5 documents with a money error | 0 of 0 |
| Unsupported optional-field values (secondary) | 0 of 150 | 3 of 154 |
| Latency P50 / P95 | 0.019 s / 2.834 s | 4.611 s / 8.070 s |
| Calculated cost (see Token usage) | $0 | **$0.019178** ($0.000384 per invoice) |

### Pre-specified tests (exact two-sided McNemar on paired documents)

| Outcome | both correct | rules only | Luna only | neither | p |
|---|---|---|---|---|---|
| Document exact match | 44 | 1 | 5 | 0 | **0.219** |
| Total match | 47 | 0 | 3 | 0 | **0.250** |
| Money values (counts only, no test) | 554 | 0 | 40 | 0 | n/a |

**Neither test is significant at 0.05.** With only 6 and 3 discordant documents, 50 invoices cannot establish a difference at this level. Even 0 vs 5 would give p = 0.0625. The direction favours Luna, but this development set does not show it statistically.

Money values are counted without a test, because the values of one invoice are correlated. All 40 discordant money values come from 5 documents.

### Digital vs scanned

These groups hold different invoices, so the comparison is descriptive.

| | Digital (30): rules-ocr | Digital (30): luna-b | Scanned (20): rules-ocr | Scanned (20): luna-b |
|---|---|---|---|---|
| Documents exact | 30/30 | 29/30 | 15/20 | **20/20** |
| Money values correct | 361/361 | 361/361 | 193/233 | **233/233** |
| Schema failures | 0 | 0 | 3 | 0 |
| Full transcription (secondary) | 16/30 | 28/30 | 5/20 | 18/20 |
| Latency P50 (s) | 0.012 | 4.212 | 1.465 clean, 1.985 degraded | 3.843 clean, 5.366 degraded |

The full-transcription counts come from the `medium` breakdown in `comparison.json`, which `compare` derives from the saved predictions. Rules + OCR loses full transcription mainly to the `notes` field it never extracts. Luna loses it on doc-0004 (the date) and on three unsupported line-tax values. In this same breakdown, the paired exact-match counts on scans are 0 vs 5 (p = 0.0625). This was **not** a pre-specified test and is descriptive only.

- **On digital PDFs, the text-layer rules are as good as Luna or better:** 30/30 exact against 29/30, and they are free and about 350× faster at P50.
- **On scans, Luna made no primary error:** 20/20 primary exact matches and 233/233 money values, while rules + OCR had 5 failing documents. It is **not** error-free on scans: full transcription is 18/20, because on two degraded scans (doc-0024, doc-0034) it put the printed tax total into an unprinted per-line tax.

The by-template and by-format tables are in `comparison.md`.

## Secondary diagnostics (definitions and results)

These are reported alongside the primary metrics and never replace them. "Validates" means the deterministic arithmetic validation returned `valid`. `rounding_warning` and `invalid` are counted separately.

| Diagnostic | Definition (numerator / denominator) | rules-ocr | luna-b |
|---|---|---|---|
| Silent primary exact-match errors | Schema-valid documents that are **not** a primary exact match yet validate `valid` / all 50 documents | 0 | **1** (doc-0004) |
| Schema-valid non-exact documents, by validation outcome | Every schema-valid document that is not a primary exact match | `invalid`: 2 | `valid`: 1 |
| Validated documents with any transcription difference | Documents validating `valid` that are not a full-transcription match / documents validating `valid` | 23/43 (all `notes` omissions) | 4/48 (doc-0004, 0024, 0034, 0044) |
| Unsupported line-tax predictions | Aligned lines with a predicted `line_tax` where the gold prints none / aligned lines whose gold prints no `line_tax` (schema failures have no aligned lines) | 0/83 | 3/84 |

**Reading:**
- Every primary error the rules made was caught: it failed the schema or was flagged `invalid`.
- Luna's one primary error passed validation silently.
- "0 silent corruption" on money therefore does **not** mean Luna made no silent error.

## Per-document changes (rules-ocr → luna-b)

**Improvements (5): the five baseline failures, every one fixed by Luna.**

| Document | Template, quality, format | Baseline failure | Luna |
|---|---|---|---|
| doc-0002 | T4, clean scan, Indian | OCR lost a comma in `1,41,827.25`; a line merged into the previous description; `invalid` | exact, `valid` |
| doc-0016 | T1, clean scan, Indian | stray space in the subtotal `2,21 ,232.31`; schema failure | exact, `valid` |
| doc-0028 | T1, degraded scan, Indian | date `14-04-2026` OCR'd as `44-04-2026`; schema failure | exact, `valid` |
| doc-0045 | T3, degraded scan, Western | `1` OCR'd as `4` in two amounts; `invalid` | exact, `valid` |
| doc-0048 | T3, clean scan, Indian | stray space in `7,31 ,823.99`; schema failure | exact, `valid` |

All five baseline failures were OCR misreads that Luna's direct reading of the page image avoided. This includes the Indian digit grouping, where 4 of the 5 baseline failures occurred.

**Regressions (1):**

| Document | Template, quality, format | Luna error | Detected? |
|---|---|---|---|
| doc-0004 | T3, digital, Indian | The printed `Date of Issue 03/05/2026` (day/month, T3's convention; gold 2026-05-03) was returned as `2026-03-05`, with day and month swapped | **No.** The document validates `valid`. It is a silent date error. The money-only silent-corruption metric does not count it, so it is reported here explicitly. |

The rules got doc-0004 right, because T3's date format is encoded in its parser. Of the 6 T3 documents with an ambiguous date (day ≤ 12), Luna swapped 1 and read 5 correctly.

**Limitation: ambiguous dates.** This failure exposes two existing limits; neither is fixed here:
1. **Arithmetic validation cannot detect it.** Validation checks amounts against each other. A date, code or name can be wrong while every sum still adds up, so the document validates `valid`.
2. **The existing extraction prompt does not resolve it.** Pipeline B's prompt asks for ISO dates but gives no rule for a printed date that reads either way, and the model must infer the convention. Neither a prompt change nor a date-plausibility check is made in this step. Either would be a new, separately evaluated version.

**Secondary, not exact-match errors:** on 3 single-line invoices (doc-0024 and doc-0034, degraded T2 scans; doc-0044, digital T4), Luna put the printed tax total into the line's `line_tax`. These invoices print no per-line tax. The value is the printed tax total, so it is a printed number in the wrong slot, not a computed or invented one. It does not affect the primary metrics, and it is why full transcription is 46/50 rather than 49/50.

## Token usage and expenditure

| | Input tokens | Output tokens | Cost (USD) |
|---|---|---|---|
| Upper-bound estimate (pre-flight) | 435,358 | 200,000 | 0.143526 |
| **Actual tokens (API-reported usage)** | **109,706** | **16,398** | |
| Calculated cost: the sum of 50 per-request costs, each rounded half up to $0.000001 (the harness's recorded figure) | | | **0.019178** |
| Calculated cost: total tokens × price, unrounded | | | 0.0191696 |
| Confirmed / unconfirmed (harness accounting basis) | | | 0.019178 / 0.000000 |

- **Calculated cost and billing are different things.** Both cost figures are *calculated* from the API-reported token usage and `pricing.toml@2026-12-14`. The difference between them is per-request rounding, less than $0.00001.
- "Confirmed" means that every request's usage was reported by the API (`cost_basis: actual`); none is an upper-bound estimate. It does **not** mean the amount was reconciled with OpenAI's invoice.
- The actual provider billing was not observed. The pricing table ignores cached-input discounts, so billing could be slightly lower; this was not checked.
- The recorded figure ($0.019178, in `manifest.json` and `predictions.jsonl`) is the historical record and is not changed.
- Usage against the estimate: input 25%, output 8%. The calculated cost is 13% of the upper bound, within the expected $0.015–0.025.
- The cap ($0.20) was never approached. There were no retries and no other paid call.

## Interpretation limits

- The data is synthetic and uses 4 templates. The rules' author knew the templates, which favours the baseline. One Luna run was made, and run-to-run variability is not measured here (step 7 measured it).
- Quality groups contain different invoices. A one-document difference in a group of 10 is 10 percentage points.
- Latency is from one development machine and network. It is not a performance claim.
