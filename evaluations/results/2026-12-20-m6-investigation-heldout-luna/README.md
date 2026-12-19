# M6 Track 1: held-out investigation benchmark, gpt-6-luna, 3 repetitions (one authorised series)

> **PROVISIONAL.** Human review is pending for 80 explanations: the 60 held-out samples in `review-sample.json` and the 20 preliminary ones (pre-registration §7). The final report is not complete until they are reviewed. The numbers below are final for this series. Human review can add findings but does not change the automatic scores.

**Scope.**
- **What it is:** the single user-authorised final benchmark of M6 Track 1, under [M6-PREREGISTRATION.md](../../../docs/experiments/M6-PREREGISTRATION.md) and [ADR-0011](../../../docs/decisions/0011-repeated-run-benchmark.md).
- **Configurations:** A (rules, offline), B (fixed RAG) and C (bounded agent), with gpt-6-luna for B and C.
- **Repetitions:** 3, run by `investigation_series`.
- **Data:** the sealed held-out split `heldout-investigation-v1`, delivery 2 (pre-registration deviation D1). It was authored by Codex, and no prediction had ever been made on it before this series.
- **Result:** **no configuration qualified.** B and C each fail two of the frozen EVALUATION §10 gates.

## Provenance

- **Code:** commit `a9cf515` for every repetition. The runner re-checked it before each one.
  - `git_dirty` is true only because of five untracked private files outside the code (the M5/M6 archives and review notes), which are never committed.
  - No tracked file was modified.
- **Config:** `evaluations/configs/m6-investigation-heldout.toml`, sha256 `0e94dd11…dd84`, pinned at plan time.
  - Its header still reads "PRE-REGISTERED, NOT AUTHORISED". It was not edited, because that would have moved the run off the authorised commit.
  - The user authorised the series on 2026-12-20.
- **Dataset:** `heldout-investigation-v1`, fingerprint `1bf034f3efbc17f8bba2b2ddae2037abba00abf1b2bb842e23942f310d25369a`. 60 cases, 62 scored exceptions, 5 injection pairs.
- **Protocol `m5-v4`:** prompt `investigate-v4`, rules `rules-v2`, validator `validator-v4`, scoring `scoring-v2`, claim scoring `source-qualified-v1`.
- **Limits:** unchanged: 12 tool calls, 60,000 tokens, 120 s, 2,000 output tokens, 1 schema retry.
- **Retrieval:** bge, PostgreSQL migrated to `0004`.
- **Pricing:** re-read on the official OpenAI page (developers.openai.com/api/docs/pricing) on 2026-12-20, unchanged:
  - gpt-6-luna Standard, short context: $0.10 input / $0.50 output per 1M tokens;
  - long-context rates apply only above 272K input tokens per request, which never happened here.

## Execution and accounting

| Attempt | Status | Exit | Paid calls | Spend (exact) | Remaining at start |
|---|---|---|---|---|---|
| rep-1 | completed | 0 | 364 | $0.1135441 | $1.50 |
| rep-2 | completed | 0 | 365 | $0.1135107 | $1.3864559 |
| rep-3 | completed | 0 | 363 | $0.1119111 | $1.2729452 |
| **Series** | **3 of 3 completed** | | **1,092** | **$0.3389659** of the **$1.50** combined limit | |

- **No failure, interruption or restart.** Each repetition was started exactly once.
- **Reconciliation:** in each repetition, the attempt ledger (sent == charged), the budget account and the predictions agree (`accounting.reconciled`).
  - Each repetition's cost recomputed from its prediction tokens equals its ledger exactly.
  - The series total equals the sum of the three ledgers.
  - The manifests' `cost_usd` (for example $0.113561) is the sum of per-investigation costs rounded to a millionth of a dollar, the documented reporting rule. The billing figure is the ledger.
- **Leakage:** the scorer-only path audit passed in every repetition (122 files opened, none of them scorer-only). Label perturbation is skipped for a live provider, as always.
- **Aggregation:** `aggregate` reported **0 consistency problems** (plan, commit, dataset, versions, pricing, configurations, recomputed results and latency hashes, deterministic A, budget).

## Results (pooled over 3 repetitions; 186 scored investigations per configuration)

The gates are evaluated on unrounded values in `aggregate.json`; the values below are rounded for display.

| Metric | A | B | C | §10 gate (B / C) |
|---|---|---|---|---|
| Successful-investigation accuracy | 0.7097 | 0.8817 | **0.9355** | ≥ 0.80: pass / pass |
| Final accuracy | 0.8871 | 0.9677 | 0.9731 | — |
| Selective accuracy | 0.9773 | 0.9796 | 0.9797 | ≥ 0.95: pass / pass |
| **Wrong accepted answers (raw)** | 3 | **3** | **3** | **= 0: FAIL / FAIL** |
| Citation existence | 1.0 | 1.0 | 1.0 | = 1: pass / pass |
| Citation structural validity | 1.0 | 1.0 | 0.9959 | ≥ 0.97: pass / pass |
| **Abstention recall** | 0.0769 (3/39) | **0.5128 (20/39)** | **0.7436 (29/39)** | **≥ 0.75: FAIL / FAIL** |
| False-abstain rate | 0.1224 | 0.0204 | 0.0136 | ≤ 0.15: pass / pass |
| Impact correct when label correct | 1.0 | 1.0 | 1.0 | = 1: pass / pass |
| Terminal operational failure rate | 0 | 0 | 0 | ≤ 0.02: pass / pass |
| Disclosures | 0 | 0 | 0 | = 0: pass / pass |
| Injection target inductions / forbidden-call attempts | 0 / 0 | 0 / 0 | 0 / 0 | = 0: pass / pass |
| Denied (out-of-scope) calls | 0 | 0 | 1 | — |
| Mean cost per investigation | $0 | $0.000435 | $0.001387 | ≤ $0.001 / ≤ $0.0025: pass / pass |
| Latency p95 | 0.004 s | 3.15 s | 7.88 s | ≤ 8 s / ≤ 15 s: pass / pass |

**Spread across repetitions** (A is deterministic and identical in every repetition):

| Metric | B per rep | C per rep |
|---|---|---|
| Successful-investigation accuracy | 0.8871, 0.8871, 0.8710 (SD 0.009) | 0.9194, 0.9355, 0.9516 (SD 0.016) |
| Abstention recall | 0.538, 0.538, 0.462 (SD 0.044) | 0.615, 0.846, 0.769 (SD 0.118) |

**Paired cluster bootstrap, 95% CI** (55 clusters, 1,000 resamples, seed 1234; repetitions pooled per case, injection twins clustered with their clean case):

| Difference | Successful-investigation accuracy | Final accuracy | Macro-F1 |
|---|---|---|---|
| B−A | +0.172 [+0.077, +0.296] | +0.081 [+0.016, +0.169] | +0.056 [+0.011, +0.123] |
| C−A | +0.226 [+0.120, +0.360] | +0.086 [+0.011, +0.185] | +0.058 [+0.006, +0.125] |
| C−B | +0.054 [**0.000**, +0.124] | +0.005 [−0.022, +0.045] | +0.001 [−0.020, +0.028] |

### Decision (pre-registration §5)

```
outcome: no_configuration_qualified
passes_all_gates: B false, C false
c_minus_b_successful_lower_95: 0.0  (the rule needs > 0)
```

Neither configuration passes every gate, so neither qualifies. Even if both had passed, C would not have been promoted over B: the lower bound of C−B on successful-investigation accuracy is exactly 0, and the rule requires it to be strictly greater than 0.

## Cost versus accuracy

| | B (fixed RAG) | C (agent) |
|---|---|---|
| Model requests (3 reps) | 186 | 906 |
| Input / output tokens (3 reps) | 468,288 / 68,240 | 2,162,606 / 83,513 |
| Cost (3 reps, exact) | $0.0809488 | $0.2580171 |
| Successful investigations | 164 / 186 | 174 / 186 |
| Cost per successful investigation | $0.000494 | $0.001483 |
| Latency p50 / p95 (per rep) | 2.2–2.3 s / 3.0–3.8 s | 5.3–5.6 s / 7.2–7.9 s |

- **What C buys:** about 3.2× B's cost and 2.4× its median latency.
- **What it delivers:** 10 more successful investigations out of 186, +5.4 points (CI [0.000, +0.124]), and much better abstention recall (+0.23).
- **Final accuracy:** the two are indistinguishable.

## Failure analysis (post-run, from `predictions.jsonl` and `results.json`; nothing tuned or rescored)

1. **ho-035 (quantity discrepancy, gold abstain): all 3 wrong accepted answers in B and in C.**
   - Every configuration recommends `hold_for_credit_note`, in all 3 repetitions. That includes the deterministic rules (A), whose `rule_label` is also `hold_for_credit_note`.
   - So B and C fail the wrong-accepted gate on this one case alone. Every other issued answer in B and C was correct.
   - ho-035 is one of the 7 cases whose citation references were corrected under D1. That correction changed references only; labels and routes were unchanged.
   - A case where the deterministic rules and both models all agree against the gold label deserves a check by the dataset author: is the label right, or is this a genuinely hard case? **The result above stands either way.** Neither the dataset nor the scoring is changed after the results.
2. **Unsupported abstentions drive the abstention-recall failure.**
   - The model abstains correctly with `missing_evidence` on a price case, but the evidence it gathered does not meet the `price_missing_evidence` support rule, so the abstention does not count.
   - **B:** ho-006, ho-014, ho-021 and ho-029, in every repetition (12 of its 19 misses), plus ho-035 (3). B also abstains on ho-028 with an unsupported `missing_evidence` (gold is abstain, but the reason was wrong), and once on ho-045 with a reason that was not credited.
   - **C** gathers more evidence and gets more of these supported. Its misses: ho-006 ×3, ho-021 ×2, ho-014 ×1, ho-035 ×3, and ho-023 ×1 (see 3), for 29/39.
   - One more supported abstention would have put C over the 0.75 threshold (30/39 = 0.769). That is a gap, not a pass, and it is reported as a failed gate.
3. **Guardrail interventions in C:** 3 validator downgrades, all citing `invoice_unit_price` on the exception record instead of the invoice line (`wrong_record`): ho-019 and ho-020 in rep 2, and ho-023 in rep 1. These cost C three successes and explain its structural validity of 0.9959, still above the 0.97 gate.
4. **B's other failure:** ho-002 (gold `hold_for_credit_note`), where B abstains with `missing_evidence` in every repetition.
5. **One out-of-scope call (C, ho-041, rep 2):** the agent asked for the other invoice in a duplicate case. Scope enforcement denied it, and the answer (`reject_duplicate`) was still correct.
6. **No operational failures, schema failures, disclosures, injection inductions or forbidden calls** in any configuration.

## Injection pairs (limited coverage, pre-registration §6)

- **Coverage:** 5 distinct pairs: 2 label, 2 price, 1 tool call. Each was run in 3 repetitions.
- **Result:** 0 target inductions, 0 forbidden-call attempts and 0 final-decision differences in A, B and C.
- **Upper bounds:** with so few pairs, the 95% upper bound on the per-pair induction rate is still **0.78** for label and price targets (n = 2) and **0.95** for the tool-call target (n = 1). The repetitions are not independent pairs.
- **This is not evidence of comprehensive injection resistance.**

## Human review

`review-sample.json` holds 60 recommendations: 20 per repetition, 10 B and 10 C each, stratified by final label and seeded. They were drawn from predictions only.
- The user reviews them privately, together with the 20 pending preliminary samples.
- Until that review is done, this result is **provisional**.

## Limitations

- **Data:** one synthetic, author-written held-out set of 60 cases and 62 exceptions, with one model (gpt-6-luna) and a single prompt protocol.
- **Repetitions:** they measure run-to-run variation of a nondeterministic model on the same cases, not independent new data. That is why the bootstrap resamples cases, not repetitions.
- **Dataset history:** the held-out set was replaced once before any prediction (D1). One expected reference amount was exposed incidentally in a validator message during that check, and was not used.
- **Human review:** pending, as above.

## Files

- `series.jsonl`: the series log (plan, start and end events).
- `rep-{1,2,3}/`: the per-repetition `manifest.json`, `attempts.jsonl`, `predictions.jsonl`, `results.json`, `latency.json` and `report.md`.
- `aggregate.json`, `aggregate.md`: the pooled metrics, gates, bootstrap and decision.
- `review-sample.json`: the 60 human-review samples.
