# ADR-0004: Recalibrate scope around applied-AI objectives

- Status: Accepted
- Date: 2026-12-12

## Context

LedgerLens's primary purpose is a measurable applied-AI / AI-engineering portfolio project. The author already has production experience with financial transactions, concurrency, idempotency, authentication, RBAC and payments. The earlier plan (M1 drafts, the old roadmap) spent significant effort on those areas: three roles with segregation of duties, backend-enforced approvals with idempotency keys, supplier bank-detail changes, eight exception types, and the data model before any AI work.

## Decision

- Effort goes to the AI differentiators: multimodal extraction, deterministic validation, hybrid retrieval (BM25 + embeddings + RRF), a bounded tool-using agent, evidence grounding and abstention, AI security, and reproducible evaluation of accuracy, latency and cost.
- **M1 scope:** a single organisation, INR, generic percentage tax, synthetic records, a minimal domain model, basic three-way matching, **five exception scenarios**, read-only agent tools, simulated human review, and no financial execution.
- **Deferred:** authentication and RBAC, multi-tenancy, ledger and payments, advanced concurrency and idempotency, bank-detail management, approval hierarchies, CRUD, tax compliance, ERP integrations, extra infrastructure.
- **Roadmap reordered:** M2 extraction → M3 minimal domain and matching → M4 retrieval → M5 agent → M6 evaluation consolidation → M7 demo. Every AI component ships with its evaluation.
- **Milestone renumbering:** the database layer that [ADR-0003](0003-defer-database-layer.md) assigned to "M2" now lands in **M3**. ADR-0003's other decisions are unchanged.
- **Kept, not traded away:** `Decimal` arithmetic, input and schema validation, safe tool boundaries, evidence provenance, tests, prompt-injection defences and evaluation rigour.

## Consequences

- PRODUCT-SPEC.md (which replaces PROJECT.md) and EVALUATION.md are the two M1 deliverables.
- Project-wide "sensitive action" rules are reduced to "no financial execution; the agent only recommends". If execution is ever added, the stronger rules return with it.
- Some realism is lost (no real approvals or authentication). That is acceptable for a portfolio, and the deferred list says so explicitly.
