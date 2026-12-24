# 08 · The demo API: contracts, jobs and isolation (M7)

How the M7 demo exposes the M2–M5 pipeline over HTTP without weakening its guarantees ([ADR-0012](../decisions/0012-demo-application.md), [M7-PLAN.md](../M7-PLAN.md)). M7.1 to M7.3 exist end to end: the backend and the frontend screens that consume it.

---

## 1. Contract-first APIs with generated types

**Status:** Implemented (M7.1).

**What:** the OpenAPI schema that FastAPI derives from the route type hints *is* the contract. The frontend never hand-writes request or response types: `openapi-typescript` generates them from the committed schema.

**Why:** a hand-written client drifts from the server silently. A field renamed in Python becomes `undefined` in the browser, at runtime, in front of a user. A generated client turns that drift into a type error at build time.

**How:**
- `pnpm run api:types` exports `app.openapi()` without starting a server. It writes the schema with sorted keys, so the same code always gives the same bytes, then generates `schema.d.ts`.
- `pnpm run api:check` regenerates both files into a temporary directory and fails if either differs from the committed copy. It is part of `pnpm run check`.
- Money is typed as `string` with a pattern on the wire. `Decimal` precision survives JSON, and a client cannot send `10.5` as an amount: the request is a 422 problem, not a rounding.
- Errors are RFC 9457 `application/problem+json` documents with a stable `code`. Clients branch on `code`, never on message text.
- **Client side (M7.1 frontend):** `openapi-fetch` takes the generated `paths` type, so `api.POST("/api/documents/{document_id}/extractions", …)` checks the path, the parameters and the body at compile time with no runtime code generated. One `unwrap()` turns a problem response into an `ApiError` with its `code`.

**Example:** `startExtraction` documents 200, 202 and seven problem statuses. The generated `operations["startExtraction"]` type lists all of them, so the UI must handle `409 job_in_progress` explicitly.

**Node analogy:** `@nestjs/swagger` plus `openapi-typescript`, or tRPC without the shared runtime. The committed schema plays the role of a published API package version.

**Alternatives:** hand-written types (they drift); fetching `/openapi.json` at build time (the build then needs a running server); a GraphQL schema (a larger stack for the same guarantee).

**Limitations:** the contract types the shape, not the meaning. That `cost_basis: "recorded"` means "not charged" is documentation and tests, not types.

**Code:** `backend/src/ledgerlens/api/export_openapi.py`, `api/schemas.py`, `api/problems.py`, `scripts/api-check.mjs`, `frontend/src/lib/api/`.

**Interview questions:**
- Why commit a generated file instead of generating it in CI only?
- Why are amounts strings in the JSON when they are `Decimal` in Python?

**Self-check:** what does `api:check` catch that the backend tests do not? (A backend change whose schema was never re-exported: the backend tests pass, but the frontend would be compiled against a stale contract.)

---

## 2. Background jobs, polling and duplicate-work protection

**Status:** Implemented (M7.1).

**What:** a slow step (OCR, a model call) runs as a `job` row. `POST` returns `202` with the job, and the client polls `GET /jobs/{id}` until it is `succeeded`, `failed` or `interrupted`.

**Why:** an HTTP request should not hang for seconds, and a retry should be a decision, not an accident. A paid call repeated by a double click costs money twice.

**How:**
- **One active job per target**, enforced by a partial unique index (`WHERE status IN ('queued', 'running')`). A second submission gets `409 job_in_progress` with the existing job's id.
- **Deterministic modes run once.** If rules or recorded extraction already succeeded, the earlier job is returned (`200`) and nothing is reprocessed.
- **Paid runs are gated three times:** the server must be armed; the request must carry `confirm_live`; and a second live run of the same document needs `repeat_live`.
- **Budget reservations:** before a live call, its upper-bound cost is reserved on the job row, under a database advisory lock, so two concurrent requests cannot both spend the last of the budget. Afterwards the job is charged the actual cost, nothing if the call was refused before generation, or the whole reservation if the outcome is unknown.
- **No resumption:** at startup, jobs left `queued` or `running` become `interrupted`. A retry is a new request, with `attempt` + 1.
- **A ledger that outlives the data (M7.1 review):** the budget is summed from a `live_charge` table with **no foreign keys**. Deleting a workspace cascades to its jobs, but never to the money they spent. GPT's review found the first version summed the jobs themselves, so deleting a workspace "refunded" its spend.
- **Charge what you know, as soon as you know it:** the actual cost is captured the moment the provider reports usage, so a later failure (field location, storing the result) cannot fall back to a smaller reservation or to zero.

**Client side (M7.1 frontend):** TanStack Query's `refetchInterval` can be a function of the latest data: `useJob` returns `1000` while the job is queued or running and `false` once it is terminal, so polling stops by itself. When the job finishes, the document query is invalidated and the new extraction appears. Mutations are never retried automatically, so a paid request can only be re-sent by a click.

**Example:** with a 0.002 USD budget, a live request whose reservation is 0.003 USD is refused (`409 budget_exhausted`), and the mocked provider records zero calls.

**Node analogy:** BullMQ without Redis. The `job` table is the queue, the partial unique index is a job id with deduplication, and FastAPI `BackgroundTasks` is an in-process worker.

**Alternatives:** Celery or RQ with a broker (needs another service, and a demo runs as one process); WebSockets or server-sent events instead of polling (more moving parts; polling at one second is enough here).

**Limitations:** in-process jobs die with the process, by design reported as `interrupted`. A single process means no horizontal scaling: acceptable for a demo, stated in ADR-0012.

**Code:** `backend/src/ledgerlens/demo/jobs.py`, `db/models.py` (`Job`), `migrations/versions/0006_demo_documents.py`.

**Interview questions:**
- Why is a database constraint needed when the code already checks for an active job?
- Why charge the whole reservation when the outcome of a call is unknown?

**Self-check:** two requests arrive at the same moment for the same document. What stops both from starting a job? (The document row lock serialises them, and the partial unique index refuses the second insert even if the lock were missed.)

**Self-check:** why must the budget ledger have no foreign key to `job`? (A foreign key would either cascade, deleting the charge, or block deleting the workspace. Accounting must survive both.)

---

## 3. Multi-tenant isolation enforced by the database

**Status:** Implemented (M7.1).

**What:** every demo case loads into its own workspace. The same PO numbers, GRN numbers and tax ids exist in many workspaces, and no query, match or row may cross from one to another.

**Why:** filtering in application code alone fails open. One forgotten `WHERE workspace_id = …` lets an invoice in workspace B be flagged as a duplicate of an invoice in workspace A.

**How:**
- **Service level:** `load_world(workspace_id=…)` reads one workspace, and matching only ever sees that world.
- **Database level:** uniques are per workspace (`(workspace_id, po_number, revision)`), and references are composite foreign keys on `(id, workspace_id)`. A purchase order in B that points at a supplier in A is refused by PostgreSQL itself.
- A `SET NULL (invoice_id)` foreign-key action clears only the link column, so a deleted invoice cannot null the composite key's `workspace_id`.

**Example:** in the isolation test, workspaces A and B load the same case. An approved invoice in A makes a re-sent copy a `potential_duplicate` in A, while the same copy in B is not flagged.

**Node analogy:** row-level multi-tenancy with a `tenantId` on every entity, but with the guarantee in the schema rather than in a TypeORM subscriber.

**Alternatives:** one schema or database per workspace (strong isolation, heavy migrations); PostgreSQL row-level security (strong, but it needs per-session tenant settings and roles).

**Shared resources across tenants (M7.1 review):** isolation of rows is not isolation of everything. Identical PDFs in two workspaces share one content-addressed file. Without care, deleting workspace A can remove the bytes while workspace B is still adding the same file in an uncommitted transaction. The fix is an advisory lock per file digest:
- adding a document holds the lock until it commits;
- deleting a workspace removes the file only after its own commit, in a new transaction, under the same lock, and only if no document still uses it.

Every path takes locks in one order (workspace, then its documents or extraction, then the digest lock), so two transactions never wait on each other in opposite order (a deadlock).

**Limitations:** contract versions are not workspace-scoped yet (M7.3), and an id is still global: `GET /documents/7` needs no workspace. There is no authentication (ADR-0004), so a workspace is a boundary for data correctness, not for access control.

**Code:** `backend/src/ledgerlens/db/models.py`, `migrations/versions/0005_workspaces.py`, `matching/repository.py`, `tests/db/test_demo_models.py`, `tests/api/test_demo_api.py`.

**Interview questions:**
- Why is a composite foreign key stronger than an application-level check?
- Is a workspace a security boundary here? Why not?

**Self-check:** why does `match_outcome` need its own `workspace_id` column? (So that its foreign keys to the PO and to the candidate supplier can be composite and refuse a cross-workspace reference.)

---

## 4. Showing a stored decision beside recomputed evidence

**Status:** Implemented (M7.2).

**What:** the invoice comparison shows two kinds of value side by side: the **decision** (which lines are flagged, the route), read from what matching stored at acceptance, and the **evidence** (price difference, 1% limit, received quantities), recomputed exactly for display. A test checks that the two agree.

**Why:** re-running the decision for display looks simpler but is wrong. Matching depends on processing order: "earlier invoices" are those before this one by (date, sequence). If a later-accepted invoice has an earlier date, a re-run would see different history and could disagree with what was recorded, and the screen would contradict the audit trail.

**How:**
- Flags come from the stored `exception` rows; the route from `match_outcome`.
- Display arithmetic reuses the decision code's own constants and rounding (`PRICE_TOLERANCE`, `paise`), never a re-implementation with different rounding.
- One test accepts all 50 scenarios and asserts, per line: displayed check exceeds ⇔ stored flag; displayed received quantities = the evidence detect recorded; unflagged lines bill no more than was received. A coverage guard proves every branch ran.

**Example:** doc-0001, line 1: PO 380.00, invoice 398.69. The screen shows +18.69 against a limit of ±3.8000, in an amber cell, because the stored price exception names line 0, and the displayed check agrees.

**Node analogy:** a read model in CQRS: the write side records the decision; the read side renders it with supporting data, and a contract test keeps them consistent.

**Alternatives:** re-run matching on every view (inconsistent with the record, as above); store the whole comparison at acceptance (exact, but duplicates PO and receipt data that the database already holds).

**Limitations:** the displayed received quantities are as of the workspace's matching date; the screen does not show how a later receipt would change the decision. When the matching date is unknown (rows migrated from before workspaces), the screen shows only the stored evidence, never today's receipts: recomputing from the wrong date would contradict the record.

**Consistency of the read:** the view is assembled from several queries (invoice, outcome, exceptions, PO, receipts). They run in one `REPEATABLE READ` transaction, so they all see the same snapshot even if another request deletes the workspace in between.

**Code:** `backend/src/ledgerlens/api/invoices.py`, `tests/api/test_m72_invoices.py`, `tests/api/test_invoice_price_check.py`, `frontend/src/features/invoices/`.

**Interview questions:**
- Why not recompute the route when the invoice is viewed?
- How do you test that a display and a decision cannot drift apart?

**Self-check:** what would a re-run see differently, and when? (Invoices accepted later but dated earlier become "earlier" invoices: duplicate candidates or billed quantity that the original match never saw.)

## 5. Replaying recorded model output, verified against the recording

**Status:** Implemented (M7.3).

**What:** the demo shows real model behaviour without calling the model. Recorded B and C feed the frozen 2026-12-19 run's model turns back into today's investigation code (tools, validator, budgets), one turn at a time, and check at every step that the replay is still the same conversation. If anything differs, the run fails instead of showing a result.

**Why:** a recording is only evidence if it still reproduces. Showing the stored final labels would hide drift: a changed tool, prompt or validator would silently produce a screen that no longer matches what the code does. Replaying through today's code shows real validator output, and the checks prove that the model would have been asked exactly the same questions.

**How:**
- `RecordedProvider` stands in for the model. For C it returns each recorded tool call in order, then the recorded final output; for B, the one final output. Usage and latency come from the recording.
- Before answering, it hashes the request it was given (`AgentRequest.sha256`: prompt, tools, every message) and compares it with the recorded hash. B's request is checked whole. C's first request is checked; its later ones contain OpenAI call ids the recording did not keep, so C is checked step by step instead: each trace step's actor, tool, arguments, status and returned evidence ids must equal the recording's.
- The recording is identified, not assumed: manifest status, protocol, dataset fingerprint, model and the predictions file's SHA-256 are verified when the server loads it.
- Inputs must be identical too: the case is rebuilt from the database and must match the evaluation's case byte for byte (one finding: PostgreSQL returned tax rates with column scale, `0.1800`, which changed the hash until normalised).

**Example:** inv-002, B: the rebuilt request's hash equals the recorded one, the recorded output proposes `request_po_amendment`, today's validator checks its claims, and the screen shows "the frozen run ended with Request PO amendment: this replay matches it". Edit the case's invoice note and the hash differs: the run fails with `recording_mismatch`.

**Node analogy:** record-and-replay HTTP testing (Polly.js, nock's recorder) in strict mode: a request that does not match the recorded one fails the test instead of falling through.

**Alternatives:** show stored results (no proof they still hold); re-run live (costs money, and the model may answer differently); a replay without request checks (would replay answers to questions that were never asked).

**Limitations:** the recording covers the 15 development cases only, and needs the recording's embedder (bge): the hashing fallback changes the retrieved chunks, so recorded mode is then unavailable. The latency shown is the replay's own, not the original call's.

**Code:** `backend/src/ledgerlens/demo/recorded.py`, `backend/src/ledgerlens/demo/investigations.py`, `tests/api/test_m73_investigations.py` (`test_recorded_runs_replay_the_frozen_labels`, `test_a_replay_that_differs_from_its_recording_fails`).

**Interview questions:**
- How do you know a recorded LLM run still applies to today's code?
- Why is a final-label match not enough?

**Self-check:** why can't C's later request hashes be rebuilt, and what checks them instead? (They contain provider call ids the recording did not store; the trace is compared step by step.)

## 6. Append-only audit records enforced by the database: immutability triggers

**Status:** Implemented (M7.4).

**What:** a human review must never rewrite what it judged. The `recommendation` and `review` tables are append-only: a PostgreSQL trigger refuses every `UPDATE`, whoever sends it. A changed mind is a new review row; the latest row is the current state, and the whole history stays.

**Why:** an audit trail that application code merely promises not to edit is only as strong as every future code path, migration script and console session. A trigger makes the rule hold for all of them, and the tests can prove it with raw SQL.

**How:**
- Migration 0009 defines `ledgerlens_refuse_update()`, which raises `restrict_violation` ("… rows are immutable once written"), and `BEFORE UPDATE … FOR EACH ROW` triggers on both tables. `DELETE` is still allowed, so deleting a workspace cascades.
- The ORM relationships use `passive_deletes=True`: otherwise SQLAlchemy may try to null a child's foreign key (an `UPDATE`) before deleting it, which the trigger refuses.
- Each review stores `reviewed_label`, a snapshot of the label it judged, so the row is meaningful on its own. CHECKs keep it consistent: an override has a label from the closed set (not `abstain`), differs from `reviewed_label`, and has a non-blank reason.
- Tests: four raw `UPDATE`s fail; constraint tests that used to `UPDATE` a recommendation into a bad state now `INSERT` a bad one instead.

**Example:** C recommends `hold_for_credit_note`; Asha overrides it to `request_po_amendment` with a reason, then later accepts. Two rows exist; the screen shows "Accepted" with a history of both, and the recommendation row is byte-for-byte what the investigation stored.

**Node analogy:** an event-sourced log (append events, derive state) with the database, not the service, refusing edits; similar to a Postgres rule set up via a Knex or Prisma raw migration.

**Alternatives:** an `updated_at` and a separate history table written by the app (easy to bypass); revoking `UPDATE` with database roles (stronger, but the demo has a single role); soft-delete flags (still mutable).

**Limitations:** the table owner can still drop the trigger, and `DELETE` is allowed for workspace cleanup; this is tamper-resistance for a demo, not a signed ledger.

**Code:** `backend/migrations/versions/0009_reviews.py`, `backend/src/ledgerlens/api/reviews.py`, `tests/db/test_review_models.py`, `tests/api/test_m74_reviews.py`.

**Interview questions:**
- Where would you enforce "audit records are never edited", and why there?
- How do you model "the current decision" when records are append-only?

**Self-check:** why does the ORM need `passive_deletes=True` once the trigger exists? (Without it, SQLAlchemy may `UPDATE` children's foreign keys before deleting them, and the trigger refuses that.)
