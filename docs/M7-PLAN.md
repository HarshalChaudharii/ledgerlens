# M7 plan: the LedgerLens demo application

Approved by the user on 2026-12-20. This is the plan and API design; each phase is reviewed before the next starts. Decisions are recorded in [ADR-0012](decisions/0012-demo-application.md).

## Context

M2–M6 built and measured the core: extraction, deterministic validation and matching, retrieval, and the bounded investigation agent.

**What is missing:** none of it is visible. ROADMAP M7 asks for a demo where a person can:
- pick or upload an invoice;
- see the extracted fields, the validation and the exceptions;
- open the investigation trace with its cited evidence;
- accept or override a recommendation (simulated review, PRODUCT-SPEC §9).

The demo is for recruiters, engineering managers and business users, so it must look like a real enterprise finance tool and must never overstate what was measured.

**How it will be built:**
- **Approach:** backend-first, contract-first, one feature at a time. FastAPI's OpenAPI schema is the contract, and typed clients are generated from it.
- **Decisions you made:**
  - **Scoped workspaces:** each demo case is loaded into its own workspace, so history can show many invoices.
  - **Offline by default:** live gpt-6-luna is possible only when the server is armed and the user confirms each run.

**Status:** plan approved; the M7.1 backend is implemented (see the last section); the M7.1 frontend is next. No dependency is installed before the phase that needs it.

**Frozen:**
- all datasets, protocols, results and thresholds;
- the M6 human review stays pending.

**Never in the demo:** the held-out and preliminary sets. Only development data (`dev`) is loaded.

## 1. User journey

```
Case library ─► Workspace ─► Upload or use sample PDF ─► Extraction playground
   (pick a dev                                             (PDF | fields, validation,
    scenario)                                               edit & re-validate)
                                                                  │ Accept
                                                                  ▼
Invoice history ◄─────────────── Invoice detail: three-way match, exceptions
                                                                  │ Investigate (A / B / C)
                                                                  ▼
                      Investigation: recommendation, cited evidence, tool trace
                                                                  │
                                                                  ▼
                      Review: accept / override with label + reason ─► Review queue
```

1. **Pick a scenario** from the case library, which holds development cases only:
   - the 50 `dev-matching-v2` scenarios, each with its `dev-extraction-v1` PDF;
   - the 15 `dev-investigation-v1` cases, whose PDFs are rendered with the existing `synthetic/render.render_pdf`.

   Loading a case creates a workspace holding that case's suppliers, POs, receipts, contracts and earlier invoices. Its answer key is never loaded.
2. **Add the invoice:** use the case's sample PDF or upload your own. Extraction runs as a job: rules-v2 offline, a recorded run, or a live run.
3. **Playground:** the PDF and the extracted fields sit side by side, and clicking a field highlights where it was found.
   - The §5 arithmetic validation is shown issue by issue.
   - Editing a field re-validates instantly, offline. Edited fields stay marked.
4. **Accept:** the invoice is stored and matched (`ingest_and_match`) and routed:
   - `clear`;
   - `exceptions`;
   - `needs_manual_review`, for an invalid invoice, which is never investigated.
5. **Invoice detail:** the three-way comparison (invoice, PO, receipt) per line, with the deltas highlighted, and the list of detected exceptions.
6. **Investigate an exception** with A (rules), B (fixed RAG) or C (agent). The result is:
   - a recommendation, or an abstention;
   - claims with validator status, each citation opening its evidence record;
   - the deterministic impact amounts;
   - an expandable tool trace, with cost and latency.
7. **Review:** accept, or override with a label from the closed set and a reason, with the reviewer's name as free text. The review is recorded with provenance and has **no side effects**, as §9 requires.

## 2. Screens, navigation and wireframes

**Navigation:**
- **Sidebar:** a narrow left rail with icon and label: **Cases**, **Invoices**, **Review**, **About**.
- **Top bar:** the workspace switcher, the AI mode badge (`Offline`, or `Live armed · $x left`) and the backend status.
- **URLs:** every screen has its own URL, so it can be linked and shared.

| Route | Screen |
|---|---|
| `/` | Redirects to `/cases` |
| `/cases` | Case library and loaded workspaces |
| `/w/[ws]/invoices` | Invoice history for the workspace |
| `/w/[ws]/documents/[doc]` | Upload result and extraction playground |
| `/w/[ws]/invoices/[inv]` | Invoice detail: Document, Matching, Exceptions |
| `/w/[ws]/exceptions/[ex]` | Investigation and review |
| `/w/[ws]/review` | Review queue |
| `/about` | How it works, and the frozen M6 result stated as measured and provisional (M7.5) |

**Case library:**
```
┌ Cases ───────────────────────────────────────────────────────────────┐
│ [Search…]  Scenario: [All ▾]  Source: [matching | investigation]      │
├──────────┬──────────────────────────────┬────────────┬──────────┬────┤
│ Case     │ Exercise                     │ Scenario   │ Recorded │    │
│ inv-001  │ Contract amendment, hard hat │ price      │ A B C    │Load│
│ doc-0007 │ Duplicate, same number       │ duplicate  │ A        │Load│
└──────────┴──────────────────────────────┴────────────┴──────────┴────┘
 Loaded workspaces: inv-001 (3 invoices) · doc-0007 (1)        [Open]
```

**Extraction playground:** the split screen.
```
┌ IV-2207 · Acme Industrial ─ [Rules v2 ▾] [Re-run] ─────── [Accept ▸] ┐
│ ┌ PDF (pdf.js) ──────────────┐ ┌ Extracted fields ──────────────────┐ │
│ │ page 1/1  − 100% +         │ │ Header                              │ │
│ │  ┌─────────────┐           │ │ Invoice no.  IV-2207       ◉ p1     │ │
│ │  │ highlighted │ ◄─────────┼─┤ PO ref       PO-1042       ◉ p1     │ │
│ │  └─────────────┘           │ │ Date         2026-03-14             │ │
│ │                            │ │ Lines (2)  code  qty  price   net    │ │
│ │                            │ │   HH-01   10   315.00  3,150.00  ⚠  │ │
│ └────────────────────────────┘ │ Validation  ✕ 1 issue               │ │
│                                │  line 1 net ≠ qty × price (Δ 0.50)  │ │
│                                └─────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────┘
```

**Invoice history:** a dense table with filters for route and scenario.
```
Invoice   Supplier        PO       Total       Route          Exceptions  Review
IV-2207   Acme Industr.   PO-1042  12,390.00   ● exceptions   price ×1    pending
IV-2190   Bolt & Co       PO-1031   4,012.00   ● clear        —           —
```

**Invoice detail, Matching tab:** the three-way table.
```
Line  Item   Invoice qty × price   PO qty × price       Received (net)  Flags
1     HH-01  10 × 315.00           10 × 298.00 Δ+17.00   10              price
2     GL-02  20 × 45.00            20 × 45.00            12 (−8 rej.)    quantity
Exceptions: [price_discrepancy EX-12 ▸ Investigate]  [quantity EX-13 ▸]
```

**Investigation and review:** the screen most likely to impress. Evidence is on the right, and the trace expands.
```
┌ EX-12 · price discrepancy · IV-2207 ─────── Config: [A][B][C] Mode: Recorded ┐
│ Recommendation  HOLD FOR CREDIT NOTE   validator ✓   impact gross 4,012.00     │
│ Rationale  "HH-01 invoiced at 315.00; contract A2 sets 298.00 …"              │
│ Claims                                   │ Evidence                            │
│  ✓ invoice_unit_price 315.00 [invoice:L1]│  po:PO-1042#line:1                  │
│  ✓ po_unit_price 298.00 [po:PO-1042#L1] ─┼► item HH-01 qty 10 price 298.00     │
│  ✓ contract_price 298.00 [contract:A2]   │  revision 2 · ordered 2026-03-10    │
│ ▸ Trace (7 steps · 6.1 s · $0.0014 · 12.4k tokens)                             │
│    1 get_exception        0.02 s  ok                                            │
│    2 search_contracts     0.30 s  ok  3 hits ▸                                  │
│ ┌ Review ──────────────────────────────────────────────────────────────┐     │
│ │ ( ) Accept  (•) Override → [request_po_amendment ▾]  Reason [_______] │     │
│ │ Reviewer [__________]                                     [Record]     │     │
│ └──────────────────────────────────────────────────────────────────────┘     │
└──────────────────────────────────────────────────────────────────────────────┘
```
- Comparing A, B and C side by side reuses the same panels in columns.
- An abstention shows its reason and whether the validator supports it.
- When the validator downgrades a recommendation, both the raw label and the final label are shown.

**Review queue:** pending recommendations first, then reviewed ones with their decision, reviewer and time.

**States, defined for every screen:**
- skeletons that keep the final layout;
- job progress, for example "Extracting · rules v2 · 2 s";
- empty states that say what to do next, such as "No invoices yet: add the sample PDF";
- error panels built from the problem response, with a Retry action that only re-submits on an explicit click.

## 3. REST API (all under `/api`, JSON, documented in Swagger at `/docs`)

**Conventions:**
- **Money:** amounts and quantities are **decimal strings** (`"315.00"`), never floats, matching the backend `Decimal`.
- **Identifiers:** integers.
- **Evidence ids:** the existing strings, for example `po:PO-1042#line:1`.
- **Errors:** RFC 9457 `application/problem+json` with a stable `code`.
- **Contract shape:** every route declares `response_model` and a readable `operation_id`, so the generated client has clean names.

| Phase | Method and path | Screen | Reuses |
|---|---|---|---|
| all | `GET /meta` | Top bar | versions, live armed, live budget left |
| 7.1 | `GET /demo-cases` | Cases | dataset manifests (runtime files only) |
| 7.1 | `POST /workspaces` `{demo_case_id}` | Cases | `synthetic.scenarios.load_world_file` and the repository `persist` (promoted from tests) |
| 7.1 | `GET /workspaces`, `GET /workspaces/{ws}`, `DELETE /workspaces/{ws}` | Cases, top bar | — |
| 7.1 | `POST /workspaces/{ws}/documents` (multipart PDF) | Upload | new storage |
| 7.1 | `POST /workspaces/{ws}/documents/sample` | Upload | dataset PDF, or `render_pdf` |
| 7.1 | `GET /documents/{doc}`, `GET /documents/{doc}/file` | Playground | — |
| 7.1 | `POST /documents/{doc}/extractions` `{mode}` returns a job | Playground | `rules_v2.extract_invoice`, `ReplayProvider`, `OpenAIProvider` |
| 7.1 | `GET /jobs/{job}` | All slow actions | — |
| 7.1 | `GET /extractions/{ext}` | Playground | `validation.validate_raw` |
| 7.1 | `POST /validate` `{invoice}` (stateless) | Playground editing | `validate_raw`, `recompute` |
| 7.1 | `POST /extractions/{ext}/accept` `{invoice?}` | Playground | `repository.ingest_and_match` |
| 7.2 | `GET /workspaces/{ws}/invoices?route=&scenario=&cursor=` | History | — |
| 7.2 | `GET /invoices/{inv}` | Invoice detail | `invoice_content`, `MatchOutcome`, `ExceptionRecord` |
| 7.2 | `GET /invoices/{inv}/comparison` | Matching tab | `load_world`, `detect` findings |
| 7.3 | `POST /exceptions/{ex}/investigations` `{config, mode, confirm_live?}` returns a job | Investigation | `runner.investigate_case`, `Toolbox`, `Retriever`, `validator.validate` |
| 7.3 | `GET /exceptions/{ex}/investigations` | Investigation (A/B/C compare) | — |
| 7.3 | `GET /investigations/{inv_run}` | Investigation | `Recommendation`, `TraceEntry` |
| 7.3 | `GET /workspaces/{ws}/evidence/{evidence_id}` | Citation popover | the same record resolution as the validator |
| 7.4 | `POST /recommendations/{rec}/reviews`, `GET /recommendations/{rec}/reviews` | Review panel | — |
| 7.4 | `GET /workspaces/{ws}/review-queue?state=pending` | Review queue | — |

### Example payloads

**`GET /demo-cases` (one item):**
```json
{"id": "dev-investigation-v1/inv-001", "source": "investigation", "title": "Contract amendment, hard hat",
 "scenarios": ["price_discrepancy"], "sample_document": "rendered", "recorded_modes": ["A", "B", "C"]}
```

**`POST /workspaces`, returning 201:**
```json
{"id": 7, "demo_case_id": "dev-investigation-v1/inv-001", "created_at": "2026-12-20T10:02:11Z",
 "counts": {"suppliers": 2, "purchase_orders": 1, "goods_receipts": 1, "contract_versions": 3, "invoices": 0}}
```

**`POST /documents/{doc}/extractions` `{"mode": "rules"}`, returning 202 with a job:**
```json
{"id": 31, "kind": "extraction", "status": "queued", "mode": "rules", "target_id": 12,
 "created_at": "2026-12-20T10:03:00Z", "started_at": null, "finished_at": null,
 "result_id": null, "error": null, "cost_usd": "0", "attempt": 1}
```
- **`status`:** `queued`, `running`, `succeeded`, `failed` or `interrupted`.
- **`mode`:** `rules`, `recorded` or `live`.

**`GET /extractions/{ext}`:**
```json
{"id": 9, "document_id": 12, "mode": "rules", "extractor": "rules-v2", "text_source": "text_layer",
 "invoice": {"invoice_number": "IV-2207", "po_ref": "PO-1042", "invoice_date": "2026-03-14",
   "subtotal": "3400.00", "tax_total": "612.00", "total": "4012.00",
   "lines": [{"item_code": "HH-01", "qty": "10", "unit_price": "315.00", "tax_rate": "0.18",
              "line_net": "3150.00", "line_tax": "567.00"}]},
 "locations": {"invoice_number": [{"page": 1, "bbox": [412.1, 96.0, 470.3, 108.2]}],
               "lines[0].unit_price": [{"page": 1, "bbox": [388.0, 301.5, 420.9, 312.0]}]},
 "validation": {"status": "invalid", "issues": [{"code": "line_net_mismatch", "path": "lines[0].line_net",
   "expected": "3150.50", "actual": "3150.00", "message": "Line net differs from qty × price by 0.50"}]},
 "usage": {"input_tokens": 0, "output_tokens": 0, "cost_usd": "0"}}
```

**`GET /invoices/{inv}/comparison` (one row):**
```json
{"rows": [{"line": 1, "item_code": "HH-01",
  "invoice": {"qty": "10", "unit_price": "315.00", "line_net": "3150.00"},
  "po": {"evidence_id": "po:PO-1042#line:1", "qty": "10", "unit_price": "298.00"},
  "received": {"evidence_id": "grn:GRN-501#line:1", "qty_received": "10", "qty_rejected": "0"},
  "deltas": {"unit_price": "17.00", "qty": "0"}, "flags": ["price_discrepancy"]}],
 "route": "exceptions", "status": "matched", "exceptions": [{"id": 12, "scenario": "price_discrepancy"}]}
```

**`GET /investigations/{run}`:**
```json
{"id": 4, "exception_id": 12, "config": "C", "mode": "recorded", "protocol": "m5-v4",
 "versions": {"prompt": "investigate-v4", "validator": "validator-v4", "rules": "rules-v2"},
 "recommendation": {"id": 4, "raw_label": "hold_for_credit_note", "final_label": "hold_for_credit_note",
   "abstained": false, "abstain_reason": null, "override": false, "rationale": "HH-01 invoiced at 315.00 …",
   "claims": [{"field": "po_unit_price", "item_code": "HH-01", "value": "298.00",
               "evidence_id": "po:PO-1042#line:1", "exists": true, "structural": true, "failures": []}],
   "impact": {"net_difference": "170.00", "tax_difference": "30.60", "gross_difference": "200.60"},
   "validator_failures": []},
 "trace": [{"step": 1, "tool": "get_exception", "arguments": {"exception_id": "EX-12"}, "status": "ok",
            "duration_s": 0.02, "evidence_ids": ["exception:EX-12"]}],
 "usage": {"model_calls": 5, "input_tokens": 12100, "output_tokens": 410, "cost_usd": "0.0014"},
 "latency_s": 6.1, "recorded_from": "evaluations/results/2026-12-19-m5-investigation-live-luna-dev-v4"}
```

**`POST /recommendations/{rec}/reviews`:**
```json
{"decision": "override", "override_label": "request_po_amendment",
 "reason": "Contract A2 was signed after the PO; buyer to amend.", "reviewer_name": "Harshal"}
```
It returns 201 with `{id, recommendation_id, decision, override_label, reason, reviewer_name, created_at}`.
- **Validation:** `override_label` comes from the closed label set and is required with `override`, as is `reason`.
- **History:** reviews are append-only, and the latest one is shown as the current state.

**Error example (403):**
```json
{"type": "https://ledgerlens.local/problems/live-disabled", "title": "Live AI is not armed",
 "status": 403, "code": "live_disabled", "detail": "Start the server with LEDGERLENS_LIVE_AI=armed and a budget."}
```

**Other error codes:** `not_found`, `validation_failed`, `unsupported_media`, `file_too_large`, `job_in_progress` (409), `not_investigable` (a manual-review invoice), `recording_unavailable`, `live_confirmation_required`, `budget_exhausted`, `provider_error`.

## 4. Database changes (Alembic `0005`, `0006`; demo data only, the existing tables stay compatible)

- **`0005_workspaces`:**
  - a new `workspace` table (`id`, `demo_case_id`, `created_at`);
  - `workspace_id` (NOT NULL, FK, `ON DELETE CASCADE`) added to `supplier`, `purchase_order`, `goods_receipt`, `invoice` and `contract_version`. The child tables inherit scope through their parent.
  - Global uniques become per-workspace: `supplier.tax_id`, `(po_number, revision)`, `grn_number`, `invoice.source_document_id`, `invoice.ingest_seq`.
  - `load_world` and `Retriever` take a `workspace_id` filter.
  - The development database has 0 rows, so nothing needs backfilling.
  - The `check:db` tests are updated to create a workspace. Their matching results must stay byte-identical (the 50 scenarios round-trip).
- **`0006_demo_app`:**
  - **`document`:** `id`, `workspace_id`, `sha256`, `filename`, `media_type`, `size_bytes`, `pages`, `origin` (`upload`, `sample` or `rendered`), `created_at`.
  - **`job`:** `id`, `kind`, `target_id`, `mode`, `status`, `attempt`, `error_code`, `error_detail`, `cost_usd` (Decimal), `created_at`, `started_at`, `finished_at`, `result_id`.
  - **`extraction`:** `id`, `document_id`, `mode`, `extractor`, `prompt_version`, `text_source`, `raw_output` (JSONB), `invoice` (JSONB), `locations` (JSONB), `validation` (JSONB), tokens, `cost_usd`, `invoice_id` (set on accept), `edited_fields` (JSONB).
  - **`investigation_run`:** `id`, `exception_id`, `config`, `mode`, `protocol`, `versions` (JSONB), `trace` (JSONB), usage, `latency_s`, `recorded_from`.
  - **`recommendation`:** `id`, `run_id`, `raw_proposal` (JSONB, stored **before** validation, §7), `raw_label`, `final_label`, `abstained`, `abstain_reason`, `override`, `claims` (JSONB with validator results), `impact` (JSONB of decimal strings), `validator_failures`.
  - **`review`:** `id`, `recommendation_id`, `decision` CHECK (`accept`, `override`), `override_label` CHECK (closed set), `reason`, `reviewer_name`, `created_at`. CHECK: `override` requires a label and a reason.
- **Deliberately absent:** users, roles and approval states. A review never changes `invoice.disposition` (§9: no side effects).

## 5. Reuse of M2–M5 (no forks of core logic)

| Need | Existing code |
|---|---|
| Text-layer or OCR extraction | `extraction/rules_v2.extract_invoice`, `document_text`, `extraction/ocr.Tesseract` (OCR only if Tesseract is installed; otherwise the response says "text layer required") |
| Recorded or live extraction | `evaluation/providers.ReplayProvider` (keyed by sha256; M2 Luna predictions for the `dev-extraction-v1` PDFs), `evaluation/openai_provider.OpenAIProvider` |
| Validation | `extraction/validation.validate_raw`, `recompute`, `Issue` |
| Storing and matching | `matching/repository.ingest_and_match`, `load_world`, `invoice_content`, `match.detect`, `match.route` |
| Demo worlds | `synthetic/scenarios.load_world_file`, `synthetic/investigations` world files and corpus, `synthetic/render.render_pdf` |
| Seeding PostgreSQL | `tests/db/test_repository.persist` and `remap`, **promoted** to `matching/repository.persist_world` (tests then import it) |
| Investigation | `investigation/runner.investigate_case`, `Limits`, `tools.CaseContext` (built from the workspace: `load_world`, `detect`, contract metadata), `validator.validate`, `protocol` `m5-v4` |
| Retrieval | `retrieval/store.index_contracts`, `Retriever` (bge, with supplier and workspace scope) |
| Budget and ledger | `evaluation/budget` (`cost_usd`, reservations) and the existing budgeted provider wrapper |
| Recorded investigations | `predictions.jsonl` of the dev-v4 live run, keyed by (case, config, exception). The saved `raw_proposal` is **re-validated** by today's validator, so the UI shows real validator output. It is available only for `dev-investigation-v1` cases. |

**Backend layout:**
- `ledgerlens/api/` gets one router per feature: `demo.py`, `documents.py`, `extractions.py`, `invoices.py`, `investigations.py`, `reviews.py`, `jobs.py`, `meta.py`, plus `schemas.py` for the API models.
- `ledgerlens/demo/` holds the catalogue, workspace seeding, storage and the job runner.
- There is no service or repository layer beyond what exists: a route calls a plain function, which calls the existing modules.

## 6. File storage and invoice processing

- **Storage:**
  - files are stored on local disk under `backend/var/documents/<sha256>.pdf`, content-addressed and git-ignored, with the path set by `LEDGERLENS_STORAGE_DIR`;
  - no object store and no new infrastructure.
- **Upload checks:**
  - PDF only: the `%PDF-` magic bytes and `application/pdf`, opened with pypdfium2 to count pages;
  - at most 10 MB and 10 pages;
  - the filename is kept only as display text;
  - a duplicate sha256 in a workspace reuses the stored file.
- **Serving:** `GET /documents/{doc}/file` streams by id only, never by path, with `Content-Type: application/pdf`, `Content-Disposition: inline` and `X-Content-Type-Options: nosniff`.
- **New backend dependency:** `python-multipart`, which FastAPI needs for uploads.
- **Processing:**
  1. extract the text (text layer, or OCR);
  2. extract the fields (rules, recorded or live);
  3. validate (§5);
  4. locate the fields: for text-layer PDFs, search the printed value with pypdfium2's text page; for OCR, use Tesseract's word boxes. Fields that can't be found are shown as "not located", without guessing.
  5. the user reviews and edits;
  6. accept, which stores, matches and routes.
- **Untrusted content:** extracted invoice text and notes are displayed escaped, never rendered as HTML, and never executed.

## 7. Slow AI operations, errors and retries

- **Jobs:**
  - every extraction and investigation is a `job` row, run in-process with FastAPI `BackgroundTasks` on the threadpool (synchronous SQLAlchemy). No Celery, Redis or queue.
  - The client polls `GET /jobs/{id}` with TanStack Query (`refetchInterval` 1 s while it is running, stopping when it finishes).
  - Rules mode takes under a second and uses the same path, so the UI has one pattern.
- **Limits:**
  - the existing investigation `Limits` apply: 12 tool calls, 60,000 tokens and 120 s, plus 2,000 output tokens and 1 schema retry;
  - live extraction gets a 60 s timeout.
- **Double submissions:** a second POST for the same target while a job is queued or running returns **409 `job_in_progress`**, with the existing job id.
- **No automatic retries of paid calls.**
  - The only automatic retry is the schema retry already inside the investigation limits.
  - A failed job keeps its error code and detail. **Retry** is an explicit new POST (`attempt` + 1). A live retry needs a fresh confirmation.
- **Restarts:** on startup, jobs left `queued` or `running` are marked `interrupted`, never resumed.
- **Model failures:** they appear as the existing terminal abstentions (`budget`, `schema`, `provider`). The UI calls them operational failures, not recommendations.

## 8. Offline demonstration and authorised live AI

| Mode | Extraction | Investigation | Cost |
|---|---|---|---|
| **Rules** (default) | rules-v2 | Configuration A | $0 |
| **Recorded** | M2 Luna outputs for the dev PDFs | B and C from the dev-v4 run, re-validated | $0, labelled "Recorded run, 2026-12-19, gpt-6-luna" |
| **Live** | gpt-6-luna (`OpenAIProvider`) | B and C (`OpenAIAgentProvider`) | Charged against a server budget |

**Live mode needs all of these:**
1. **Armed server:** started with `LEDGERLENS_LIVE_AI=armed` and `LEDGERLENS_LIVE_BUDGET_USD`, defaulting to $0.25.
2. **Confirmation:** `confirm_live: true` in the request, sent only from a confirmation dialog that shows the estimated cost and a warning that actual cost may be higher.
3. **Budget left:** the remaining budget, computed from the sum of job `cost_usd`, covers the reservation.
- **Key handling:** the API key is read only from `backend/.env` through the existing settings, and is never logged or returned.
- **Tests and CI** use mocked or recorded providers only.
- **Your approval:** no live call is made during M7 development unless you authorise it separately.

## 9. Frontend stack and contract

**Dependencies:** each is added only in the phase that first needs it.

| Package | Why | Phase |
|---|---|---|
| `openapi-typescript` (dev), `openapi-fetch` | Types and client generated from the FastAPI schema | 7.1 |
| `@tanstack/react-query` | Server state, polling jobs, invalidation after a mutation | 7.1 |
| shadcn/ui (CLI-copied components) plus `radix-ui`, `class-variance-authority`, `clsx`, `tailwind-merge` | Accessible primitives we own | 7.1 |
| `lucide-react` | Icons | 7.1 |
| `pdfjs-dist` | PDF rendering with a highlight overlay (a native iframe cannot overlay) | 7.1 |
| (none) for forms and tables | The review form and tables are small; plain shadcn `Table` with server-side filters | — |
| Playwright (dev) | Only if M7.5 confirms it is needed for 3 end-to-end smoke journeys | 7.5 |

**Type generation:**
- `pnpm run api:types` (root) runs `uv --directory backend run python -m ledgerlens.api.export_openapi ../frontend/src/lib/api/openapi.json`, then `openapi-typescript` turns that into `frontend/src/lib/api/schema.d.ts`.
- The export reads `app.openapi()` with sorted keys, so no server is needed.
- `pnpm run api:check` regenerates the file into a temporary location, fails if it differs from the committed copy, and is added to `pnpm run check`, so the contract and the client can't drift.

**Next.js 16:** the App Router, with server components for page shells and client components for interactive panels. The `node_modules/next/dist/docs` guides are read before writing code, as `frontend/AGENTS.md` requires.

## 10. Design system

- **Character:** an enterprise finance tool. Information-dense, with borders rather than shadows, no gradients, few cards, and motion only for state changes: expanding a section, or a 150 ms fade.
- **Typography:**
  - **Inter** (`next/font`) for the interface, at 12, 13, 14 (base), 16, 20 and 24 px;
  - **JetBrains Mono** for amounts, quantities and evidence ids, with `tabular-nums` and right-aligned figures in tables.
- **Palette:** Tailwind CSS variables in the shadcn token format, light theme for M7, tokenised so a dark theme can be added later.

  | Token | Use | Value |
  |---|---|---|
  | `--background` / `--surface` | Page / panels | `#F7F8FA` / `#FFFFFF` |
  | `--foreground` / `--muted` | Text / secondary | `#111827` / `#6B7280` |
  | `--border` | Dividers | `#E5E7EB` |
  | `--primary` | Actions, focus, links | `#1D4ED8` (blue 700) |
  | `--discrepancy` | Deltas, flagged cells | `#B45309` text on `#FEF3C7` |
  | `--danger` | Invalid, failed | `#B91C1C` on `#FEE2E2` |
  | `--success` | Validator pass, clear route | `#047857` on `#D1FAE5` |
  | `--ai` | AI-generated content marker | `#6D28D9` on `#EDE9FE` (used sparingly) |
  | `--highlight` | PDF and evidence highlight | `rgba(29, 78, 216, 0.18)` with a 1.5 px `#1D4ED8` outline |

- **Layout:**
  - a 4 px grid; table rows 32 px; panels with 12 to 16 px padding;
  - 6 px radius; content up to 1,440 px wide; a resizable split screen (60/40 by default);
  - below 1,024 px, panels stack and the PDF becomes a tab.
- **Accessibility:**
  - WCAG AA contrast;
  - status is never shown by colour alone: there is always an icon and text;
  - visible focus rings and full keyboard use (Radix primitives);
  - `aria-live` regions for job progress;
  - every highlighted value also has a text label.

## 11. Component hierarchy

```
AppShell ─ Sidebar · TopBar(WorkspaceSwitcher, ModeBadge, BackendStatus) · PageHeader
Primitives (shadcn): Button Badge Table Tabs Dialog Popover Tooltip Select Textarea Input
                     Collapsible Skeleton Alert Separator ScrollArea
Domain display: Money · Qty · Delta · EvidenceId · StatusBadge(route/validation/job)
                LabelBadge(closed labels) · ModeTag(rules/recorded/live)
Feedback: JobStatus(progress, aria-live) · EmptyState · ProblemAlert(problem+json) · Skeleton sets
Document: PdfViewer(pdf.js, pages, zoom) ─ HighlightLayer(bbox overlay)
Extraction: FieldPanel ─ FieldRow(value, locate, edited) · LineItemsTable · ValidationIssues
Matching: ComparisonTable(row deltas, flags) · ExceptionList
Investigation: RunSelector(A/B/C, mode) · RecommendationSummary · ClaimList ─ CitationChip
               ─ EvidencePopover/EvidencePanel · ImpactTable · TraceTimeline ─ TraceStep(collapsible)
               · UsageMeter · LiveConfirmDialog
Review: ReviewForm · ReviewHistory · ReviewQueueTable
```

**Code layout:**
- `src/components/ui/` holds the copied shadcn primitives.
- `src/features/<phase>/` holds the domain components.
- `src/lib/api/` holds the generated schema, one `openapi-fetch` client, and thin `useXxx` query hooks. There is no wrapper layer beyond those hooks.

**Screen-to-API map:**

| Screen | Data |
|---|---|
| Cases | `GET /demo-cases`, `GET /workspaces`, `POST /workspaces` |
| Playground | `POST …/documents` or `…/documents/sample`, `GET /documents/{doc}(/file)`, `POST /documents/{doc}/extractions`, `GET /jobs/{job}`, `GET /extractions/{ext}`, `POST /validate`, `POST /extractions/{ext}/accept` |
| History | `GET /workspaces/{ws}/invoices` |
| Invoice detail | `GET /invoices/{inv}`, `GET /invoices/{inv}/comparison`, `GET /documents/{doc}/file` |
| Investigation | `POST /exceptions/{ex}/investigations`, `GET /jobs/{job}`, `GET /exceptions/{ex}/investigations`, `GET /investigations/{run}`, `GET /workspaces/{ws}/evidence/{id}` |
| Review panel and queue | `POST`/`GET /recommendations/{rec}/reviews`, `GET /workspaces/{ws}/review-queue` |
| Top bar and About | `GET /meta` |

## 12. Phases

Every phase follows the same order:
1. backend API and tests;
2. check in Swagger;
3. `pnpm run api:types`;
4. frontend;
5. `pnpm run check`, `check:reference` and `check:db`;
6. a commit per step;
7. GPT review at the end of the phase.

| Phase | Backend | Frontend | Done when |
|---|---|---|---|
| **7.1** Upload, extraction, validation | Migrations 0005 and 0006 (workspace, document, job, extraction); `persist_world`; demo catalogue; storage; jobs; extraction (rules and recorded); `/validate`; accept | Shell, design tokens, shadcn setup, Cases, Playground with pdf.js and highlights, job states | Load a case, add its PDF, extract, edit and re-validate, accept: all offline |
| **7.2** History, matching, discrepancies | Invoice list, detail, comparison | History table, Invoice detail with the Matching tab and highlighted deltas | The routes and exceptions match what `detect` produces for the case |
| **7.3** Investigation, retrieval, evidence | `investigation_run` and `recommendation` (in 0006 or 0007); runs for A and recorded B/C; evidence resolver; live path behind arming (built and tested with mocks only) | Run selector, recommendation, claims, evidence popovers, trace timeline, A/B/C comparison | The recorded dev cases show the same final labels as the frozen dev-v4 run |
| **7.4** Review and overrides | `review` table and endpoints, review queue | Review form, history, queue | Reviews are recorded with provenance and have no side effects |
| **7.5** Integration and polish | API end-to-end tests over the full journey; seeding script `pnpm run demo:seed` | Empty, error and loading states; responsive pass; accessibility pass; About page; Playwright smoke tests only if justified | One complete offline demo path, documented in a README section with screenshots |

**Documentation with each phase:**
- `docs/TECH-STACK.md` and the `docs/VISUAL-GUIDE.md` diagrams, for new dependencies and the API;
- ADR-0012: workspaces, the job model, offline and live modes, generated contracts;
- `docs/ROADMAP.md`, for the M7 phases;
- learning notes, only for genuinely new concepts: contract-first OpenAPI, background jobs and polling;
- STATUS.

## Verification (per phase, and at the M7 handoff)

- **Backend tests** (`backend/tests/api/`): run with FastAPI `TestClient` on throwaway PostgreSQL databases (the `postgres` marker, so they run in `check:db`), with offline or recorded providers only. They cover:
  - happy paths and every problem code;
  - upload limits and PDF checks;
  - the 409 on a job already in progress, and jobs interrupted by a restart;
  - the live path refused unless armed and confirmed (a mocked provider proves no call is made);
  - money serialised as strings;
  - workspace isolation: two cases with the same PO number, matched independently;
  - reviews with no side effects.
- **Unchanged evaluation code:** the 50 matching scenarios still round-trip byte-identically through the workspace-scoped repository, and `check:reference` passes.
- **Contract:** `pnpm run api:check` passes, meaning the committed schema equals the regenerated one; frontend `typecheck`, `lint` and `build` pass.
- **Manual:** each endpoint exercised in Swagger at `/docs`. The UI is checked end to end with `pnpm run dev:backend` and `pnpm run dev:frontend` on a loaded dev case, with screenshots in the final report.
- **Frozen data:** `git diff` shows no change under `evaluations/datasets`, `evaluations/results` or `evaluations/configs`.

## Resolved at approval (2026-12-20)

1. **Branch:** `feat/m7-demo-app`, created from `feat/m6-evaluation` at `0978ede`. M6 is not merged into `main` yet; merging it needs the user's approval.
2. **Recorded extraction:** the committed M2 gpt-6-luna run `evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/luna-run` covers all 50 `dev-extraction-v1` PDFs (dataset sha256 `10dd64f4…8c09`), so recorded extraction is available for every matching case. For the investigation cases, whose PDFs are rendered, it is not, and the UI offers rules or live.

## M7.1 backend: implemented (2026-12-20)

Endpoints, schemas and behaviour follow sections 3–8, with these deviations, each recorded in ADR-0012:

1. **`contract_version` is not workspace-scoped in 0005.** Contracts are only needed by investigations; their scoping, chunk indexing per workspace and the `Retriever` filter move to M7.3. The workspace counts therefore omit contract versions.
2. **Migration 0006 holds `document`, `job` and `extraction` only**; `investigation_run`, `recommendation` and `review` arrive with M7.3 and M7.4.
3. **`inv-015` has no sample PDF:** its injected note does not fit any demo template (`render_pdf` raises `LayoutError`, and the frozen renderer is not changed). Its workspace loads; the sample endpoint returns `409 sample_unavailable`, and a PDF can be uploaded.
4. **Additional problem codes:** `too_many_pages`, `sample_unavailable`, `workspace_read_only` (the legacy workspace created by migration 0005 for pre-existing rows), `recording_mismatch`, `live_result_exists`, `provider_unavailable`, `already_accepted`, `nothing_to_accept`, `stored_file_damaged`, `method_not_allowed`.
5. **Live re-runs:** a second live extraction of an already extracted document needs `repeat_live: true` (409 `live_result_exists` otherwise), in addition to `confirm_live`.
6. **Field locations** are exact whole-word text-layer matches of the printed value (money in western, Indian and ungrouped forms; dates in the dataset's formats); quantities and rates are not located, nor is anything on a scanned PDF. A value found more than 3 times is not highlighted.

### M7.1 backend: review corrections (2026-12-20)

GPT's review of `4cc98fe` requested changes; all findings are addressed (ADR-0012, implementation notes):

- **Migration 0007:** the `live_charge` ledger (no foreign keys, so deletion keeps spend), `job.reserved_usd`, and composite foreign keys binding an extraction and its job to each other.
- **Live cost:** known usage is charged even when a later step fails; an overrun is charged in full and blocks new live requests even if total spend is below the cap; a restart settles open reservations. `confirm_live` and `repeat_live` are strict booleans. `GET /documents/{id}/live-estimate` (`estimateLiveExtraction`) gives the per-document estimate of §8 without a paid request; the live client's timeout is 60 s, as §7 plans.
- **Workspaces and files:** the legacy workspace cannot be deleted; a shared PDF is never removed while another workspace is adding it (digest locks, cleanup after commit); one lock order.
- **PDFium:** one process-wide lock around every pypdfium2 use in the demo; the upload handler is synchronous (threadpool).
- **API:** recomputed amounts have their own unbounded decimal-string type (`200` with exact amounts, not `500`); framework errors keep their status and headers (`400 bad_request` for a malformed multipart body; `Allow` on a 405); request bodies are bounded while streaming (`413`). The recorded predictions file is pinned by its digest.

## M7.1 frontend: implemented (2026-12-20)

The Cases, Workspace and Extraction playground screens follow sections 1, 2 and 9–11 on the real API and the generated types, with these deviations:

1. **An added `/w/[ws]` workspace page** (counts, documents, "Use sample PDF", "Upload PDF"). §2 starts the workspace at `/w/[ws]/invoices`, which belongs to M7.2; the documents need a home before then.
2. **Live mode is always disabled in the UI.** The mode selector shows it, disabled, and the client only ever sends `confirm_live: false`. The confirmation dialog with the live estimate is left for when a live run is authorised.
3. **The split is fixed at 55/45**, not resizable at 60/40: at 40% the line items did not fit. Below 1,024 px the panels stack; the PDF is not a separate tab.
4. **Line items are two-row blocks** (item and description, then the amounts), not a single-row table, so every amount stays readable in the half-width panel.
5. **`cn` instead of `clsx` and `tailwind-merge`:** the shadcn CLI (4.24.1) now generates components that import shadcn's own `cn` package.
6. **Navigation:** Invoices, Review and About are visible in the sidebar but disabled, with a tooltip naming their phase.

**Checks:** frontend unit tests (Node's built-in test runner, for the formatting and draft helpers), lint, typecheck and build pass. The whole offline journey was driven in headless Chrome against the dev servers: load a case, add its sample PDF, run a recorded extraction, highlight a field, edit a price (the line-net mismatch shows), discard, accept (matched, routed to exceptions), then back to the workspace. No console errors. No browser test is committed; Playwright is decided in M7.5.

### M7.1 frontend: review corrections (2026-12-20)

GPT's review of `ba78072` came with a tested patch, applied unchanged:

- **Edits and evidence:** a draft keeps each line's original PDF row, so deleting a line no longer moves highlights onto the wrong values; an edited value shows no PDF highlight; the row metadata never reaches the API.
- **Accept:** one accept mutation for the whole document; switching runs (and Extract) is locked while edits are unsaved, an accept is pending or a job runs. An accepted document shows its original extraction read only. A conflict from another tab (`already_accepted`) refreshes the views.
- **Validation:** only the exact draft being shown is validated (no stale previous result); a failed validation shows a problem with Retry and blocks Accept.
- **PDF and layout:** a page that fails to render shows a problem instead of spinning forever; the sidebar collapses below 768 px; the line items reflow by container width.
- **`formatRate`:** rates with more than two decimals were wrong (`0.0005` showed `0.5%`); fixed, with an exhaustive test over every four-place rate.

One more fix found while checking the patch in the browser: the field panel's screen-reader labels were positioned against the page instead of their scroller, so the page itself scrolled by up to 100 px. The scroller is now their containing block.

## M7.2: implemented (2026-12-20)

Invoice history, invoice detail and the three-way comparison, on the API of §3 and the screens of §2, with these deviations:

1. **List paging:** `GET /workspaces/{ws}/invoices?route=&scenario=&cursor=&limit=` pages newest first by id; `cursor` is the integer `next_cursor` of the previous page (keyset paging, `limit` up to 200).
2. **Case history is listed too:** the invoices loaded with the demo case appear with `origin: "case"` and no route. They are the context that makes duplicates and billed quantities detectable, but they were never matched in the workspace. `route` and `scenario` filters return accepted invoices only.
3. **Flags come from the stored outcome, never a re-run.** The comparison places the invoice, the matched PO revision and the goods receipts visible on the matching date side by side. Its per-line price difference and received quantities are recomputed exactly for display with the matching module's own constants, but its flags are the stored exceptions. A later invoice can change what "earlier" means for a re-run, so re-running `detect` could disagree with what was recorded. A check:db test accepts every dev-matching-v2 case's printed invoice and checks, line by line, that the displayed arithmetic and the stored flags agree.
4. **Typed evidence:** each exception's evidence has its own response model (a union discriminated by `scenario`), so the generated TypeScript knows every field. `GET /invoices/{id}/comparison` on case history returns `409 not_matched`, a new problem code.
5. **Detail tabs:** Matching, Exceptions and Invoice. The plan's "Document" tab is the Invoice tab: the stored invoice (with reviewer corrections marked) beside its PDF.
6. **Investigate** is shown on each exception, disabled until M7.3. The sidebar's Invoices item opens the current workspace's history.

**Checks:** API tests on throwaway databases (all 50 scenarios; filters, paging and problems; case history; a reviewer's correction), a unit test of the displayed §6.1 check on the spec's examples, frontend unit tests, and the offline journey in headless Chrome: accept, then follow "Open invoice" to the comparison. Screens checked for five cases: price, quantity plus duplicate with history, authorization, an item not on the PO, and a supplier conflict.

### M7.2: review corrections (2026-12-20)

GPT's independent Linux review of `e8ea935` supplied a tested patch, applied unchanged:

- **Consistent reads:** the three invoice routes read in one `REPEATABLE READ` snapshot, so a workspace deleted mid-request cannot leave half a view (tested by deleting during the read).
- **Bounded ids:** path ids and the cursor are limited to PostgreSQL `INTEGER` (`422` beyond it, not a database error).
- **Migrated rows:** an invoice in a workspace migrated by 0005 (no demo case) has `origin: "legacy"`. With no matching date, the comparison shows no receipts (`received: null`), only the stored exception evidence, because today's receipts cannot stand in for those seen at matching. Route and scenario filters return only invoices accepted in the demo.
- **Strict evidence:** stored exception evidence is validated strictly (no coercion, and the scenario must match its evidence); duplicate pairs are exactly two items in the contract.
- **Receipt cutoff tested:** receipts after the matching date or in another workspace never appear.
- **Screens:** the next-page error has its own alert and retry; manual-review and legacy wording; line tax and its recomputed value; tax-rate, description and notes corrections marked; whole-invoice entry and changed line counts explained; long names wrap.

**M7.2 accepted** once these checks pass (the user's instruction).

## M7.3: implemented (2026-12-20)

Investigation, retrieval and evidence, on the API of §3 and the investigation screen of §2, with these deviations:

1. **One run per invoice and configuration, not per exception.** `POST /invoices/{id}/investigations` `{config, mode}` investigates every exception of the invoice in §6.2 order, because a rejected duplicate **supersedes** the invoice's other exceptions: investigating one exception alone could not apply that rule. `GET /invoices/{id}/investigations` returns what can run (per configuration and mode, with the reason when not), the recording in use and the runs, newest first. `GET /investigations/{run}` returns one run with a recommendation per exception.
2. **The run row is its own job.** `investigation_run` carries the job fields (status, attempt, error, reserved and charged cost) instead of a `job` row; at most one run per (invoice, configuration) is queued or running (a partial unique index), a second start is `409 job_in_progress`, and a restart interrupts it like any job. A deterministic run (configuration A) already done is returned as is (`200`).
3. **Evidence is stored with each recommendation.** The records returned to the investigation (the evidence ledger) are stored beside the recommendation, so a citation opens exactly the record the validator checked, as the investigation saw it. This replaces `GET /workspaces/{ws}/evidence/{id}`: resolving later against today's rows could show something the investigation never saw.
4. **Workspace-scoped contracts and retrieval (migration 0008).** Loading an investigation case copies its 20 contract versions into the workspace (`contract_version.workspace_id`, with the supplier in the same workspace enforced by a composite key) and indexes them with the demo embedder. `Retriever(workspace_id=…)` searches only that workspace; the global evaluation corpus (`workspace_id IS NULL`) is unchanged and still the only corpus the evaluations use. Dense search in a workspace is exact (HNSW post-filters, so the index is bypassed), and ties break by chunk id as before.
5. **The case is rebuilt from the workspace.** `load_subject` rebuilds the M5 world (suppliers, POs, receipts, earlier invoices, contract metadata) from the workspace's rows, maps database ids back to the case's own ids (`workspace.source_ids`, stored at load time), re-runs `detect`, and refuses to investigate unless it agrees with the stored route and exceptions. Tax rates are normalised (`0.1800` → `0.18`) so the rebuilt case is byte-identical to the evaluation's. Not investigable (`409 not_investigable`, with the reason): case history, migrated invoices, clear and manual-review invoices.
6. **Recorded B and C replay the frozen run, and are verified.** Recorded mode replays `evaluations/results/2026-12-19-m5-investigation-live-luna-dev-v4` (gpt-6-luna, `m5-v4`): the manifest, protocol, dataset fingerprint, model and predictions hash are checked at load. Each recorded model turn is replayed through today's tools and validator; B's every request hash and C's first must equal the recording's, and C's trace must match step by step (the recording kept no OpenAI call ids, so C's later request hashes cannot be rebuilt). Any difference fails the run with `recording_mismatch`; nothing is shown as recorded that does not reproduce. Recorded mode is offered only for the 15 dev-investigation cases, only when the server's embedder is the recording's (`BAAI/bge-small-en-v1.5`), and only for workspaces loaded after 0008. A test replays the 32 recorded B and C answers (and reruns A on all 16 exceptions) and checks every label, trace step and supersession against the frozen predictions; it skips when the bge model is not cached.
7. **Embedder in the demo.** The demo uses bge through a per-text memo (`MemoEmbedder`), so loading a case does not re-embed the shared corpus (20–28 s on this CPU). Without the cached model it falls back to the hashing embedder with a warning, and recorded mode is then unavailable.
8. **Live runs are built and tested with mocks only.** Live B and C need the armed server, `confirm_live`, `repeat_live` for a repeat and the budget (a reservation of the token budget at the higher price per exception, charged to the `live_charge` ledger with `run_id`). The UI never starts one: Live is shown disabled with its reason.

**Screen** (`/w/{ws}/invoices/{inv}/investigation?exception=`): what decides what (code detects and decides, the model only proposes, nothing is executed); the three configurations with their modes and latest run, and "Run A, B and C"; the exceptions in §6.2 order with each configuration's label; an A/B/C comparison (final and proposed label, claims that hold, tool and model calls, tokens, cost now and as recorded, latency); and for the selected configuration the decision path (proposed → validator → decided by code, with the §6.4 override, abstention support, the rules' diagnostic and the frozen run's label), the deterministic impact, the rationale (untrusted text), claims with citations that open the evidence panel (the cited field highlighted, a contract clause's value marked), the trace timeline (fixed workflow or model, arguments, refusals, returned evidence, the tool's result) and the raw output. Invoice detail links to it.

**Checks:** model constraint tests (every new CHECK and UNIQUE), migration 0008 round trip, API tests on throwaway databases (fidelity to all 48 frozen predictions with bge; A with any embedder; evidence, trace and decisions; not-investigable reasons; modes, runs and repeats; a replay that differs from its recording fails; live runs armed, confirmed, budgeted and charged with a mock provider), frontend unit tests of the highlight and failure text, and headless Chrome on six cases (price, duplicate with a superseded quantity exception, conflicting-evidence abstention, missing authorization, PO amendment, and a fresh case run from the UI), with no console errors and no horizontal page overflow at 900 px.

### M7.3 review corrections

- **Replay eligibility.** Edited invoices that differ from the recorded input have no recorded mode. An explicit start returns 409 `recording_unavailable`. The worker also checks the invoice, matching records, contract metadata, clause text and set of exceptions against the verified development inputs and recording. This supplements the request and trace checks. The original provider call IDs for C are still unavailable.
- **Matching evidence.** Before investigation, compare the reconstructed match in database IDs with the stored outcome and exception evidence. An investigation workspace from before migration 0008 must be loaded again to get its contracts. Matching cases can still run A without contracts.
- **Deletion and accounting.** Deletion returns 409 `job_in_progress` during queued and running investigations. A provider response that cannot be decoded counts as an uncertain attempt. Keep earlier usage and the reservation for the uncertain attempt. The ledger distinguishes uncertain billing, reported usage and a request rejected before generation.
- **Evidence screen.** Highlight currency amounts within the cited item's entry. Keep the selected citation with its run when another result arrives. A saved offline result can be viewed without submitting another job.

## M7.4: implemented (2026-12-21)

Human review and overrides, on the API of §3 and the review screens of §2, with these deviations:

1. **The recommendation and its review are append-only, enforced by the database (migration 0009).** A trigger refuses every `UPDATE` of `recommendation` and `review` (`restrict_violation`), so the original proposal, final label, claims, evidence and validator outcome cannot change after a review. Deletion still cascades with the workspace. A correction is a new review; the latest one is the current state.
2. **Each review snapshots the label it judged** (`reviewed_label` = the recommendation's final label at the time), so the review is auditable on its own row.
3. **Override labels:** the closed set without `abstain` (a reviewer decides, not abstains), and never the label being overridden (CHECK `override_changes_label` and `validation_failed`). An override needs a reason; an accept carries no label. A reviewer name (free text, 1–200 characters) is required: there are no users (ADR-0004).
4. **What can be reviewed:** every recommendation with a final label, including abstentions and those of earlier runs; a superseded exception has no recommendation and is `409 not_reviewable`.
5. **Queue** (`GET /workspaces/{ws}/review-queue?state=pending|reviewed|all`): the recommendations of the latest successful run per (invoice, configuration), superseded exceptions excluded; pending first, then reviewed by the latest review, newest first, with both counts. Reviews of earlier runs stay in those recommendations' history.
6. **Review is on the investigation screen,** not a separate page: the review panel sits under the decision path of the selected configuration, and the queue links to `…/investigation?exception=&config=`. `RecommendationOut` gains `review` (the latest) and `review_count`. The reviewer name is remembered in the browser (`localStorage`), never on the server.
7. **No side effects:** a review never changes the invoice, its route or disposition, the match outcome, exceptions, runs, recommendations or the live-charge ledger (tested by comparing all of them before and after). `review` has no `workspace_id`; its scope comes through the recommendation's run.

**Checks:** constraint tests for every new CHECK, the immutability trigger on four raw UPDATEs, cascade on workspace delete, migration 0009 round trip, API tests (provenance and no side effects; 404, 409 and 422 cases; the latest-run, pending-first queue with live C runs from a mock provider), a test that no two `Literal`s list the same members in a different order (the M7.3 enum-order bug), and headless Chrome (override, then accept; the queue's counts and filters; no console errors).

### M7.4 review corrections

- Queue links include the run ID alongside the invoice, configuration and exception. Opening a saved link keeps that exact successful run selected even after a retry. A mismatched link has no review form. Selecting a different result returns to the usual investigation view.
- A reviewer can type a name even when browser storage is unavailable. The form waits for the history of that recommendation to load successfully before it can submit. A NUL in the reviewer name or reason returns 422.
- Migration `0010` binds the reviewed label to the recommendation through a composite foreign key. A superseded recommendation has no final label and cannot receive a review. The migration validates existing rows without rewriting them.
- The database blocks individual deletions and truncation of populated audit tables, including attempts to erase the history via a run. Deleting the entire workspace still removes its history. The review remains a simulation with a self-reported name.

## M7.5: implemented (2026-12-21)

Integration and polish, as §12 planned, with these choices:

1. **Seed through the public API.** `pnpm run demo:seed` (`ledgerlens.demo.seed`) drives a running backend over HTTP, as the screens do: load the case, add its sample PDF, extract with the rules, accept, then run A and, where the recording applies, recorded B and C. It sends only `rules` and `recorded` requests and leaves reviews pending. The default set is eight cases: inv-001 (price, contract amendment), inv-002 (PO out of date), inv-003 (conflicting evidence, abstention), inv-011 (duplicate supersedes quantity), inv-012 (missing authorization), inv-014 (injection in a contract chunk), doc-0001 (price over) and doc-0007 (clean, routed clear). inv-013 and doc-0002 were tried first and dropped: rules extraction of inv-013's rendered PDF differs from the recorded input (so B and C have no recording), and of doc-0002's PDF routes it to manual review. Each run loads fresh workspaces and never deletes, so it does not depend on older demo data.
2. **API end-to-end tests** (`tests/api/test_m75_journey.py`, in `check:db`) run the seed through FastAPI's test client, then the visitor's path: history, detail, comparison, run with evidence and trace, a review with no side effects, the queue, a supersession, a second seed. With the recording's embedder, recorded B and C are seeded too (skipped when bge is not cached). No live provider is called.
3. **Browser smoke test without Playwright.** `pnpm run smoke` opens the eight screens of the journey at 1440 px and 390 px in a local headless Chrome or Edge over the DevTools Protocol (no new dependency), waits for each screen's real content (the PDF rendered, table rows loaded), and fails on a console error, an uncaught exception or horizontal page overflow. It is read-only and not part of `pnpm run check`, which needs no browser or servers.
4. **About page** (`/about`): who decides what (code, AI, human), the offline modes, the frozen M6 result as measured and provisional (with the injection bound stated), the architecture and the demo's limits.
5. **Polish found by inspecting the rendered screens:** the top bar read "Loading workspace…" for a second on every workspace page (it waited for the whole list; it now reads the open workspace's own cached request); the Cases page listed every workspace above the library (now the eight newest, then "Show all"); small screens had no navigation besides Cases (now a row of the four sections); the PDF opened wider than a phone (it now fits the panel, with a 50% step); investigation cases now say their B and C are a recorded run; a skip link, a not-found page and an error boundary with Retry.
6. **README:** setup, the bge download, the seeded journey step by step, commands, screenshots (`docs/screenshots/`) and the measured result with its caveats.
