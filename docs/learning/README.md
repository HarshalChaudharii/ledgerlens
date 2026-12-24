# Learning notes

Personal revision notes for becoming an Applied AI Engineer through LedgerLens. They explain the concepts behind what the project actually implements, so you can understand and defend every meaningful decision in an interview.

**Status labels used in every note:**
- **Implemented:** in the code, with tests.
- **Planned:** specified in `docs/` but not built yet.
- **Measured:** an experimental result, with its data and scope stated. Prototype-stage measurements are inspection only, never benchmark claims (EVALUATION §11).

**Mastery** is yours alone. Change `[ ]` to `[x]` when you can explain the concept without notes and answer its self-assessment questions. Agents never tick it.

## Tracker

| # | Concept | Milestone | Priority | Implementation status | Notes | Mastered |
|---|---|---|---|---|---|---|
| 1 | Python type hints and mypy | M2 step 1 | Medium | Implemented | [01 §1](01-python-foundations.md#1-type-hints-and-mypy) | [ ] |
| 2 | Dataclasses | M2 steps 1–3 | Medium | Implemented | [01 §2](01-python-foundations.md#2-dataclasses) | [ ] |
| 3 | Pydantic and schema validation of untrusted output | M2 step 1 | **High** | Implemented | [01 §3](01-python-foundations.md#3-pydantic-and-schema-validation) | [ ] |
| 4 | Decimal arithmetic and rounding | M2 steps 1–2 | **High** | Implemented | [01 §4](01-python-foundations.md#4-decimal-arithmetic-and-rounding) | [ ] |
| 5 | Deterministic vs probabilistic systems | M2 (all steps) | **High** | Deterministic parts implemented; LLM extraction implemented and measured on the prototype | [02 §1](02-synthetic-data.md#1-deterministic-vs-probabilistic-systems) | [ ] |
| 6 | Synthetic data | M2 step 2 | **High** | Implemented | [02 §2](02-synthetic-data.md#2-synthetic-data) | [ ] |
| 7 | Ground truth | M2 step 2 | **High** | Implemented | [02 §3](02-synthetic-data.md#3-ground-truth) | [ ] |
| 8 | Seeds and reproducibility | M2 step 2 | **High** | Implemented | [02 §4](02-synthetic-data.md#4-seeds-and-reproducibility) | [ ] |
| 9 | Dataset fingerprinting | M2 step 2 | Medium | Implemented | [02 §5](02-synthetic-data.md#5-dataset-fingerprinting) | [ ] |
| 10 | Evaluation leakage | M2 steps 2, 5 | **High** | Implemented: audit-hook and perturbation checks (shuffled templates planned) | [02 §6](02-synthetic-data.md#6-evaluation-leakage) | [ ] |
| 11 | TP, FP and FN | M2 step 3 | **High** | Implemented | [03 §1](03-evaluation-metrics.md#1-tp-fp-fn-precision-recall-and-f1) | [ ] |
| 12 | Precision, recall and F1 | M2 step 3 | **High** | Implemented | [03 §1](03-evaluation-metrics.md#1-tp-fp-fn-precision-recall-and-f1) | [ ] |
| 13 | Micro vs macro averaging | M2 step 3, M5 | **High** | Implemented (micro M2; macro-F1 over the 7 labels, M5) | [03 §2](03-evaluation-metrics.md#2-micro-vs-macro-averaging) | [ ] |
| 14 | Exact-match evaluation | M2 step 3 | Medium | Implemented | [03 §3](03-evaluation-metrics.md#3-exact-match-evaluation) | [ ] |
| 15 | Line-item alignment | M2 step 3 | **High** | Implemented | [03 §4](03-evaluation-metrics.md#4-line-item-alignment) | [ ] |
| 16 | Hungarian assignment algorithm | M2 step 3 | Medium | Implemented | [03 §5](03-evaluation-metrics.md#5-hungarian-assignment-algorithm) | [ ] |
| 17 | Baseline comparisons | M2 step 4 | **High** | Rule baseline and two LLMs measured on the prototype (inspection only) | [03 §6](03-evaluation-metrics.md#6-baseline-comparisons) | [ ] |
| 18 | Run provenance and budget control | M2 step 5 | **High** | Implemented | [02 §7](02-synthetic-data.md#7-run-provenance-and-budget-control) | [ ] |
| 19 | Controlled model comparison | M2 step 6 | **High** | Implemented; measured on the prototype (one run per model) | [03 §7](03-evaluation-metrics.md#7-controlled-model-comparison-and-costquality-trade-offs) | [ ] |
| 20 | Cost–quality trade-offs (cost per correct document) | M2 step 6 | **High** | Measured on the prototype (inspection only) | [03 §7](03-evaluation-metrics.md#7-controlled-model-comparison-and-costquality-trade-offs) | [ ] |
| 21 | Controlled experiments | M2 step 7 | **High** | Implemented and run (36 runs, 3 rounds) | [04 §1](04-controlled-experiments.md#1-controlled-experiments) | [ ] |
| 22 | Independent, dependent and controlled variables | M2 step 7 | **High** | Implemented | [04 §2](04-controlled-experiments.md#2-independent-dependent-and-controlled-variables) | [ ] |
| 23 | Hypothesis-driven error analysis | M2 step 7 | **High** | Implemented (H1–H5 fixed before any run) | [04 §3](04-controlled-experiments.md#3-hypothesis-driven-error-analysis) | [ ] |
| 24 | Factorial design | M2 step 7 | Medium | Implemented | [04 §4](04-controlled-experiments.md#4-factorial-design) | [ ] |
| 25 | Paired evaluation | M2 step 7 | **High** | Implemented | [04 §5](04-controlled-experiments.md#5-paired-evaluation) | [ ] |
| 26 | Deterministic post-processing of LLM output | M2 step 7 | **High** | Implemented | [04 §6](04-controlled-experiments.md#6-deterministic-post-processing) | [ ] |
| 27 | Limits of LLM numerical extraction | M2 step 7 | **High** | Measured over 3 rounds (exploratory) | [04 §7](04-controlled-experiments.md#7-limits-of-llm-numerical-extraction) | [ ] |
| 28 | Raw vs semantic correctness | M2 step 7 | Medium | Measured over 3 rounds | [04 §8](04-controlled-experiments.md#8-raw-vs-semantic-correctness) | [ ] |
| 29 | Inference variability | M2 step 7 | **High** | Measured over 3 rounds | [04 §9](04-controlled-experiments.md#9-inference-variability) | [ ] |
| 30 | Consistency vs accuracy | M2 step 7 | Medium | Measured over 3 rounds | [04 §10](04-controlled-experiments.md#10-consistency-vs-accuracy) | [ ] |
| 31 | Development vs held-out data | M2 step 7 | **High** | Development split implemented; held-out planned | [04 §11](04-controlled-experiments.md#11-development-vs-held-out-data) | [ ] |
| 32 | Confounding | M2 step 7 | **High** | Implemented (prototype confound removed) | [04 §12](04-controlled-experiments.md#12-confounding) | [ ] |
| 33 | Cost–quality trade-offs in a multi-run series | M2 step 7 | **High** | Measured over 3 rounds | [04 §13](04-controlled-experiments.md#13-costquality-trade-offs) | [ ] |
| 34 | Sample size and pseudoreplication | M2 step 7 | **High** | Implemented (analysis rules) | [04 §14](04-controlled-experiments.md#14-sample-size-and-pseudoreplication) | [ ] |
| 35 | Numerical vs lexical equality | M2 step 7 | **High** | Implemented | [04 §15](04-controlled-experiments.md#15-numerical-vs-lexical-equality) | [ ] |
| 36 | Experimental artefact integrity and crash persistence | M2 step 7; extended in the PR #1 review | **High** | Implemented | [04 §16](04-controlled-experiments.md#16-experimental-artefact-integrity) | [ ] |
| 37 | Provenance and what it can prove | M2 step 7 | Medium | Recorded | [04 §17](04-controlled-experiments.md#17-provenance-and-what-it-can-prove) | [ ] |
| 38 | Tuning, freezing and adaptive overfitting | M2 step 8 | **High** | Applied (rules-v2 frozen at `df0e9a3`, one development run) | [04 §18](04-controlled-experiments.md#18-tuning-freezing-and-adaptive-overfitting) | [ ] |
| 39 | Paired binary outcomes and the exact McNemar test | M2 step 8 | Medium | Implemented | [04 §19](04-controlled-experiments.md#19-paired-binary-outcomes-and-the-exact-mcnemar-test) | [ ] |
| 40 | Descriptive breakdowns vs causal effects | M2 step 8 | **High** | Implemented | [04 §20](04-controlled-experiments.md#20-descriptive-breakdowns-vs-causal-effects) | [ ] |
| 41 | Heuristics that the development set cannot validate | M2 step 8 | Medium | Recorded; to be measured on held-out | [04 §21](04-controlled-experiments.md#21-heuristics-that-the-development-set-cannot-validate) | [ ] |
| 42 | Conditional vs end-to-end accuracy; errors validation cannot see | M2 step 8 | **High** | Measured | [04 §22](04-controlled-experiments.md#22-conditional-vs-end-to-end-accuracy-and-errors-validation-cannot-see) | [ ] |
| 43 | Verifying an external dataset before using it | M2 step 9 | **High** | Applied (FATURA v2 mapping) | [04 §23](04-controlled-experiments.md#23-verifying-an-external-dataset-before-using-it) | [ ] |
| 44 | Hidden environment dependencies in "deterministic" generation | PR #1 review | **High** | Implemented (ADR-0007); verified on Windows and Linux | [04 §24](04-controlled-experiments.md#24-hidden-environment-dependencies-in-deterministic-generation) | [ ] |
| 45 | ORM, migrations and isolated test databases | M3 step 1 | **High** | Implemented | [05 §1](05-persistence-and-matching.md#1-orm-migrations-and-isolated-test-databases) | [ ] |
| 46 | Exact money columns without silent rounding | M3 step 2 | **High** | Implemented | [05 §2](05-persistence-and-matching.md#2-exact-money-columns-numeric--decimal-without-silent-rounding) | [ ] |
| 47 | Detection versus decision; decision-table testing | M3 step 3 | **High** | Implemented | [05 §3](05-persistence-and-matching.md#3-detection-versus-decision-and-testing-a-rule-by-its-decision-table) | [ ] |
| 48 | Thin repository, atomic writes, routing to manual review | M3 step 4 | **High** | Implemented | [05 §4](05-persistence-and-matching.md#4-a-thin-repository-atomic-writes-and-routing-to-manual-review) | [ ] |
| 49 | Frozen scenario specs: hand-written expectations, two-sided data | M3 step 5 | **High** | Implemented | [05 §5](05-persistence-and-matching.md#5-frozen-scenario-specs-hand-written-expectations-two-sided-data) | [ ] |
| 50 | Clean-input vs end-to-end evaluation; error attribution | M3 step 6 | **High** | Implemented | [05 §6](05-persistence-and-matching.md#6-clean-input-versus-end-to-end-evaluation-and-error-attribution) | [ ] |
| 51 | BM25 lexical relevance | M4 | **High** | Implemented | [06 §1](06-retrieval.md#1-bm25-lexical-relevance) | [ ] |
| 52 | Dense embeddings and model pinning | M4 | **High** | Implemented | [06 §2](06-retrieval.md#2-dense-embeddings-and-model-pinning) | [ ] |
| 53 | pgvector and HNSW approximate nearest-neighbour search | M4 | **High** | Implemented | [06 §3](06-retrieval.md#3-vector-search-in-postgresql-pgvector-and-hnsw) | [ ] |
| 54 | Hybrid retrieval with reciprocal rank fusion | M4 | **High** | Implemented; measured | [06 §4](06-retrieval.md#4-hybrid-retrieval-with-reciprocal-rank-fusion-rrf) | [ ] |
| 55 | Ranking metrics: Recall@k, MRR, nDCG | M4 | **High** | Implemented | [06 §5](06-retrieval.md#5-ranking-metrics-recallk-mrr-ndcg) | [ ] |
| 56 | Chunking and versioned documents; similarity vs rules | M4 | **High** | Implemented; version rule implemented in M5 ([07 §6](07-agents-and-guardrails.md#6-rules-beside-retrieval-version-resolution-from-metadata)) | [06 §6](06-retrieval.md#6-chunking-and-the-limits-of-similarity-for-versioned-documents) | [ ] |
| 57 | Tool scoping: least privilege for an agent | M5 | **High** | Implemented | [07 §1](07-agents-and-guardrails.md#1-tool-scoping-least-privilege-for-an-agent) | [ ] |
| 58 | Structural validation vs correctness of citations | M5 | **High** | Implemented | [07 §2](07-agents-and-guardrails.md#2-structural-validation-versus-correctness) | [ ] |
| 59 | Abstention causes; final vs successful-investigation accuracy; coverage | M5 | **High** | Implemented | [07 §3](07-agents-and-guardrails.md#3-abstention-its-causes-and-two-accuracies) | [ ] |
| 60 | Fixed workflow vs agent: controlled A/B/C comparison | M5 | **High** | Measured on the dev set (one live gpt-6-luna run; not held-out) | [07 §4](07-agents-and-guardrails.md#4-fixed-workflow-versus-agent-a-controlled-comparison) | [ ] |
| 61 | Prompt injection: paired cases and target induction | M5 | **High** | Implemented on 3 dev pairs; full set planned (M6) | [07 §5](07-agents-and-guardrails.md#5-prompt-injection-paired-cases-and-target-induction) | [ ] |
| 62 | Rules beside retrieval: version resolution from metadata | M5 | **High** | Implemented | [07 §6](07-agents-and-guardrails.md#6-rules-beside-retrieval-version-resolution-from-metadata) | [ ] |
| 63 | Budget reservations vs forecasts; exact accounting and reconciliation | M5 | **High** | Implemented; used in the live dev run | [07 §7](07-agents-and-guardrails.md#7-budget-reservations-versus-forecasts) | [ ] |
| 64 | Guardrail false rejections: raw vs final accuracy, the output-format contract | M5 | **High** | Measured on the dev set | [07 §8](07-agents-and-guardrails.md#8-guardrail-false-rejections-the-output-format-contract) | [ ] |
| 65 | Paired cluster bootstrap confidence intervals | M5 | **High** | Implemented; used on the v3.1 dev run | [03 §8](03-evaluation-metrics.md#8-paired-cluster-bootstrap-confidence-intervals) | [ ] |
| 66 | Pre-registration and a decision rule fixed in advance | M6 | **High** | Applied (pre-registered; not run yet) | [04 §25](04-controlled-experiments.md#25-pre-registration-and-a-decision-rule-fixed-in-advance) | [ ] |
| 67 | Repeated runs, clustered resampling, zero-event upper bounds | M6 | **High** | Implemented; mock runs only | [04 §26](04-controlled-experiments.md#26-repeated-runs-clustered-resampling-and-what-zero-events-can-show) | [ ] |
| 68 | Contract-first APIs with generated types | M7.1 | Medium | Implemented | [08 §1](08-demo-api.md#1-contract-first-apis-with-generated-types) | [ ] |
| 69 | Background jobs, polling and duplicate-work protection; a budget ledger that outlives deletion | M7.1 | **High** | Implemented | [08 §2](08-demo-api.md#2-background-jobs-polling-and-duplicate-work-protection) | [ ] |
| 70 | Multi-tenant isolation enforced by the database; shared files, digest locks and lock order | M7.1 | **High** | Implemented | [08 §3](08-demo-api.md#3-multi-tenant-isolation-enforced-by-the-database) | [ ] |
| 71 | Showing a stored decision beside recomputed evidence (read model), tested for agreement | M7.2 | Medium | Implemented | [08 §4](08-demo-api.md#4-showing-a-stored-decision-beside-recomputed-evidence) | [ ] |
| 72 | Replaying recorded model output through today's code, verified by request hashes and trace | M7.3 | **High** | Implemented | [08 §5](08-demo-api.md#5-replaying-recorded-model-output-verified-against-the-recording) | [ ] |
| 73 | Append-only audit records enforced by the database: immutability triggers | M7.4 | Medium | Implemented | [08 §6](08-demo-api.md#6-append-only-audit-records-enforced-by-the-database-immutability-triggers) | [ ] |

**Priority:**
- **High:** core applied-AI or evaluation knowledge that interviewers probe.
- **Medium:** supporting engineering knowledge.

## How these notes are maintained

AGENTS.md asks agents to update the relevant note and this tracker when a milestone introduces a significant new or materially changed concept. They document only what changed and never regenerate everything. Each concept follows the same outline:

1. What it is
2. Why it exists
3. How it works
4. A LedgerLens example
5. Where it is implemented
6. Alternatives
7. Limitations
8. Code references
9. Interview questions
10. Self-check
