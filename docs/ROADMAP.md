# Roadmap

Milestones are sequential unless noted otherwise. Each one ends with green CI, an updated `docs/STATUS.md` and an independent review. Milestones after M1 are indicative and get refined when M1 is done.

## M0: Repository foundation ✅ (local)

Monorepo, FastAPI health endpoint, Next.js landing page, shared agent instructions and handoff docs. Docker Compose PostgreSQL 18 + pgvector is running and verified. The CI workflow exists but is deferred (see `docs/STATUS.md`).
**Accepted when:** `pnpm run check` passes locally and a fresh agent session can resume from the docs alone.

## M1: Product specification and evaluation plan (next)

Write the detailed requirements: users and roles, invoice, PO and goods-receipt data model, exception taxonomy, matching rules and tolerances, approval policy, audit requirements. Turn `docs/EVALUATION.md` into a concrete plan: dataset sources and licences, ground-truth procedure, metrics and target thresholds.
**Accepted when:** the user approves both documents. No product code is written in this milestone.

## M2: Data model and deterministic core

SQLAlchemy 2 + Alembic + psycopg, the first migrations, a synthetic data generator (seeded), and deterministic validation and three-way matching with exhaustive unit tests (`Decimal`, tolerances, duplicates).
**Accepted when:** matching is fully tested against hand-authored cases, migrations apply cleanly on an empty DB, and DB integration tests pass against the local PostgreSQL. Integration tests skip cleanly when no database is configured, so CI can be enabled later.

## M3: Extraction and baseline evaluation

An OCR/rule-based baseline plus multimodal extraction behind a provider interface with a mocked provider for tests. An extraction evaluation harness measuring field-level and line-item accuracy.

## M4: Retrieval

Document ingestion, BM25 vs semantic vs hybrid retrieval (pgvector), optional reranking experiments, and a retrieval evaluation (recall@k, MRR or nDCG).

## M5: Investigation agent and human approval

A fixed investigation workflow as the baseline, then an agentic investigation with read-only tools and cited evidence. Backend-enforced approval with idempotency and an audit log. Evaluated against the baseline and against adversarial and prompt-injection scenarios.

## M6: Application UI and operational metrics

Exception queue, investigation view and approval UI. Latency (P50/P95), throughput, error-rate and cost reporting.
