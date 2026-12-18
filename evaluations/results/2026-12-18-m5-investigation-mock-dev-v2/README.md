# M5 investigation: mock dry run v2 (validator-v2, behaviour check)

**This is not a model comparison.** The provider is the deterministic `mock-investigator-v1`. It follows the decision tables by construction. This run reruns the [first dry run](../2026-12-18-m5-investigation-mock-dev/) after the corrections from GPT's review of `d22df32` ([ADR-0010, Revision 2](../../../docs/decisions/0010-bounded-investigation.md)). That directory is left unchanged as development evidence.

- **Versions:**
  - prompt `investigate-v2`;
  - validator `validator-v2`, which binds each amount to an item and requires abstentions to be supported.
- **Dataset:** `dev-investigation-v1` is unchanged: 15 cases and 15 scored investigations per configuration, plus 1 superseded quantity exception.
- **Retrieval:** pinned bge-small (`aa8f8b06`) on PostgreSQL 18.7 + pgvector. Indexing runs in a transaction that is rolled back, so 0 rows remain.
- **Provenance:**
  - commit `2baece8`, clean tree (`git_dirty: false`);
  - 0 paid calls, cost 0 USD;
  - accounting reconciled: 91 attempts, and ledger, budget account and predictions all 0.
- **Leakage:** the audit passed, and so did the label-perturbation check.
- **Repeatability:** a second run gave a byte-identical `predictions.jsonl` and `results.json`.

| | A | B | C |
|---|---|---|---|
| Final accuracy | 0.8667 | 1.0 | 1.0 |
| Successful-investigation accuracy | **0.7333** (v1: 0.8) | 1.0 | 1.0 |
| Abstention recall | **0.3333** (v1: 0.6667) | 1.0 | 1.0 |
| Unsupported abstentions (new) | 1 | 0 | 0 |
| Macro-F1 | 0.9345 | 1.0 | 1.0 |
| Citation existence / structural / correctness | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 |
| Impact amounts correct | 5/7 | 7/7 | 7/7 |
| Model calls | 0 | 15 | 76 |
| Raw labels contradicting the rules | 0/15 | 0/15 | 0/15 |

## What changed from v1, and why

**Configuration A on inv-006 (missing price evidence):**
- **What A did:** it abstained with `missing_evidence`, the expected label and reason. It cited the invoice price (315.00) and the PO price (298.00).
- **What A retrieved:** its one BM25 top-1 search returned `contract:C-81/base#chunk:2`, which is not a price schedule.
- **Why it is unsupported:** A never saw a schedule that lacks HAT-02, so the evidence does not show that the price is missing.
- **How it is scored:** validator-v2 records `abstain_support.supported = false`. The case is therefore an `unsupported_abstention`: final-label correct, but neither an investigation success nor abstention-recall credit.
- **Under v1:** this case counted as a success. That was GPT's third high finding, and the drop is the intended correction, not a regression.

**Everything else is unchanged.**
- B and C remain perfect by construction.
- A's three investigation failures from v1 remain: inv-003, inv-004 and inv-005, where BM25 top-1 returned a non-applicable version.

## Live forecast (informational, never enforced)

These figures are in `manifest.json` under `forecast`:
- **Forecast:** 91 calls, 339,126 input tokens and 182,000 output tokens. That is 0.124913 USD for gpt-6-luna at the `pricing.toml` rates of 2026-12-14.
- **Ceiling:** 32 possible LLM investigations × 60,000 tokens, all billed at the output rate, comes to **0.96 USD** for gpt-6-luna. There are 32, not 30, because inv-011's quantity exception is investigated when the duplicate is not rejected.
- **Enforcement:** enforcement uses per-request reservations, not this forecast. See [EVALUATION](../../../docs/EVALUATION.md) and [ADR-0010](../../../docs/decisions/0010-bounded-investigation.md).

**Reproduce:** needs `pnpm run db:up`, `pnpm run db:migrate` and the pinned model.

```
cd backend
uv run python -I -m ledgerlens.evaluation.investigation_eval \
  --config ../evaluations/configs/m5-investigation-mock.toml \
  --out ../evaluations/results/2026-12-18-m5-investigation-mock-dev-v2
```
