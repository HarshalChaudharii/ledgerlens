# ADR-0012: Demo application: workspaces, jobs, offline-first AI and generated API contracts

- Status: Accepted (M7 plan, 2026-12-20). Not yet implemented.
- Date: 2026-12-20

## Context

M7 (ROADMAP) turns the M2–M5 pipeline into a demo: upload or pick an invoice, extract and validate it, match it, investigate its exceptions with cited evidence, and record a simulated review (PRODUCT-SPEC §9). The full plan is in [M7-PLAN.md](../M7-PLAN.md).

Three facts shape it:
- **Colliding worlds:** each frozen development scenario comes with its own world of suppliers, POs, receipts and contracts, and their identifiers collide across scenarios (the same PO number appears in several).
- **Slow AI steps:** OCR and model calls take seconds. Investigation C has a p95 near 8 s on the held-out set.
- **Cost:** a live model call costs money, and normal use, tests and CI must never call a paid API.

## Decision

- **Scoped workspaces** (the user's choice):
  - loading a demo case creates a `workspace`;
  - `workspace_id` is added to `supplier`, `purchase_order`, `goods_receipt`, `invoice` and `contract_version`, and the uniqueness constraints become per-workspace;
  - `load_world` and the `Retriever` filter by workspace.

  Matching and investigation logic are otherwise unchanged. The 50 matching scenarios must still round-trip through PostgreSQL with identical results.
- **Development data only:** the case catalogue holds `dev-matching-v2` (with its `dev-extraction-v1` PDFs) and `dev-investigation-v1`.
  - The held-out and preliminary sets are never loaded.
  - Only runtime files are read; answer keys are never loaded.
- **In-process jobs:** extractions and investigations are `job` rows, run with FastAPI `BackgroundTasks` and polled by the client. There is no broker, worker or queue service.
  - A duplicate submission returns 409.
  - Jobs that were running at startup are marked `interrupted` and never resumed.
  - No paid call is retried automatically.
- **Offline by default** (the user's choice). Three modes:
  - **rules:** rules-v2 extraction and configuration A, at no cost;
  - **recorded:** the committed M2 Luna extraction predictions, and the dev-v4 B and C proposals, re-validated by the current validator and labelled as recorded;
  - **live:** used only when the server is armed (`LEDGERLENS_LIVE_AI=armed` plus a budget), the request carries an explicit confirmation from the UI, and the remaining budget covers the reservation.
- **Contract first:**
  - the FastAPI OpenAPI schema is exported without a server and committed;
  - `openapi-typescript` generates the frontend types, and `openapi-fetch` and TanStack Query consume them;
  - `pnpm run api:check` fails when the schema and the client drift, and is part of `pnpm run check`.
- **Money on the wire:** amounts and quantities are decimal strings. Errors are RFC 9457 problem details with stable codes.
- **Reviews:** append-only, with provenance (decision, closed-set override label, reason, free-text reviewer, timestamp) and no side effects on the invoice. There is no authentication (ADR-0004).
- **Storage:** uploaded PDFs go to local disk, content-addressed, with type, size and page checks, and are served by id only.

## Consequences

- **Schema change:** the workspace migration touches every domain table, and the existing PostgreSQL tests must create a workspace. That cost is accepted in exchange for correct isolation and a multi-invoice history.
- **One process:** in-process jobs are lost on restart; by design, they are reported as `interrupted`. The demo runs as a single process.
- **Recorded mode is not a new measurement:** it shows historical model output and is labelled as such. Benchmark results stay in `evaluations/` and are frozen.
- **New dependencies:** `python-multipart` on the backend. On the frontend, `openapi-typescript`, `openapi-fetch`, `@tanstack/react-query`, the shadcn/ui primitives with `radix-ui`, `class-variance-authority`, `clsx` and `tailwind-merge`, `lucide-react` and `pdfjs-dist`. Each is added in the phase that first needs it, and recorded in TECH-STACK.
