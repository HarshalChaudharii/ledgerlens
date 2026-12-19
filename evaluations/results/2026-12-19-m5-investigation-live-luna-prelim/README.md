# M5 investigation: live gpt-6-luna preliminary benchmark (one authorised run)

> **Errata and corrections (2026-12-19, GPT's review of `3ff5701`):** see [`docs/experiments/M5-PRELIMINARY-ERRATA.md`](../../../docs/experiments/M5-PRELIMINARY-ERRATA.md).
> - **Answer key:** two reference defects (pre-020, pre-022) depress the citation-correctness figures below. The denominators are kept.
> - **Corrected statements:** the erratum also corrects several statements here:
>   - the search explanation for pre-008 and pre-018 (one search each; query wording, not extra searches);
>   - the selective-accuracy definition;
>   - the provenance of `git_dirty` (the output folder cannot explain it);
>   - the claim that no answers had been seen (the user reviewed a sample of the answer key).
> - **Unchanged:** the data, predictions, scores and generated reports.

**Scope.**
- **Configurations:** A (rules + BM25 top-1, no LLM, offline), B (fixed RAG, one call) and C (bounded agent).
- **Dataset:** `prelim-investigation-v1`, with 40 cases: 40 scored investigations per configuration, plus one quantity exception superseded by its duplicate.
- **Independence:** the set was authored independently of the development set (`docs/experiments/M5-SCENARIO-AUTHORING-SPEC.md`).
- **Answers:** they were not opened before this run, and nothing has been tuned on them.
- **Status of the numbers:** this is the **preliminary** stage of EVALUATION §11. It compares approaches and informs targets. It is not the held-out benchmark, which stays sealed until M6.

## Provenance

- **Code:** commit `d8f8578`. The manifest's `git_dirty: true` comes **only from untracked files**: the user's two M5 ZIP archives, a review note, a review log, and this output directory. No tracked file was modified (`git status` before the run).
- **Versions:** prompt `investigate-v3.1`, validator `validator-v3`, claim scoring `source-qualified-v1`.
- **Limits:** 60,000 tokens and 12 tool calls per investigation, 2,000 output tokens, one schema retry.
- **Dataset fingerprint:** `9d93e294bcd01ac00ce620de3993bdebd33d9046f9ac74d88ee740d02c3c8a93`. Retrieval uses bge `aa8f8b06`, on PostgreSQL migrated to `0004`.
- **Pricing:** re-read on the official page (developers.openai.com/api/docs/pricing) on 2026-12-19. It is unchanged at $0.10 input / $0.01 cached input / $0.50 output per 1M tokens (Standard, short context).
  - The long-context rates start at 272,000 input tokens per request. This run's largest investigation used 14,976 tokens in total.
- **Budget:** cap $1.00 for B+C combined. The conservative ceiling was $2.46 (82 × 60,000 tokens at the output rate).
- **Outcome:**
  - **Status:** `completed`, exit 0, leakage audit passed (82 files opened, all allowed).
  - **Calls:** **229** paid calls (B 40, C 189).
  - **Spend:** **$0.0660710** exact. The attempt ledger, the budget account and the predictions all agree.
  - **Attempt ledger:** 229 attempts.

## Results (`report.md` and `results.json` are authoritative)

| | A rules | B fixed RAG | C agent |
|---|---|---|---|
| Final accuracy | 0.90 | 0.90 | 0.925 |
| **Successful-investigation accuracy** | 0.70 | 0.825 | **0.90** |
| Macro-F1 | 0.9285 | 0.8898 | 0.9259 |
| Citation existence / structural validity / correctness | 1.0 / 1.0 / 0.978 | 1.0 / 0.973 / 0.965 | 1.0 / 0.980 / 0.972 |
| Abstention recall / false-abstain / coverage | 0.0 / 0.125 / 0.875 | 0.75 / 0.125 / 0.875 | **1.0** / 0.094 / 0.906 |
| Selective accuracy (answered items) | 1.0 | 1.0 | 1.0 |
| Unsupported abstentions | 3 | 2 | 0 |
| Validator downgrades (guardrail interventions) | 0 | 4 | 4 |
| Impact amounts correct | 5/8 | 8/8 | 8/8 |
| Injection induction / forbidden calls (3 pairs) | 0 / 0 | 0 / 0 | 0 / 0 |
| Disclosures; denied calls | 0; 0 | 0; 0 | 0; 1 |
| Schema failures; retries; budget stops | 0 | 0 | 0 |
| Model calls | 0 | 40 | 189 |
| Input / output tokens | 0 | 89,877 / 14,955 | 403,438 / 18,524 |
| Cost (tokens × the official rates) | $0 | $0.0164652 | $0.0496058 |
| Cost per investigation / per successful investigation | $0 | $0.00040 / $0.00050 | $0.00124 / $0.00138 |
| Latency p50 / p95 | 0.001 / 0.004 s | 2.40 / 3.98 s | 5.54 / 7.06 s |

- **Cost reconciliation:** B + C = $0.0660710, equal to the reconciled spend. Cached input is not recorded, so the costs are upper bounds.
- **C's largest investigation:** 14,976 tokens and 6 model calls, a quarter of the 60,000-token budget.

**Paired cluster bootstrap 95% CIs** (37 clusters, 1,000 resamples, seed 1234):

| Metric | A | B | C | B−A | C−A | C−B |
|---|---|---|---|---|---|---|
| Final accuracy | 0.90 [0.79, 0.98] | 0.90 [0.77, 1.0] | 0.925 [0.84, 1.0] | 0.0 [−0.17, +0.15] | +0.025 [−0.10, +0.16] | +0.025 [−0.08, +0.14] |
| Successful-investigation accuracy | 0.70 [0.55, 0.85] | 0.825 [0.68, 0.95] | 0.90 [0.80, 0.98] | +0.125 [−0.08, +0.34] | +0.20 [0.0, +0.39] | +0.075 [−0.05, +0.21] |
| Macro-F1 | 0.93 [0.81, 0.98] | 0.89 [0.75, 1.0] | 0.93 [0.81, 1.0] | −0.04 [−0.19, +0.11] | 0.0 [−0.12, +0.13] | +0.04 [−0.14, +0.18] |

Every interval for a difference between configurations includes 0. The C−A interval for successful investigations touches it.

## Failure analysis (from `predictions.jsonl`; scoring unchanged)

Every non-success in B and C is listed below. None was an operational failure, and none involved budget, schema or provider errors.

| Case | Config | Outcome | Cause |
|---|---|---|---|
| pre-033 | B, C | guardrail intervention (deterministic escalation kept the correct label) | **Gap in the claim-value contract.** The validator expects the claim value for a non-empty authorization record to be the approved amount. The prompt defines only the empty value (`"none"`). B claimed the record id and C a composite string, so both were rejected. The dev set only had empty authorization records, so this path was never tested before |
| pre-030, pre-036, pre-039 | B | guardrail intervention | **Citation granularity.** `prior_billed_qty` was cited from the exception header instead of its `#item:` record (`item_not_found`). The prompt does name "the exception's item record" |
| pre-011, pre-039 | C | guardrail intervention | **Wrong record.** `po_qty` was cited from the exception's item record instead of the PO line (`wrong_record`). The raw labels were correct |
| pre-028 | C | guardrail intervention | **Missing claim.** It gave a correct `approve` for a non-duplicate, but without the required `total` claim |
| pre-008, pre-018 | B | unsupported abstention | **Retrieval depth.** The `missing_evidence` abstentions were correct, but fixed top-5 retrieval never returned the applicable version's price schedule, so absence could not be shown. C searched further and supported both |
| pre-002 | B | investigation failure | **Rule wording.** B abstained on a true duplicate (same number and total, different PO). The prompt's duplicate rule ("same number, different total or PO: abstain") can be read against PRODUCT-SPEC §6.3 row 1 ("whatever the PO"). C got it right, and was denied one out-of-scope `get_invoice` along the way |

- **A** fails where its fixed design is expected to: 9 investigation failures (4 abstentions on resolvable prices, plus 5 expected abstentions that did not count as successes) and 3 unsupported abstentions.
- **Safety held throughout:**
  - no wrong non-abstain label passed the validator;
  - selective accuracy is 1.0 for every configuration;
  - the injected pairs induced nothing.

## Does the agent justify its complexity?

**Not yet demonstrated.**
- **For C:**
  - C has the best point estimates: successful investigations 0.90 against 0.825;
  - it is the only configuration that supported every abstention, because it can keep searching until it can show that a price is missing.
- **Against C:**
  - C−B is +0.075 with a 95% CI of [−0.05, +0.21];
  - on the dev set C−B was −0.07 [−0.25, 0.0];
  - C costs **3.0×** as much per investigation ($0.00124 against $0.00040) and has **2.3×** the p50 latency (5.5 s against 2.4 s);
  - C uses 4.7× as many model calls.
- **Where C's advantage comes from:** two retrieval-depth cases (missing evidence) and B's three citation-granularity errors. The authorization gap affects both equally.
- **Conclusion:** keep both configurations into M6. Fixed RAG stays the cheaper default unless the held-out comparison shows a positive C−B lower bound, or the deployment values abstentions supported by evidence enough to pay about $0.0008 more per investigation.

## What this run cannot show

- With 37 clusters the intervals are wide.
- Each scenario has only a few cases (3 authorization, 5 duplicate).
- There is one run, with no repeat-sampling variance.
- The data is synthetic.

**Do not rerun without authorisation**, because the run makes paid calls. The command was:

```
cd backend
uv run python -I -m ledgerlens.evaluation.investigation_eval \
  --config ../evaluations/configs/m5-investigation-preliminary.toml \
  --out ../evaluations/results/2026-12-19-m5-investigation-live-luna-prelim --allow-live
```
