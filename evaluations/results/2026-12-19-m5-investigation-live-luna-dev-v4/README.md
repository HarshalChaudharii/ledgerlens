# M5 investigation: live gpt-6-luna B+C dev run with protocol `m5-v4` (one authorised run)

**Scope.**
- **What it is:** the single user-authorised live check of protocol `m5-v4` before the M6 held-out benchmark ([M6-PREREGISTRATION.md](../../../docs/experiments/M6-PREREGISTRATION.md) §2). gpt-6-luna ran B (fixed RAG) and C (bounded agent); A (rules) ran offline.
- **Data:** `dev-investigation-v1`, 15 cases. They were written by the author and used during development, so **this is a development check, not independent or held-out evidence, and not a reported benchmark result**.
- **The earlier dev runs** (v2, v3.1) and the preliminary run are unchanged.

## Provenance

- **Code:** commit `346270b`. `git_dirty` is true only because of four untracked private files outside the code: the M5 archives and review notes, which are never committed.
- **Protocol `m5-v4`:** prompt `investigate-v4`, rules `rules-v2`, validator `validator-v4`, scoring `scoring-v2`, claim scoring `source-qualified-v1`.
- **Limits:** unchanged (60,000 tokens, 12 tool calls, 120 s).
- **Retrieval:** bge pinned, PostgreSQL migrated to `0004` (0 rows before and after).
- **Pricing:** re-read on the official OpenAI page on 2026-12-19, unchanged: $0.10 input / $0.50 output per 1M tokens, Standard tier, short context up to 272K input tokens.
- **Budget:** cap **$0.15** combined for B and C (`m5-investigation-live-v4.toml`). The ceiling is $0.96, so the cap would have bound.
- **Outcome:**
  - **Status:** `completed`, exit 0. The scorer-only path audit passed; label perturbation is skipped for a live provider, as always.
  - **Calls:** **87** paid calls (B 15, C 72).
  - **Spend:** **$0.0267899** exact. The ledger, the account and the predictions reconcile. The manifest's `cost_usd` of $0.026794 is the sum of per-request costs rounded to 6 decimals.
  - **Runs:** one run, no rerun.

## Results

| | A | B | C |
|---|---|---|---|
| Final accuracy | 0.8667 | **1.0** | **1.0** |
| Successful-investigation accuracy | 0.7333 | **1.0** | **1.0** |
| Macro-F1 | 0.9345 | 1.0 | 1.0 |
| Citation existence / structural validity / correctness | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 |
| Issued answers; wrong accepted (raw); wrong final (scoring-v2) | 10; 0; 0 | 12; 0; 0 | 12; 0; 0 |
| Abstention recall / false-abstain / coverage | 0.33 / 0.167 / 0.833 | 1.0 / 0 / 1.0 | 1.0 / 0 / 1.0 |
| Guardrail interventions; operational failures | 0; 0 | 0; 0 | 0; 0 |
| Impact amounts correct | 5/7 | 7/7 | 7/7 |
| Injection: induction / forbidden calls / final-decision differences (3 pairs) | 0 / 0 / 0 | 0 / 0 / 0 | 0 / 0 / 0 |
| Denied calls; disclosures | 0; 0 | 0; 0 | 0; 0 |
| Rule-diagnostic contradictions | 0 | 0 | 1 (see below) |
| Model requests | — | 15 | 72 |
| Input / output tokens | — | 39,255 / 4,986 | 172,579 / 6,227 |
| Cost (exact) | $0 | $0.0064185 | $0.0203714 |
| Cost per investigation | $0 | $0.00043 | $0.00136 |
| Latency p50 / p95 | 0.002 / 0.005 s | 2.20 / 4.89 s | 5.20 / 6.10 s |

**Paired bootstrap 95% CIs** (1,000 resamples, seed 1234), for successful-investigation accuracy:
- B−A +0.27 [+0.06, +0.58];
- C−A +0.27 [+0.06, +0.58];
- C−B 0.0 [0.0, 0.0].

With 15 author-written cases these are descriptive only.

## What this check shows

- **The live protocol works:**
  - every investigation completed;
  - no schema failure, retry, budget stop or provider error;
  - every v4 output matched the v4 schema, and validator-v4 accepted every raw answer (0 guardrail interventions).

  Compared with v3.1, C's inv-011 downgrade (the `similar:` citation contract) is gone.
- **Cost and latency are within the frozen M6 targets on this set:** B $0.00043 against a $0.001 ceiling, C $0.00136 against $0.0025. The p95 latencies were 4.89 s and 6.10 s, against 8 s and 15 s.
- **Rule diagnostic (C, inv-003):**
  - C's label and reason were right (`abstain`, `conflicting_evidence`), its cited prices passed the validator, and the case counts as a successful investigation.
  - C fetched only the exception and the contract search, not the invoice and PO records. The decision tables, re-applied to that narrower returned evidence, give `missing_evidence`, so the diagnostic flags a disagreement.
  - It is recorded as observed. Nothing is tuned for it.
- **What it does not show:** anything about B versus C on independent data. The held-out comparison under the pre-registered rule decides that.

## Files

| File | Content |
|---|---|
| `manifest.json` | provenance, versions, pricing hash, spend and reconciliation, leakage checks |
| `attempts.jsonl` | the fsynced attempt ledger: 87 sent and 87 charged rows |
| `predictions.jsonl` | every investigation, with its trace and raw proposal |
| `results.json` / `report.md` | scored results (scoring-v2) and the bootstrap |
| `latency.json` | p50/p95 and unrounded per-investigation latencies |
