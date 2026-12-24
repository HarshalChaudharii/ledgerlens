# Architecture decision records

Write an ADR when a decision is significant, hard to reverse, or likely to be questioned later. Use the next free number: `NNNN-short-title.md`. Keep each one under a page: Context, Decision, Consequences. Supersede old ADRs instead of editing them.

| ADR | Title | Status |
|---|---|---|
| [0001](0001-monorepo-modular-monolith.md) | Single repository, modular monolith, no monorepo tooling | Accepted |
| [0002](0002-shared-agent-instructions.md) | AGENTS.md as canonical agent instructions; repo-based handoff | Accepted |
| [0003](0003-defer-database-layer.md) | Provision Postgres/pgvector now, defer ORM and migrations | Accepted (milestone renumbered by 0004) |
| [0004](0004-applied-ai-scope.md) | Recalibrate scope around applied-AI objectives | Accepted |
| [0005](0005-tesseract-ocr-baseline.md) | Tesseract 5 (command line) as the OCR engine of the rules baseline | Accepted |
| [0006](0006-fatura-header-only-contract.md) | A separate, nullable, header-only extraction contract for the FATURA benchmark | Accepted (not implemented yet) |
| [0007](0007-self-contained-dataset-rendering.md) | Self-contained rendering for synthetic datasets; v1 stays frozen with a reference-environment check | Accepted |
| [0008](0008-persistence-and-database-tests.md) | Persistence layer (SQLAlchemy 2, Alembic, psycopg 3) and isolated database tests | Accepted |
| [0009](0009-hybrid-retrieval-local-embeddings.md) | Hybrid retrieval with a pinned local embedding model, in-process BM25 and pgvector | Accepted |
| [0010](0010-bounded-investigation.md) | Bounded investigation: scoped read-only tools, a structural validator, configurations A/B/C | Accepted (M5 accepted 2026-12-19) |
| [0011](0011-repeated-run-benchmark.md) | Repeated-run held-out benchmark under one combined budget | Accepted (pre-registered, not run) |
| [0012](0012-demo-application.md) | Demo application: workspaces, jobs, offline-first AI, generated API contracts | Accepted (M7 plan, not implemented) |
