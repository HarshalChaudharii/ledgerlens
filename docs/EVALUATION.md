# Evaluation methodology (planned)

**No datasets, results or benchmarks exist yet.** This file sets the rules that every future evaluation must follow. Concrete datasets, metrics and thresholds are defined in roadmap milestone M1.

## Principles

1. **Reproducible:** every run records the git commit, dataset version (content hash), config file, random seeds, model or provider identifiers with exact versions, and prompt versions. A result without these is not reported.
2. **Ground truth is independent and isolated:** expected answers are authored or verified by a human (or derived deterministically from the synthetic data generator). They are never produced by the system under test. The agent or pipeline being evaluated never has access to ground-truth files at run time, so the harness must load them only in the scoring step.
3. **Baselines first:** each AI component is compared against a simpler baseline (OCR/rules for extraction, BM25 for retrieval, a fixed workflow for investigation).
4. **Held-out and adversarial splits:** tuning uses a dev split only. Reported numbers come from a held-out test split. Adversarial sets cover prompt injection inside documents, conflicting evidence, near-duplicate invoices and malformed inputs.
5. **Honest reporting:** report variance across runs or seeds, sample sizes, and failures. Never fabricate, extrapolate or cherry-pick.
6. **No restricted data in Git:** only synthetic or appropriately licensed public data is committed. Restricted data lives in the git-ignored `evaluations/datasets/restricted/`.

## Planned measurements

| Area | Examples |
|---|---|
| Extraction | Field-level precision, recall and exact match; line-item matching F1; amount accuracy (exact `Decimal`); OCR/rule baseline vs multimodal |
| Retrieval | recall@k, MRR or nDCG for BM25 vs semantic vs hybrid, with and without a cross-encoder reranker |
| Investigation | Exception classification accuracy, recommendation correctness, citation validity (does the cited evidence support the claim); fixed workflow vs agent |
| Financial correctness | Matching or tolerance decisions vs ground truth (target: exact); idempotency of approval and actions under retries and duplicates |
| Security | Prompt-injection resistance (attack success rate), unauthorized-action attempts blocked |
| Operations | P50/P95 latency, throughput, error rate, inference cost per invoice or investigation (from recorded token usage) |

## Test tiers

| Tier | Runs in normal CI? | Needs live models? |
|---|---|---|
| Deterministic unit and regression tests | yes | no |
| Mocked-provider tests (recorded or fake LLM responses) | yes | no |
| Model evaluation (real providers) | no: manual or scheduled workflow with explicit approval | yes (costs money) |
| Performance and load tests | no: manual | depends |

Layout and conventions for result files: see [`evaluations/README.md`](../evaluations/README.md).
