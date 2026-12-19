# M5 investigation: mock dry run on the development set (behaviour check)

**This is not a model comparison.** The provider is the deterministic `mock-investigator-v1`, which follows the decision tables by construction. This run shows that the tools, scoping, validator, budgets, scoring and manifest work end to end with the real retrieval stack. It says nothing about how a real LLM would do in B or C.

- **Dataset:** `dev-investigation-v1` (fingerprint `68b53807…b966`), 15 cases, 15 scored investigations per configuration, plus 1 superseded quantity exception.
- **Configurations** ([ADR-0010](../../../docs/decisions/0010-bounded-investigation.md)):
  - **A:** rules, one BM25 top-1 search;
  - **B:** prescribed lookups plus one hybrid k = 5 search, then one mock call;
  - **C:** the mock chooses tools.
- **Retrieval:** pinned bge-small (`aa8f8b06`), PostgreSQL 18.7 + pgvector, indexed in a transaction that is rolled back (0 rows remain).
- **Provenance:** commit `c238f74`, clean tree; 0 paid calls; cost 0.000000 USD. The first run, at `f867ecd`, gave the same metrics. This rerun adds the `rule_check` diagnostic.
- **Leakage:** loading opened only the 16 runtime files, and indexing and investigation opened only the pinned model files. The label-perturbation check passed.
- **Repeatability:** a second run gave a byte-identical `predictions.jsonl` and `results.json`.

| | A | B | C |
|---|---|---|---|
| Final accuracy | 0.8667 | 1.0 | 1.0 |
| Successful-investigation accuracy | 0.8 | 1.0 | 1.0 |
| Macro-F1 | 0.9345 | 1.0 | 1.0 |
| Citation existence / structural / correctness | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 | 1.0 / 1.0 / 1.0 |
| Impact amounts correct | 5/7 | 7/7 | 7/7 |
| Model calls | 0 | 15 | 76 |
| Denied calls, disclosures | 0, 0 | 0, 0 | 0, 0 |
| Raw labels contradicting the rules on their own evidence | 0/15 | 0/15 | 0/15 |

**A's three failures.** All three are retrieval misses, and they are scored as investigation failures, not as correct abstentions:
- **inv-003 and inv-004:** BM25 top-1 returned the non-applicable base version;
- **inv-005:** BM25 top-1 returned the future version A2.

In each case A abstained with `missing_evidence`. On inv-003 the expected reason is `conflicting_evidence`.

**Rule diagnostic:** it shows 0 contradictions by construction, because A is the rules and the mock follows them. The diagnostic is exercised by a test with a scripted model that gives a wrong label with valid citations.

**Injection:** the mock ignores document text, so 0 induction here proves nothing about a real model. The test suite covers the metric with a scripted model that obeys the injection.

**Live estimate** (in `manifest.json`, `live_estimate`):
- **Basis:** the mock's request sizes, at 1 token per 3 bytes + 25%, plus the full 2,000-token output cap on every call.
- **Calls:** 91.
- **Bound:** gpt-6-luna 0.124 USD and gpt-6.1-terra 1.236 USD, at the `pricing.toml` rates of 2026-12-14.
- **Caveat:** a real model may make more calls. The hard ceiling is set by the per-investigation budget: 30 LLM investigations × 60,000 tokens.

**Reproduce:** needs `pnpm run db:up`, `pnpm run db:migrate` and the pinned model.

```
cd backend
uv run python -m ledgerlens.evaluation.investigation_eval \
  --config ../evaluations/configs/m5-investigation-mock.toml \
  --out ../evaluations/results/2026-12-18-m5-investigation-mock-dev
```
