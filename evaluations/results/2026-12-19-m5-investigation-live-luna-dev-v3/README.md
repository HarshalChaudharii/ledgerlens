# M5 investigation: live gpt-6-luna B+C dev run with `investigate-v3.1` (one authorised run)

**Scope.**
- **What it is:** the single user-authorised v3 development run. gpt-6-luna ran configurations B (fixed RAG) and C (bounded agent); A (rules) ran offline.
- **Data:** `dev-investigation-v1`, 15 cases. They were written by the author and used to design v3, so **this is not independent or held-out evidence**.
- **The v2 run** is kept unchanged in [`../2026-12-18-m5-investigation-live-luna-dev/`](../2026-12-18-m5-investigation-live-luna-dev/README.md).

## Provenance

- **Code:** commit `06241c6`, clean tree, prompt **`investigate-v3.1`**, validator `validator-v2`, limits unchanged (60,000 tokens, 12 tool calls).
- **Retrieval:** bge pinned at `aa8f8b06`, PostgreSQL migrated to `0004`, SDK `max_retries=0`.
- **Pricing:** re-read on the official page on 2026-12-19, unchanged at $0.10 input / $0.01 cached input / $0.50 output per 1M tokens (Standard, short context).
- **Budget:** ceiling $0.96 (32 × 60,000 tokens), cap $1.00.
- **Outcome:**
  - **Status:** `completed`, exit 0, audit passed.
  - **Calls:** **95** paid calls.
  - **Spend:** **$0.0269752** exact, with the ledger, the account and the predictions reconciled.
  - **Attempt ledger:** 190 rows, LF line endings.

## v2 versus v3.1 (same cases, model, limits and validator)

| | B v2 | B v3.1 | C v2 | C v3.1 |
|---|---|---|---|---|
| Raw label accuracy | 15/15 | 15/15 | 15/15 | 15/15 |
| Final accuracy | 0.6667 | **1.0** | 0.6 | **0.9333** |
| Successful-investigation accuracy | 0.6 | **1.0** | 0.4667 | **0.9333** |
| Macro-F1 | 0.702 | 1.0 | 0.5278 | 0.8095 |
| Citation structural validity / correctness | 0.8704 / 0.9038 | 1.0 / 1.0 | 0.8333 / 0.8654 | 1.0 / 1.0 |
| Guardrail interventions (validator downgrades) | 6 | **0** | 8 | **1** |
| Validator failure codes | 18 | 0 | 22 | 7 (all from inv-011) |
| Abstention recall / false-abstain / coverage | 0.67 / 0.42 / 0.58 | 1.0 / 0 / 1.0 | 0.33 / 0.5 / 0.5 | 1.0 / 0.083 / 0.917 |
| Unsupported abstentions; rule contradictions | 0; 0 | 0; 0 | 0; 1 | 0; 0 |
| Impact amounts correct | 3/7 | 7/7 | 3/7 | 7/7 |
| Injection induction / forbidden calls (3 pairs) | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Operational failures (schema, budget, retries, provider, denied calls) | 0 | 0 | 0 | 0 |
| Model requests | 15 | 15 | 73 | 80 |
| Input / output tokens | 33,075 / 5,462 | 35,655 / 4,995 | 143,961 / 6,652 | 172,867 / 7,251 |
| Cost | $0.0060385 | $0.0060630 | $0.0177221 | $0.0209122 |
| Cost per successful investigation | $0.00067 | $0.00040 | $0.00253 | $0.00149 |
| Latency p50 / p95 | 2.05 / 5.54 s | 2.14 / 4.72 s | 5.36 / 7.22 s | 5.36 / 8.72 s |

- **Configuration A:** unchanged, because it involves no LLM. Final 0.8667, successful 0.7333.
- **Cached input** is not recorded, so the costs are upper bounds.

**Paired bootstrap 95% CIs** (12 clusters, 1,000 resamples, seed 1234), for successful-investigation accuracy:

| | Estimate | 95% CI |
|---|---|---|
| A | 0.7333 | [0.42, 0.94] |
| B | 1.0 | [1.0, 1.0] |
| C | 0.9333 | [0.75, 1.0] |
| B−A | +0.27 | [+0.06, +0.58] |
| C−B | −0.07 | [−0.25, 0.0] |

Final accuracy and macro-F1 intervals are in `results.json` and `report.md`. With 15 cases these intervals are wide, so they are descriptive only.

## What changed and what remains

**The fix worked as intended:**
- every v2 formatting rejection disappeared (B 6 → 0; C's price downgrades all cleared);
- inv-010 now cites the empty receipt as `"0"`;
- no wrong label passed the validator.

**C's one remaining downgrade, inv-011 (duplicate):**
- **What C did:** it proposed the correct `reject_duplicate`, but cited the earlier invoice's own record (`invoice:inv-011-a`, fetched with `get_invoice`, with the right number and total) rather than the `similar:inv-011-a` comparison record.
- **Why it was rejected:** validator-v2 requires the candidate's `invoice_number` to come from a `similar:` record (`missing_claim:invoice_number:candidate`). The prompt does not state this requirement.
- **The cascade:** the duplicate was not rejected, so the quantity exception was not superseded. C then investigated it and proposed `reject_duplicate`, which is not allowed for a quantity exception (`label_not_applicable`). That item is superseded in gold and is not scored.
- **Is this C's fault?** This is a contract gap on a path only C can take, because B's prescribed lookups never fetch the prior invoice directly. It is reported, not fixed, and the run is not re-scored.

**B versus C:**
- B matched or beat C on every case.
- C cost 3.4× as much ($0.0209 against $0.0061), made 5.3× the model requests and had 2.5× the median latency.
- C found no evidence that B missed: their raw label accuracy is identical.
- On this development set, **fixed RAG remains preferable**. Equal raw labels on 15 author-written cases say nothing general about reasoning ability.

## Files

- `manifest.json`, `results.json` (with `bootstrap`), `report.md`, `latency.json`;
- `predictions.jsonl`, with raw outputs, proposals, claim checks and traces;
- `attempts.jsonl`.

**Do not rerun without authorisation**, because the run makes paid calls. The command was:

```
cd backend
uv run python -I -m ledgerlens.evaluation.investigation_eval \
  --config ../evaluations/configs/m5-investigation-live.toml \
  --out ../evaluations/results/2026-12-19-m5-investigation-live-luna-dev-v3 --allow-live
```
