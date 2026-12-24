# ADR-0012: Demo application: workspaces, jobs, offline-first AI and generated API contracts

- Status: Accepted (M7 plan, 2026-12-20). M7.1 backend implemented (2026-12-20): workspaces, documents, jobs, the three extraction modes, problem details and the generated contract. Contract scoping, investigations and reviews followed in M7.3 and M7.4 (2026-12-21).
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

## Implementation notes (M7.1 backend, 2026-12-20)

- **Database-level isolation:** besides per-workspace uniques, references between workspace rows are composite foreign keys on `(id, workspace_id)` (PO to supplier, invoice to supplier, match outcome to invoice, PO and candidate supplier, and the demo tables to documents and invoices), so PostgreSQL itself refuses a cross-workspace reference. `match_outcome` carries `workspace_id` for that reason.
- **Contract versions are not workspace-scoped yet.** Only investigations need them, and the frozen retrieval and investigation evaluations index contracts into their own throwaway databases; scoping them (and the `Retriever`) moves to M7.3 with the investigation endpoints, so no evaluation code changes in M7.1.
- **Duplicate work:** a partial unique index allows one active job per target; a deterministic mode that already succeeded returns its job instead of running again; a second live run of the same document needs `repeat_live`.
- **Recorded extraction is proved, not assumed:** the run manifest must name the `dev-extraction-v1` fingerprint and today's prompt and schema hashes, and the request hash recomputed from the stored PDF must equal the recorded one (it does for all 50).
- **Live budget:** reservations (the provider's upper-bound estimate at exact cost) and charges are summed over all live jobs under an advisory lock; an unknown outcome is charged its whole reservation.
  - *Revised by the M7.1 review (migration 0007):* the budget is a separate `live_charge` ledger with no foreign keys, so deleting a workspace never gives money back; a server restart settles open reservations as charged. Known usage is charged as soon as the provider reports it, even if a later step fails, and in full if it exceeds the reservation (logged; the exhausted budget then refuses every request). `GET /documents/{id}/live-estimate` gives the confirmation dialog a local, unpaid estimate; the demo client's timeout is 60 s.
- **Integrity (M7.1 review, 0007):** an extraction's job must be the job that produced it (same workspace, document and mode), and a job's `result_id` can only name its own extraction: both are composite foreign keys.
- **Concurrency (M7.1 review):** one lock order everywhere (workspace, then documents or extraction, then a stored file's digest lock). Adding a document holds its file's digest lock until commit, and deleting a workspace removes a shared file only after its own commit, under the same lock, if nothing uses it. Every pypdfium2 call in the demo holds one process-wide lock (PDFium is not thread-safe); the upload handler is synchronous, so that work runs on the threadpool. Request bodies are bounded while they stream, before multipart parsing.
- **Read-only legacy workspace:** the workspace migration 0005 creates for pre-existing rows can be neither changed nor deleted (`409 workspace_read_only`).
- **Dependencies:** `python-multipart` (backend) and `openapi-typescript` (frontend, dev). `fpdf2` and `PyYAML` move from the `eval` group to the runtime dependencies, because the API now uses the scenario loader and the PDF renderer.

### M7.1 follow-up on extraction jobs

- Job submission takes a shared lock on the workspace before locking the document. Deletion uses the same order. The foreign key check on job insertion can then finish without waiting on a concurrent deletion.
- The estimate is approximate. If a settled charge exceeds its reservation, even below the overall cap, the demo refuses new live submissions. The ledger preserves the actual charge and the API reports zero available to spend. Deleting a workspace, raising the cap and restarting the server leave this stop in force. Review the estimator before considering a separate recovery policy. Already submitted jobs can still finish. Offline modes remain available.

## Implementation notes (M7.1 frontend, 2026-12-20)

- **Contract use:** one `openapi-fetch` client typed by the generated `paths`, and thin TanStack Query hooks. A problem response becomes an error carrying its `code`; queries never retry a 4xx and mutations never retry, so nothing paid can be re-sent without a click.
- **Live AI:** the UI never sends a live request (`confirm_live` is always `false`); Live is shown disabled.
- **Dependencies:** as planned, except that shadcn's `cn` package replaces `clsx` and `tailwind-merge` (the current shadcn CLI generates it), and `tw-animate-css` (dev) supplies the component animations.
- **Untrusted text:** extracted values and notes are rendered as React text, never as HTML.

## Implementation notes (M7.2, 2026-12-20)

- **Read-only views of stored decisions.** Invoice detail and comparison never re-run matching: the route, the status and the exceptions are those `match_and_save` stored. The comparison's per-line differences are display arithmetic (exact `Decimal`, the matching module's constants), and a check:db test proves on all 50 dev-matching-v2 scenarios that they agree with the stored flags.
- **Typed evidence in the contract:** exception evidence is served through per-scenario models, a union discriminated by `scenario`, instead of free JSON.
- **Case history** (the case's own earlier invoices) is listed with its disposition and no route; its comparison is `409 not_matched`.
- **Review corrections (M7.2):** invoice views read in one `REPEATABLE READ` snapshot; invoices from before workspaces are `origin: "legacy"`, and without a matching date their comparison shows stored evidence only, never today's receipts.

## Implementation notes (M7.3, 2026-12-20)

- **Runs per invoice and configuration:** one run investigates all of an invoice's exceptions in §6.2 order, so a rejected duplicate supersedes the rest as in the evaluation. The `investigation_run` row is its own job (one active per invoice and configuration).
- **Evidence stored with the recommendation:** a citation resolves against the records the investigation was shown, never against today's rows.
- **Workspace contracts (migration 0008):** an investigation case's contract versions are copied into its workspace and retrieval is scoped to it; the global evaluation corpus is unchanged.
- **Recorded is verified, not trusted:** recorded B and C replay the frozen 2026-12-19 dev-v4 run through today's tools and validator; request hashes (B all, C the first) and C's trace must match the recording, or the run fails with `recording_mismatch`. Recorded mode needs the recording's embedder (bge).
- **Live investigation:** gated like live extraction (armed, confirmed, budgeted, charged to `live_charge`), tested with a mock provider only; the UI never starts one.

## Implementation notes (M7.4, 2026-12-21)

- **Append-only audit:** a database trigger (migration 0009) refuses every `UPDATE` of `recommendation` and `review`, so a human decision can never rewrite the recommendation, evidence or validator outcome it judged. Corrections are new reviews; the latest is current.
- **Separately auditable:** each review row records the decision, the label it judged (`reviewed_label`), the override label and reason, the reviewer's free-text name and the time.
- **No side effects:** reviews change nothing else (invoice, route, outcome, exceptions, runs, charges); there are no approvals or users (ADR-0004).

### M7.4 review follow-up

A queue link identifies the exact successful run the reviewer selected. A later attempt can fail or produce a different recommendation. Opening that link must preserve the original review target.

Migration `0010` supplements the update guards with deletion guards and a foreign key from the review's recommendation ID and judged label to the corresponding recommendation. This preserves the review history for the lifetime of the workspace. Workspace deletion remains the intentional reset.

## Implementation notes (M7.5, 2026-12-21)

- **Seed and test the journey through the public API:** `pnpm run demo:seed` uses the same HTTP routes as the screens, offline modes only; `check:db` runs the same seed through the test client and follows the visitor's path end to end.
- **No browser-automation dependency:** the smoke test drives a locally installed Chrome over the DevTools Protocol. It is a manual pre-handoff check, not part of `pnpm run check`.
