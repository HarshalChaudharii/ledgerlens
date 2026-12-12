# Project

## Purpose

LedgerLens is an internal **accounts payable (AP) intelligence and exception resolution** platform. It helps AP staff process supplier invoices and resolve the exceptions that block payment, combining deterministic financial controls with AI-assisted extraction and investigation.

It is also an engineering showcase for applied AI: multimodal extraction, advanced retrieval (RAG), agentic investigation, full-stack engineering and **reproducible evaluation**. Showcase value must come from correctness and evidence, not from a list of technologies.

## Intended capabilities

1. **Extraction**: structured header fields and line items from invoice documents using multimodal models, with an OCR/rule-based baseline.
2. **Validation and three-way matching**: deterministic checks of invoice against purchase order and goods receipt, including tolerances, duplicates, tax and totals.
3. **Discrepancy detection**: typed, explainable exceptions.
4. **Evidence retrieval**: supplier contracts, procurement policies and related records, using hybrid search.
5. **Agentic investigation**: an AI agent investigates complex exceptions using read-only tools and produces an **evidence-backed recommendation** with citations.
6. **Human approval**: every sensitive financial action requires explicit human approval, enforced server-side, idempotent and audited.
7. **Measurement**: AI quality, latency, throughput, error rates, cost and security (for example prompt-injection resistance).

## Scope

- ERP, procurement and financial records are **simulated** (synthetic or public data). No real banking, payment or ERP integration.
- Single organisation and internal users. Multi-tenancy is a non-goal unless the roadmap adds it.

## Non-goals

- Executing real payments or connecting to banks.
- Letting an LLM make the final decision on amounts, matches, approvals or permissions.
- Microservices, Kubernetes, or production-scale infrastructure.
- Claims of business savings or production readiness that are not backed by reproducible evaluation.

## Status of this document

Detailed product requirements are **not yet finalised**. They will be written (as `docs/requirements/` or an expanded version of this file) before feature work begins. See `docs/ROADMAP.md` milestone M1.
