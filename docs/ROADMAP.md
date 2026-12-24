# Roadmap

Ordered around the applied-AI objective ([ADR-0004](decisions/0004-applied-ai-scope.md)). **Every AI component ships together with its evaluation harness and a baseline comparison**; evaluation is never left to the end. Each milestone ends with `pnpm run check` passing, an updated `docs/STATUS.md`, `TECH-STACK.md`/`VISUAL-GUIDE.md` updated if affected, and one independent review. Scope: [PRODUCT-SPEC.md](PRODUCT-SPEC.md). Metrics: [EVALUATION.md](EVALUATION.md).

## M0: Repository foundation ✅

Monorepo, FastAPI health endpoint, Next.js landing page, Docker PostgreSQL 18 + pgvector, agent instructions and handoff docs.

## M1: Product spec and evaluation plan ✅

`docs/PRODUCT-SPEC.md` and `docs/EVALUATION.md`, approved by the user on 2026-12-12 after two Codex reviews and one round of targeted corrections.

## M2: Multimodal extraction + extraction evaluation

- A seeded synthetic generator for suppliers, POs and invoices. It renders digital PDFs and noisy scanned images across templates T1–T8 and writes a separate ground-truth JSON.
- A Pydantic invoice schema, plus the arithmetic validation from PRODUCT-SPEC §5 (`Decimal`, unit-tested).
- **Baseline:** text layer/OCR + rules. **Main:** a multimodal LLM behind one small provider function, with a mocked implementation for tests.
- An evaluation harness: metrics, run manifests, the budget cap and the leakage checks (scorer-only paths, label-perturbation invariance).
- The database is **not** needed yet: inputs and outputs are files.

Built progressively (EVALUATION §11): prototype on 5–10 documents with the mock provider, then the development and preliminary stages. The full benchmark runs only once the pipeline is stable.

**Accepted when:**
- the metric functions are unit-tested, including the strict line-item cases;
- dev-split results are recorded for the baseline and at least one model;
- the FATURA v2 field mapping is verified;
- the final held-out benchmark can come later, at M6, once targets are frozen.

## M3: Minimal domain + deterministic matching

- SQLAlchemy 2 + Alembic + psycopg. This includes the first migration with `CREATE EXTENSION IF NOT EXISTS vector`. It is the database work [ADR-0003](decisions/0003-defer-database-layer.md) assigned to the former M2.
- The generator gains GRNs, PO authorizations and scenario specs for §6.1–6.4.
- Three-way matching and detection of the four record-based scenarios.

**Accepted when:**
- detection of rules 6.1–6.4 (including detector negatives) is 100% correct on frozen clean-input cases, with a test per rule, per decision-table row and per worked example;
- the end-to-end detection metrics on M2 output are recorded.

Scenario 6.5 is completed in M4 and M5.

## M4: Hybrid retrieval

- A contract and amendment corpus, including superseded and conflicting amendments (scenario §6.5).
- Chunking, BM25, dense embeddings in pgvector, and RRF.
- A labelled query set.

**Accepted when:** Recall@k, MRR, nDCG and applicable-version@1 are reported for BM25, dense and hybrid RRF, with latency. A cross-encoder reranker is an optional M6 experiment, done only if the dev results justify its cost.

## M5: Bounded agent investigation

- Scoped read-only tools (PRODUCT-SPEC §8), the recommendation schema, the evidence validator and abstention.
- Comparison configurations (EVALUATION §7): **A**, the deterministic baseline; **B**, a fixed hybrid-RAG + LLM workflow; **C**, the agent. B and C use the same LLM and comparable budgets.
- The Codex-authored held-out scenarios, and the paired injection and robustness sets.

**Accepted when:** successful-investigation and final accuracy, macro-F1, the three citation levels, abstention and coverage, and the injection metrics (EVALUATION §5) are reported for A, B and C on the dev and preliminary sets, with cost and latency per investigation. The leakage checks must pass. The held-out and adversarial final runs happen in M6.

## M6: Evaluation consolidation and experiments

The final benchmark (EVALUATION §11) on the held-out and adversarial splits, using the targets frozen beforehand. Model, configuration and retrieval sweeps (including the optional reranker); accuracy vs P95 latency vs cost; a consolidated results report. Target claims are filled in from results only, and quality thresholds are recorded in EVALUATION §10.

## M7: Demo application

A minimal Next.js UI: pick or upload an invoice, see the extracted fields and validation, the exceptions, the investigation trace with cited evidence, and simulated accept/override review. No authentication.

Plan: [M7-PLAN.md](M7-PLAN.md) ([ADR-0012](decisions/0012-demo-application.md)). It is built backend-first and contract-first, in five phases. Each phase takes its backend API through tests and Swagger, then generates the frontend types, then builds the frontend:
- **M7.1:** upload, extraction and the validation playground;
- **M7.2:** invoice history, matching and discrepancies;
- **M7.3:** AI investigation, retrieval and evidence;
- **M7.4:** human review and overrides;
- **M7.5:** integration testing and visual polish (implemented 2026-12-21).

It runs offline by default: live AI only when the server is armed and the user confirms the run.

## Later (only if justified by results)

More exception types, CI enablement, deployment, and anything from the deferred list in PRODUCT-SPEC §2.
