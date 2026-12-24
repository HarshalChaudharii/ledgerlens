# Status

## Current state

- **Focus (user decision, 2026-12-12):** core implementation first. CI/CD and deployment are **deferred**: `.github/workflows/ci.yml` is dormant scaffolding and not an acceptance gate for now. Docker **is** used, for the local database only. Keep the code portable (env-based config) so CI/CD can be enabled later.
- **Objective (ADR-0004):** an applied-AI portfolio project. Effort goes to extraction, retrieval, the agent and evaluation. Auth, RBAC, ledgers and idempotency workflows are deferred.
- **Milestone:** **M5 (bounded agent investigation) complete and merged into `main` (2026-12-19). M6 Track 1 (the final investigation benchmark) is approved and in progress on `feat/m6-evaluation`: pre-registration and tooling done; the corrected held-out set (delivery 2) is integrated, and the one authorised held-out series has run (2026-12-20). Result: **no configuration qualified** (provisional until the human review of 80 explanations). M7 (demo application): the M7.1 backend is implemented on `feat/m7-demo-app` (2026-12-20), with GPT's review corrections and final follow-up applied, the M7.1 frontend is implemented with GPT's review corrections, and M7.1 is accepted; M7.2 (invoice history, matching and discrepancies) is implemented with GPT's review corrections, and M7.2 is accepted (2026-12-20); M7.3 (investigation, retrieval and evidence) is implemented with GPT's review corrections, and M7.3 is accepted (2026-12-21); M7.4 (human review and overrides) is implemented with GPT's review corrections, and M7.4 is accepted (2026-12-21); M7.5 (integration and polish) is implemented with GPT's final review corrections, and M7.5 and M7 are accepted (2026-12-21).** M5 history: two authorised live gpt-6-luna B+C dev runs are done, both reconciled:
  - **v2** (2026-12-18): $0.0237606;
  - **v3.1** (2026-12-19, `evaluations/results/2026-12-19-m5-investigation-live-luna-dev-v3/`): $0.0269752.

  The one authorised **preliminary** run is also done (2026-12-19, `evaluations/results/2026-12-19-m5-investigation-live-luna-prelim/`): $0.0660710, reconciled. Successful investigations were A 0.70, B 0.825 and C 0.90, with C−B +0.075 [−0.05, +0.21]. GPT accepted it as a historical measurement and held the merge for one offline correction. That correction is done (protocol `m5-v4`, [errata](experiments/M5-PRELIMINARY-ERRATA.md)), and GPT accepted the engineering review. M4 is complete and merged into `main` through PR #2 (`a43fc24`, reviewed head `52f00fd`). No further paid calls are authorised.
- **M5 summary** ([ADR-0010](decisions/0010-bounded-investigation.md)):
  - **Package** `ledgerlens/investigation/`:
    - seven scoped read-only tools;
    - version applicability from metadata, with ties kept;
    - the decision tables (configuration A);
    - the structural citation validator;
    - configurations A, B and C under one set of budgets;
    - mock, scripted and OpenAI (mocked-transport) providers.
  - **Retrieval:** `Retriever` takes a supplier scope, applied before ranking.
  - **Dataset** `dev-investigation-v1`: 15 cases, 12 base and 3 injection counterparts.
  - **Evaluation** `ledgerlens.evaluation.investigation_eval`. Its dry runs are behaviour checks, not model comparisons:
    - `evaluations/results/2026-12-18-m5-investigation-mock-dev-v2/` is current (validator-v2);
    - `…-mock-dev/` is kept as development evidence.
  - **Live dev run** (`evaluations/configs/m5-investigation-live.toml`, at `6678eb2`):
    - raw accuracy: B 15/15, C 15/15;
    - final accuracy: A 0.8667, B 0.6667, C 0.6;
    - cost: B $0.0060, C $0.0177.
    - Most downgrades are false rejections: the model wrote contract prices with units, and in two cases version annotations ("INR 298.00 per piece (A2)"). The validator correctly refuses non-canonical values, and `investigate-v3` asks for canonical ones.
    - C showed no measurable benefit over B on this small, author-written set.
  - **Live dev run v3.1** (prompt `investigate-v3.1`, at `06241c6`):
    - final accuracy: A 0.8667, B 1.0, C 0.9333;
    - raw accuracy: B 15/15, C 15/15;
    - guardrail interventions: B 0, C 1. The one is inv-011: C cited the prior invoice's own record, but validator-v2 requires the `similar:` record, an unstated contract;
    - cost: B $0.0061, C $0.0209;
    - B−A successful-investigation accuracy: +0.27, 95% CI [+0.06, +0.58]. C−B: −0.07, [−0.25, 0.0].
  - **Preliminary infrastructure** (not run):
    - `dataset.yaml` naming and splits;
    - `validate`;
    - paired cluster bootstrap;
    - `m5-investigation-preliminary.toml` ($1.00, 60k tokens);
    - the Codex brief `experiments/M5-SCENARIO-AUTHORING-SPEC.md`.
- **M4 summary** ([ADR-0009](decisions/0009-hybrid-retrieval-local-embeddings.md)):
  - **Dataset** `dev-retrieval-v1`: 10 contracts, 31 versions, 219 clause chunks, 80 graded queries.
  - **Migration `0004`:** contract chunks with pgvector HNSW.
  - **Retrieval:** BM25, dense search with pinned local bge-small, and hybrid RRF.
  - **Evaluation:** `evaluations/results/2026-12-18-m4-retrieval-dev/`.
- **M4 acceptance** (ROADMAP M4): Recall@k, MRR, nDCG, applicable-version@1 and latency are **reported** for BM25, dense and hybrid RRF.

  | | BM25 | Dense | Hybrid |
  |---|---|---|---|
  | Recall@10 | 0.725 | 0.894 | 0.819 |
  | MRR@10 | 0.325 | 0.432 | 0.451 |
  | Applicable-version@1 | 0.388 | 0.325 | 0.475 |

  - **Finding:** ranking rarely picks the applicable version among restated versions.
  - **Carried into M5 (from GPT's review):**
    - resolve the applicable versions against the complete contract metadata, not the retrieved top k;
    - keep every version tied for the latest effective date;
    - abstain when the applicable prices conflict or the evidence is missing.
- **Next actions:**
  - **Preliminary set integrated (2026-12-19):** `prelim-investigation-v1` (fingerprint `9d93e294…8a93`) was authored independently and is committed. It passes `check` and `validate`. Its answers were not opened;
  - **validator-v3** (option b, GPT's patch) and `source-qualified-v1` claim scoring are applied. The prompt stays `investigate-v3.1`, and the dev results stay attributed to validator-v2;
  - **Preliminary run done** (ADR-0010 Revision 5):
    - the agent is not adopted as the default;
    - proposed M6 targets are in EVALUATION §10 (not frozen);
    - two prompt and contract defects were found (the value of a non-empty authorization claim; the wording of the duplicate rule), for a versioned fix before the held-out run.
  - **Offline correction (2026-12-19, GPT's review of `3ff5701`):** the components are versioned separately (`investigate-v4`, `rules-v2`, `validator-v4`, `scoring-v2`) and selected by `protocol = "m5-v4"`. Configs without the key keep the published `m5-v3`.
    - The answer-key reference check (`reference_check`) flags exactly the documented prelim-v1 errata.
    - Rescoring with `scoring-v1` reproduces the published results exactly.
  - **GPT's targeted review of `bfa1344`** is done. GPT agreed with the stricter duplicate-approval rule, and its tested patch for three edge cases is applied (ADR-0010 Revision 6, "Offline clarification").
  - **M5 closed (2026-12-19):** GPT accepted the engineering review; the user approved the EVALUATION §10 targets, now frozen; `feat/m5-investigation` is merged into `main`.
  - **Still pending:** the user's human review of 20 explanations (EVALUATION §5), deferred by the user until before the final benchmark report is completed.
  - **M6 Track 1 (approved 2026-12-19):**
    - **Done:** the pre-registration ([M6-PREREGISTRATION.md](experiments/M6-PREREGISTRATION.md), [ADR-0011](decisions/0011-repeated-run-benchmark.md)); the held-out series config (`m6-investigation-heldout.toml`: `m5-v4`, 3 repetitions, **$1.50 combined**); the `investigation_series` runner and aggregation; the one authorised live `m5-v4` dev run (see the log).
    - **Done offline:** held-out integration, delivery 2 (fingerprint `1bf034f3…369a`; [deviation D1](experiments/M6-PREREGISTRATION.md#deviations)).
    - **Done:** the held-out series (`evaluations/results/2026-12-20-m6-investigation-heldout-luna/`), 3 of 3 repetitions, $0.3389659, no configuration qualified (see the log).
    - **next:** the user's private human review of 80 explanations (60 held-out in `review-sample.json`, plus 20 preliminary), then the final consolidated report and GPT's review. GPT verified the automatic results and resolved ho-035 (the abstention label is correct). No further paid calls are authorised.
  - **Deferred:** Track 2 (extraction held-out, T7–T8, FATURA) until Track 1 is complete. Terra, hosted embeddings and reranking are skipped for now.
- **Development database:** migrated to `0010` with `pnpm run db:migrate` (2026-12-21). It holds demo workspaces created while checking the M7.1 to M7.5 screens (and two demo reviews), including two seeded sets from `pnpm run demo:seed` (workspaces 24 to 28, 30, 37 and 38, then 39 to 46) (dev-matching and dev-investigation cases, with offline investigation runs); deleting them from the Cases screen is safe. Tests still use throwaway databases only.
- **Local database:** Docker Compose, PostgreSQL 18.7 + pgvector 0.8.7 at `127.0.0.1:5434` (`pnpm run db:up`). The backend's default `LEDGERLENS_DATABASE_URL` matches it, so no `backend/.env` is required. Native PostgreSQL 17 (5432) and 18 (5433) are also installed on the primary machine; they are not used by this project.
- **M2 summary:**
  - **Step 1** (schema and validation) has been on `main` since 2026-12-13.
  - **Steps 2–9** and the PR #1 review fixes (evaluation integrity; ADR-0007 self-contained dataset rendering) were merged in `ca43f74`: the generator, metrics, the rules baseline, the harness, the OpenAI provider, the step-7 amount-format experiment, the step-8 development comparison, and the step-9 FATURA mapping.
  - **Step 8:** frozen rules-v2 got 45/50 exact against Luna Pipeline B's 49/50; neither McNemar test is significant.
  - **Step 9:** FATURA mapping verified; ADR-0006 records how FATURA will be scored.
  - **Acceptance** (ROADMAP M2):
    - metric functions unit-tested: met;
    - development results for the baseline and a model: met;
    - FATURA mapping verified: met;
    - the held-out benchmark is deferred to M6 by design.
- **Deferred work, by milestone** (nothing here blocks M2):
  - **M5:** the extraction-stage prompt-injection experiment (paired cases, EVALUATION §5), alongside M5's injection and robustness sets.
  - **Before or in M6 (preliminary and final benchmark, EVALUATION §11):**
    - **Templates:** T5–T6 development templates in a new dev dataset version; the step-8 datasets stay frozen.
    - **Held-out split:** the Codex-authored split with unseen T7–T8, generated early and run only at the final benchmark. It also measures the rules-v2 OCR repair heuristics on unseen layouts.
    - **Statistics:** 95% bootstrap confidence intervals and paired bootstrap; at least 3 runs per LLM configuration at the final benchmark.
    - **Cost reporting:** INR conversion at a recorded rate, and throughput.
    - **FATURA:** the ADR-0006 header-only, nullable extraction contract, its scorer, and the FATURA subset run.
    - **Dates:** ambiguous-date handling (a prompt or date-plausibility change), as a new, separately evaluated extraction version.
    - **Diversity:** repeated item codes in a document.
    - **Routing:** hybrid routing (rules for digital, LLM for scans), only as a pre-registered experiment.
  - **Before the next paid run (follow-up from the PR #1 review):** per-request pricing integrity. **Done for M5 runs** (2026-12-18): the M5 manifest records the rates, the `pricing.toml` SHA-256 and the rounding rule, and costs are recomputed per request. The M2 `compare` path is unchanged.
    - Today a manifest records only the pricing label (e.g. `pricing.toml@2026-12-14`), so `compare` reconciles cost totals but cannot recompute each request's cost.
    - Future runs should record, in the manifest:
      - the exact input and output token rates used;
      - the SHA-256 of the pricing table;
      - the rounding rule: per request, 6 decimal places, `ROUND_HALF_UP`.
    - `compare` then verifies each request's `cost_usd` from its tokens.
    - Existing runs keep their records as they are.
  - **M7:** a minimal extraction playground first, then the full demo UI.
  - **Later (only if justified):** the series recovery window (backlog below), and CI/CD and deployment.
- **Required before development-scale benchmarking** (from the GPT review of M2 step 2, 2026-12-13). Status as of M2 step 8:
  - Done: template assignment is a balanced, seeded shuffle in the step-7 and step-8 datasets. Only the prototype still alternates.
  - Done: filenames and template metadata stay out of model-visible inputs.
  - Done: the leakage checks of EVALUATION §4 are implemented in the harness.
  - Partly done: diversity now covers column orders, number formats independent of the template, multi-line descriptions and scans. Still open: repeated codes and unseen layouts (T7–T8, Codex-authored).
- **Blockers:** none.
- **Backlog** (low priority; not blocking):
  - **Series recovery window** (from GPT's review of `8639a28`).
    - **The window:** if the process dies after the harness writes a run's manifest and deletes `predictions.partial.jsonl`, but before the series runner records the run's end event, reconciliation treats the run as interrupted. It then reports the journal entries as missing, even though the final predictions and manifest exist.
    - **Impact:** the run is never silently lost, and no spending or accuracy is corrupted. The series stops and needs manual recovery.
    - **Eventual fix:** when the end event is missing, recognise a run with a valid completed manifest and final predictions.
- **File ownership / active branches:** no active feature branch. `main` holds M2 (`ca43f74`), M3 (`7c0a3d0`), M4 (`a43fc24`), M5 (merge of `feat/m5-investigation`, head `f5c4754` plus the closeout docs), and M6 and M7 (merge of `feat/m7-demo-app` at `9722015`, 2026-12-24, which contains `feat/m6-evaluation`). `feat/m7-demo-app` and `feat/m6-evaluation` are kept, merged. `feat/m5-investigation` and `feat/m4-retrieval` are kept, merged. `feat/m2-extraction` and `feat/m3-matching` are kept, merged, for reproducibility; result READMEs cite their commits.

## Log

Newest first. Use the template in `docs/AGENT-WORKFLOW.md`.

### 2026-12-21 M7.5: GPT's final review; M7 accepted (Claude Code)

- GPT's independent Linux review of `75a5d23`: its patch applied unchanged (`git apply --check` clean).
- **What changed:** the seed stops with a nonzero exit when an investigation fails or is interrupted (unavailable modes are still listed and skipped), and the bge test seeds all eight default cases; the smoke test connects only to the Chrome it launched (DevTools port from the profile), fails on HTTP errors, error alerts, navigation errors and overflow, and checks the seeded run's A, B and C; README setup order (fetch the model before starting the backend) and wording on highlights and review; About wording on what the validator proves, the C−B interval and the live budget ledger; the error page no longer claims nothing changed.
- **Verification:** `pnpm run check` (964 backend, 27 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 147 passed; on Windows, `pnpm run demo:seed` exit 0 (eight cases; A, B and C succeeded on the six investigation cases) and `pnpm run smoke` 16/16 with no console errors. No tracked change under `evaluations/`.
- **M7.5 and M7 accepted** (the user's instruction: accepted once these checks pass). No paid call, no merge, no deployment. The M6 human review stays pending (80).

### 2026-12-21 M7.5: integration and polish (Claude Code)

- **Seed:** `pnpm run demo:seed` loads eight development cases into a running backend through the public API (sample PDF, rules extraction, acceptance, A and recorded B and C), offline modes only, fresh workspaces each run, never deleting. inv-013 and doc-0002 were dropped from the default set (no recording for the rules-extracted inv-013; doc-0002 routes to manual review).
- **Tests:** `tests/api/test_m75_journey.py` runs the seed and the visitor's journey end to end in `check:db` (with bge, recorded B and C too); `pnpm run smoke` checks the eight screens at 1440 and 390 px in a local headless Chrome over CDP (no new dependency), failing on console errors or horizontal overflow.
- **Frontend:** About page; small-screen navigation; not-found and error pages; skip link; the top bar no longer waits for the workspace list; the Cases page shows the eight newest workspaces; the PDF fits narrow panels; investigation cases name their recorded run.
- **README** rewritten with setup, the seeded journey and screenshots (`docs/screenshots/`). Details: [M7-PLAN.md](M7-PLAN.md) "M7.5: implemented".
- **Verification:** `pnpm run check` (964 backend, 27 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 145 passed, `pnpm run smoke` 16/16 with no console errors on the seeded development database.
- **Not done:** no paid call, live AI off, no merge; frozen datasets and results unchanged. The M6 human review stays pending (80).
- **Next:** GPT's final independent review of M7.

### 2026-12-21 M7.4: GPT's review corrections (Claude Code)

- GPT's independent Linux review of `8d5a9ad`: its patch applied unchanged (`git apply --check` clean). See [M7-PLAN.md](M7-PLAN.md) "M7.4 review corrections".
- **What changed:** migration 0010 binds each review's judged label to its recommendation (composite foreign key on `(id, final_label)`, existing rows validated, not rewritten), so a superseded recommendation cannot be reviewed; triggers keep recommendations, reviews and runs with recommendations from being deleted or truncated one by one (deleting the workspace still removes them); appends to one recommendation are serialised; a NUL in the name or reason is 422; a non-reviewable recommendation offers no overrides. Queue links name the run (`&run=`), so a later attempt never changes the review target; the form submits only once that recommendation's history has loaded; the reviewer name works without browser storage.
- **Verification:** `pnpm run check` (964 backend, 24 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 143 passed. Development database migrated to 0010.
- **M7.4 accepted** (the user's instruction: accepted once these checks pass). **Next:** M7.5.

### 2026-12-21 M7.4: human review and overrides (Claude Code)

- **Backend:** migration 0009 adds `review` (decision, the judged `reviewed_label`, override label, reason, reviewer name, time; CHECKs for the closed set and override rules) and a trigger that refuses every `UPDATE` of `recommendation` and `review`, so the original recommendation, evidence and validator outcome cannot change. `POST`/`GET /recommendations/{id}/reviews` (append-only; the latest is current; superseded exceptions `409 not_reviewable`) and `GET /workspaces/{id}/review-queue` (latest successful run per invoice and configuration, pending first). No side effects, tested. Details and deviations: [M7-PLAN.md](M7-PLAN.md) "M7.4: implemented".
- **Frontend:** a review panel on the investigation screen (accept or override with label and reason, reviewer name remembered in the browser, history) and the Review queue page with Pending, Reviewed and All filters; same design system.
- **Also:** a test that no two `Literal`s list the same members in a different order (the M7.3 enum-order bug). Recommendation constraint tests now insert bad rows, since updates are refused.
- **Verification:** `pnpm run check` (964 backend, 22 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 135 passed; headless Chrome journey (override then accept, queue counts) with no console errors.
- **Not done:** no paid call, no merge, no M7.5 work; frozen datasets and results unchanged. The M6 human review stays pending (80).
- **Next:** GPT's independent review of the M7.3 corrections and M7.4.

### 2026-12-21 M7.3: GPT's review corrections (Claude Code)

- GPT's independent Linux review of `6e24a8e`: its patch applied unchanged (`git apply --check` clean). See [M7-PLAN.md](M7-PLAN.md) "M7.3 review corrections".
- **What changed:** recorded mode is offered only when the invoice equals the recorded input, and the worker re-verifies the invoice, matching records, contract metadata, clause text and exception set before replaying (an edited invoice is `409 recording_unavailable`); the match is reproduced in database ids against the stored outcome and exception evidence (a changed amount is no longer investigable); pre-0008 investigation workspaces must be reloaded; deleting a workspace waits for its active investigations (`409 job_in_progress`); an undecodable provider response is charged as uncertain (`basis = unknown`), earlier usage kept; the evidence panel highlights only the cited item's price; a citation stays with its run; a saved offline result opens without a new job.
- **Verification:** `pnpm run check` (963 backend, 22 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 124 passed. The first `check:db` attempt failed with connection errors because the Docker engine stopped mid-run; after restarting Docker Desktop and `db:up`, the same tree passed.
- **M7.3 accepted** (the user's instruction: accepted once these checks pass). **Next:** M7.4.

### 2026-12-20 M7.3: investigation, retrieval and evidence (Claude Code)

- **Database (0008):** workspace-scoped contract versions (with `workspace.source_ids`), `investigation_run` (its own job: one active per invoice and configuration) and `recommendation` (the record, the evidence it could cite, and the recorded answer); `live_charge` also owns live investigation runs. The global evaluation corpus is unchanged.
- **API** (contract regenerated): `GET`/`POST /invoices/{id}/investigations` (`getInvestigations`, `startInvestigation`), `GET /investigations/{run}` (`getInvestigation`); problems `409 not_investigable`, `422 mode_unavailable`, `409 investigation_unavailable`; `/meta` describes the investigation protocol and recording.
- **Modes:** A (rules, any embedder); recorded B and C, a verified replay of the frozen 2026-12-19 dev-v4 run through today's tools and validator (request hashes and C's trace must match, else `recording_mismatch`); live B and C gated (armed, confirmed, budgeted, charged) and tested with a mock provider only. Details and deviations: [M7-PLAN.md](M7-PLAN.md) "M7.3: implemented".
- **Screen:** the investigation page (A/B/C runs and comparison, the decision path from proposal to validator to code, deterministic impact, claims with citations, the evidence panel, the trace timeline, raw output), linked from invoice detail and each exception. Live is shown disabled.
- **Verification:** `pnpm run check` (963 backend, 20 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 119 passed (including the bge replay of all 48 frozen predictions). Headless Chrome: six cases, including one run from the UI; all 18 runs reproduced the frozen labels; no console errors.
- **Fixed on the way:** the exported contract's label enum order depended on import order (`typing` caches `Literal` by its members, and two definitions listed the labels differently); the API now reuses the one definition, with a test.
- **Not done:** no paid call, no live request from the UI; frozen datasets, protocols and results unchanged; no M7.4 work. The M6 human review stays pending (80).
- **Next:** GPT's independent review of M7.3 (one consolidated handoff), then M7.4.

### 2026-12-20 M7.2: GPT's review corrections (Claude Code)

- GPT's independent Linux review of `e8ea935`: its patch applied unchanged (`git apply --check` clean). See [M7-PLAN.md](M7-PLAN.md) "M7.2: review corrections".
- **What changed:** snapshot reads; ids bounded to `INTEGER`; `origin: "legacy"` for migrated invoices, with no receipts recomputed when the matching date is unknown; strict evidence validation; receipt-cutoff and concurrent-delete tests; screen wording, line tax, more marked corrections and a next-page error state.
- **Verification:** `pnpm run check` (962 backend, 16 frontend, contract up to date, build), `check:reference` 2 passed, `check:db` 105 passed.
- **M7.2 accepted** (the user's instruction: accepted once these checks pass). **Next:** M7.3.

### 2026-12-20 M7.2: invoice history, matching and discrepancies (Claude Code)

- **API** (read-only; contract regenerated):
  - `GET /workspaces/{ws}/invoices` (`listInvoices`): newest first, keyset paging, filters by route and exception;
  - `GET /invoices/{id}` (`getInvoice`): the stored invoice, its §5 validation, the match outcome, typed exception evidence and its source document;
  - `GET /invoices/{id}/comparison` (`getInvoiceComparison`): invoice, matched PO revision and visible goods receipts per line;
  - new problem: `409 not_matched` (case history).
- **Design point:** flags and routes are the **stored** matching outcome, never a re-run; the displayed differences are exact arithmetic beside them, and a test proves they agree on all 50 dev-matching-v2 scenarios.
- **Frontend:** Invoice history (route and exception filters, Load more), Invoice detail (outcome summary with manual-review reasons; Matching, Exceptions and Invoice tabs; amber cells with icon and text for flagged lines), the sidebar's Invoices item, and links from the accept result and the workspace page. Investigate is visible but disabled until M7.3.
- **Verification:** see the commit's handoff. In headless Chrome: the offline journey through to the comparison, and five cases screenshotted (price; quantity plus duplicate with history; authorization; an item not on the PO; a supplier conflict), with no console errors and no page overflow.
- **Not done:** no paid call, no live request from the UI; frozen data unchanged; no M7.3 work. The M6 human review stays pending (80).
- **Next:** GPT's independent review of M7.2 (one consolidated handoff), then M7.3.

### 2026-12-20 M7.1 frontend: GPT's review corrections (Claude Code)

- **Review:** GPT's independent review of `ba78072` came with a tested frontend patch, applied unchanged (`git apply --check` clean). It covers line evidence after deletions, accept and run switching, stale validation, PDF render errors, the narrow layout and a `formatRate` bug (rates with more than two decimals). Details: M7-PLAN, "M7.1 frontend: review corrections".
- **Found while verifying:** screen-reader labels in the field panel escaped their scroller and made the whole page scroll (measured in headless Chrome: page height 968 px in a 900 px window). Fixed by positioning the scroller; the page is now exactly the window height.
- **Verification:** `pnpm run check` passed (955 backend tests, 13 frontend tests, contract up to date, build), `check:reference` passed (2), `check:db` passed (98); the offline journey passed again in headless Chrome with no console errors.
- **M7.1 accepted** (the user's instruction: accepted once these checks pass). **Next:** M7.2.

### 2026-12-20 M7.1 frontend: Cases, Workspace and Extraction playground (Claude Code)

- **Built** on the real API and generated types:
  - shell: sidebar, workspace switcher, Offline badge, API status;
  - design tokens from M7-PLAN §10 (Inter, JetBrains Mono with tabular figures);
  - shadcn/ui components, Lucide icons;
  - Cases: case library and loaded workspaces;
  - Workspace: sample PDF and upload;
  - Extraction playground: pdf.js with field highlights, editable fields, debounced re-validation, job polling, accept and match.
- **Dependencies (pinned):** `openapi-fetch`, `@tanstack/react-query`, `radix-ui`, `class-variance-authority`, `cn`, `lucide-react`, `pdfjs-dist`, `tw-animate-css`.
- **Deviations** are listed in M7-PLAN ("M7.1 frontend: implemented") and ADR-0012: an added workspace page, Live always disabled, a fixed 55/45 split, two-row line items, `cn` instead of `clsx` and `tailwind-merge`.
- **Verification:**
  - frontend unit tests (new: Node's built-in runner, no dependency; 11 tests on money and rate formatting and the editable draft) passed, and run inside `pnpm run test`;
  - frontend lint, typecheck and build passed;
  - the offline journey ran end to end in headless Chrome, from loading a case to accept and match, with no console errors;
  - `pnpm run check`, `check:reference` and `check:db` passed (see the commit's handoff report).
- **Not done:** no paid call, no live request from the UI; frozen data unchanged; no M7.2 work. The M6 human review stays pending (80).
- **Next:** GPT's review of the M7.1 frontend, then M7.2.

### 2026-12-20 M7.1 backend: GPT's final Linux review follow-up (Claude Code)

- **Review:** GPT's final review of `3eea5da` came with a tested correction patch, applied unchanged:
  - a settled charge above its reservation now blocks every new live request, even below the cap, and survives deleting a workspace, raising the cap and restarting (`live_budget`, one ledger snapshot);
  - starting a job takes a shared lock on the workspace before the document, the same order as deletion;
  - the wording now calls the cost an estimate, not an upper bound.
- **Verification:** OpenAPI and TypeScript contracts regenerated, identical to the patch. `pnpm run check` passed (955 tests), `check:reference` passed (2), `check:db` passed (98), with no throwaway databases left.
- **Development database:** migrated to `0007`.
- **Not done:** no paid call; frozen data unchanged. The M6 human review stays pending (80).
- **Next:** the M7.1 frontend (M7-PLAN §2, §9–§11), with live AI kept disabled.

### 2026-12-20 M7.1 backend: GPT's review corrections (Claude Code)

- **Review:** GPT requested changes on `4cc98fe` (live AI to stay off). Its test-only regression patch is applied unchanged as `backend/tests/api/test_m71_review.py`: 12 cases failed before the fix, as GPT observed; all 14 pass now.
- **Fixes** (details in [M7-PLAN.md](M7-PLAN.md), "M7.1 backend: review corrections", and ADR-0012):
  - migration `0007`: a `live_charge` ledger without foreign keys (deleting a workspace keeps the spend), `job.reserved_usd`, and composite foreign keys binding an extraction and its job;
  - live cost: known usage charged despite later failures, overruns charged in full, open reservations settled at restart, strict boolean confirmations, a local per-document estimate endpoint, a 60 s live timeout;
  - the legacy workspace cannot be deleted; a shared PDF is never removed while another workspace adds it;
  - one process-wide PDFium lock, and a synchronous upload handler;
  - wider recomputed amounts, framework errors with their real status and headers, request bodies bounded while streaming, and the recorded predictions pinned by digest.
- **Not done:** no paid call (mocked providers only); frozen datasets and results unchanged; no frontend, no M7.2, no push. The M6 human review stays pending (80).
- **Next:** GPT's re-review of the corrections, then the M7.1 frontend.

### 2026-12-20 M7.1 backend: upload, extraction, validation and accept (Claude Code)

- **Scope:** the M7.1 backend on `feat/m7-demo-app`, following [M7-PLAN.md](M7-PLAN.md) and [ADR-0012](decisions/0012-demo-application.md). No frontend screens; M7.2 not started.
- **Database:** migration `0005` adds workspaces (per-workspace uniques, composite `(id, workspace_id)` foreign keys, a legacy backfill when rows exist); `0006` adds `document`, `job` and `extraction`, with a partial unique index allowing one active job per target.
- **Services** (`ledgerlens/demo/`): the development case catalogue (65 cases, files verified against their manifests), content-addressed PDF storage with upload checks, extraction in rules, recorded (the M2 Luna run, verified by dataset, prompt, schema, settings and per-request hash) and gated live modes, in-process jobs, accept through the existing `ingest` and `match_and_save`.
- **API:** 16 operations under `/api`, money as decimal strings, RFC 9457 problem documents. The OpenAPI schema and TypeScript types are generated (`pnpm run api:types`) and checked by `pnpm run api:check`, now part of `pnpm run check`.
- **Dependencies:** `python-multipart` (uploads); `fpdf2` and `pyyaml` moved from the `eval` group to the main dependencies (sample rendering and the catalogue); `openapi-typescript` 7.13.0 (frontend dev).
- **Deviations** are listed in M7-PLAN.md ("M7.1 backend: implemented"): contract versions are not workspace-scoped until M7.3; `inv-015` has no sample PDF (its note does not fit any frozen template).
- **Not done:** no paid call (live mode is tested with a mocked provider only); frozen datasets and results unchanged. The M6 human review stays pending (80).
- **Next:** GPT's independent review of the M7.1 backend, then the M7.1 frontend.

### 2026-12-20 M7 plan approved (Claude Code)

- **Plan:** the user approved the M7 plan and API design ([M7-PLAN.md](M7-PLAN.md), [ADR-0012](decisions/0012-demo-application.md)), and ROADMAP M7 now lists phases 7.1–7.5.
- **Approach:** backend-first and contract-first: the OpenAPI schema is exported and `openapi-typescript` and `openapi-fetch` generate the client, with `pnpm run api:types` and `api:check`.
- **Decisions:**
  - scoped demo workspaces;
  - in-process jobs, polled by the client;
  - offline by default (rules, then recorded runs), with live AI only when the server is armed and the user confirms the run;
  - development data only; reviews append-only, with no side effects.
- **Resolved at approval:**
  - the branch `feat/m7-demo-app` was created from `feat/m6-evaluation` at `0978ede` (M6 is not merged);
  - recorded extraction is covered for all 50 `dev-extraction-v1` PDFs by the committed M2 Luna run.
- **Not done:** docs only. Nothing is installed or implemented, and no paid call was made. The M6 human review stays pending (80).
- **Next:** M7.1 (upload, extraction and the validation playground), starting with the backend, after the user's go-ahead.

### 2026-12-20 M6 Track 1: GPT's independent review of the held-out series (Claude Code)

- **Outcome:** GPT verified and accepted the automatic results at `53c7bbc`:
  - the aggregate and report recompute exactly;
  - all 1,092 requests reconcile;
  - the tool evidence and validator checks for all 558 scored investigations replay identically;
  - the 60 held-out and 20 preliminary samples reproduce.

  **No configuration qualified.** The measured scores and the original answer key stand.
- **ho-035 root cause:** the abstention label is correct. Two receipts give contradictory accounts of the same lot, which PRODUCT-SPEC §6.2 makes grounds for abstention.
  - A, B and C all miss it because of a shared gap: the rules have no branch for conflicting accounts of the same lot, the `investigate-v4` prompt omits the contradictory-receipts rule, and the validator cannot cite a receipt remark.
  - It is not a retrieval failure: both receipts were returned every time.
- **Reporting corrections applied** (results README, EVALUATION §10):
  - the ho-035 explanation;
  - the final-accuracy difference C−B, +0.54 points [−2.22, +4.52];
  - $0.3389659 is the exact ledger total at the recorded rates, cached input was not tracked separately, and the manifest `cost_usd` rounds per request;
  - the single out-of-scope call (ordinary case ho-041) is kept separate from the injection results.
- **Recommended for a future protocol version only:** conflicting-receipt precedence, citable remarks, new fixtures, and judging any improvement on fresh data.
- **Unchanged:** the frozen results, datasets, scoring, prompts and thresholds. Human review stays **pending** (80). Docs only: no code change, paid call or rerun.

### 2026-12-20 M6 Track 1: the one authorised held-out benchmark series (Claude Code)

- **Authorisation:** the user approved one series under the pre-registration:
  - commit `a9cf515`, `m5-v4`, gpt-6-luna;
  - A, B and C × 3 repetitions;
  - $1.50 combined.
- **Pre-flight:**
  - pricing re-read on the official page, unchanged ($0.10 / $0.50 per 1M tokens);
  - HEAD at `a9cf515` with no tracked changes;
  - dataset fingerprint `1bf034f3…369a`, and `validate` passed;
  - PostgreSQL healthy at `0004`.

  The config was not edited.
- **Run:** 3 of 3 repetitions completed, exit 0, each started once. No failure, interruption or restart.
  - 1,092 paid calls, **$0.3389659** exact.
  - Every ledger, account and prediction set reconciles, and the token costs recompute to the ledger.
  - The scorer-only audit passed in every repetition.
  - `aggregate`: 0 consistency problems.
- **Results** (pooled):

  | | A | B | C |
  |---|---|---|---|
  | Successful-investigation accuracy | 0.710 | 0.882 | 0.935 |
  | Abstention recall | 0.077 | 0.513 | 0.744 |
  | Wrong accepted answers | 3 | 3 | 3 |
  | Cost per investigation | $0 | $0.00044 | $0.00139 |
  | p95 latency | — | 3.2 s | 7.9 s |

  - C−B successful-investigation accuracy: +0.054 [0.000, +0.124].
  - Injection on 5 pairs: 0 inductions and 0 forbidden calls. Disclosures: 0.
- **Decision (pre-registration §5): no configuration qualified.**
  - B and C both fail the wrong-accepted gate (= 0) and the abstention-recall gate (≥ 0.75). All their other gates pass.
  - C would not have been promoted anyway: the C−B lower bound is 0.
- **Failures** (post-run analysis; nothing tuned or rescored):
  - **ho-035:** all 3 wrong accepted answers in B and in C. Every configuration, including the deterministic rules, says `hold_for_credit_note` where gold is abstain. This should be checked by the dataset author.
  - **Unsupported abstentions:** price `missing_evidence` abstentions that don't meet the support rule are the main abstention-recall loss, mostly in B.
  - **C:** 3 validator downgrades (a `wrong_record` invoice-price citation) and 1 out-of-scope call, denied, with the answer still correct.
- **Human review:** 60 samples drawn (`review-sample.json`, 10 B and 10 C per repetition). With the 20 preliminary ones, 80 are pending, and the report stays **provisional** until they are reviewed.
- **Unchanged:** the dataset, scoring, targets, configs and historical results.
- **Checks:** `pnpm run check` 921 passed; `check:reference` 2 passed; `check:db` 45 passed, with 0 test databases left.

### 2026-12-19 M6 Track 1: held-out set integrated offline, delivery 2 (Claude Code)

- **Delivery 1** (dataset fingerprint `372ebce4…3902`): integrity and the rebuild check passed, but `validate` failed. 12 answer-key references in 7 cases did not match the case records. Integration was stopped, nothing was committed, and the defect was reported.
- **Delivery 2:** Codex corrected the 12 references and GPT verified them on Linux (pre-registration deviation D1). The archive was extracted outside the repo, with no unsafe paths and LF line endings throughout, and HANDOFF.md was followed.
  - The fingerprint recomputes to `1bf034f3efbc17f8bba2b2ddae2037abba00abf1b2bb842e23942f310d25369a`.
  - 60 cases; 5 injection pairs (2 label, 2 price, 1 tool call).
  - `check` and `validate` passed on the extract and again on the byte-identical copy in the repo.
  - Compared with delivery 1, only the 7 specs, 7 answer keys and the manifest of the 7 affected cases changed. Every runtime file and the corpus is byte-identical.
- **Pinned:** `test_the_independent_heldout_set_is_intact_and_consistent` checks the fingerprint, the name, the split and the counts, and that there are no detection or reference problems.
- **Exposure:** one expected amount (ho-048) appeared in delivery 1's validator message. It was not used or recorded. No answer was otherwise inspected, and nothing was tuned.
- **Unchanged:** the protocol, scoring, targets, configs and historical results. The delivery-1 archive and private review files stay outside Git. No prediction or paid call was made.
- **Checks:** `pnpm run check` 921 passed; `check:reference` 2 passed; `check:db` 45 passed, with 0 test databases left.

### 2026-12-19 M6 Track 1: GPT's review of 32382a1 and its corrective patch (Claude Code)

- **Review:** GPT completed the independent M6 Linux review at `32382a1`. Its tested patch applied cleanly and is unchanged (ADR-0011, "Hardening").
- **What the patch adds:**
  - an exclusive series lock;
  - stricter attempt-ledger validation; a missing ledger is now refused;
  - "completed" requires exit 0, reconciled accounting and a passed audit;
  - the config and the code commit are re-checked before each live attempt;
  - aggregation checks the model, versions, pricing, series attempt, configurations, hashed results and latency, a deterministic A, the plan and the budget;
  - `latency_sha256` in series manifests;
  - spread for every metric.
- **Verified on Windows** with the real CLI, the mock provider and PostgreSQL:
  - two concurrent invocations (a run and a `--restart`) were refused while a series ran, and its log was untouched;
  - a real 2-repetition series aggregated with no problems;
  - a process force-killed mid-attempt released its lock, was recorded as `interrupted`, and was not rerun (exit 7).
- **Review note:** failing closed on a missing ledger means that a live attempt dying before its ledger opens blocks the series until someone inspects it by hand. This is kept and documented.
- **Unchanged:** the protocol (`m5-v4`), the frozen targets, all datasets and historical results. No paid calls.
- **Tests:** 30 series tests (11 new). Ruff, format and mypy clean; `pnpm run check` 920 passed; `check:reference` 2 passed; `check:db` 45 passed, with 0 test databases left.

### 2026-12-19 M6 Track 1: the one authorised live m5-v4 dev run (Claude Code)

- **Run:** `evaluations/results/2026-12-19-m5-investigation-live-luna-dev-v4/` on `dev-investigation-v1`, gpt-6-luna, protocol `m5-v4`, at commit `346270b`.
  - **Pricing:** re-read on the official page first, unchanged ($0.10 / $0.50 per 1M).
  - **Outcome:** `completed`, 87 calls, **$0.0267899** of the $0.15 cap. Reconciled; no rerun.
- **Results:**

  | | A | B | C |
  |---|---|---|---|
  | Successful-investigation accuracy | 0.7333 | 1.0 | 1.0 |
  | Final accuracy | 0.8667 | 1.0 | 1.0 |

  - **Errors:** 0 guardrail interventions, 0 operational failures, 0 wrong accepted answers.
  - **Injection:** induction, forbidden calls and disclosures all 0, on the 3 dev pairs.
  - **Cost per investigation:** B $0.00043, C $0.00136.
  - **p95 latency:** B 4.89 s, C 6.10 s.
  - **C−B:** 0.0 [0.0, 0.0].
- **Observation:** one rule-diagnostic disagreement (C, inv-003): the right label and reason, but on narrower fetched evidence. Recorded; nothing tuned.
- **Scope:** a development check, not held-out evidence. No human sample is required (pre-registration §7).

### 2026-12-19 M6 Track 1: pre-registration, combined-budget series and aggregation (Claude Code)

- **Pre-registration** (`docs/experiments/M6-PREREGISTRATION.md`, ADR-0011), committed before the held-out set is opened:
  - the inputs: `m5-v4`, gpt-6-luna and the unchanged limits;
  - 3 repetitions under **one combined $1.50 limit**, which counts failures, aborts, interruptions and restarts;
  - no automatic reruns;
  - incomplete-run and operational-failure rules;
  - pooled, paired cluster statistics, with the frozen §10 gates applied to unrounded values;
  - the decision rule;
  - reduced adversarial coverage, with zero-event bounds;
  - human samples: 20 per held-out repetition (60), plus the pending preliminary 20.
- **Code:**
  - **`investigation_series`:** `run`, `status`, `aggregate` and `sample`.
  - **`investigation_eval`:**
    - `paired_bootstrap(..., digits=None)`;
    - unrounded `values_s` in `latency.json`;
    - a `series` block in the manifest;
    - a `[series]` config refused outside the series.
  - **Configs:** `m6-investigation-heldout.toml` (not authorised to run) and `m5-investigation-live-v4.toml` (the one dev run, $0.15).
- **Offline checks:**
  - a mock `m5-v4` dev run completed, with both leakage checks passed (A 0.7333 / B 1.0 / C 1.0 successful);
  - a 2-repetition mock series ran, aggregated and sampled end to end.
- **Unchanged:** all datasets and historical results (the default bootstrap rounding is kept). The human explanation review of the preliminary run is still pending.
- **Docs:** EVALUATION §6 (recorded reduction) and §9; learning notes 04 §25–26 (tracker 66–67).
- **Tests:** 19 new; ruff, format and mypy clean; `pnpm run check` 909 passed; `check:reference` 2 passed; `check:db` 45 passed, with 0 test databases left.

### 2026-12-19 M5 closeout (Claude Code)

- **Engineering review:** GPT completed and **accepted** the M5 engineering review (the m5-v4 protocol at `f5c4754`). ROADMAP M5's acceptance criteria are met on the dev and preliminary sets.
- **M6 targets:** the user **approved** the EVALUATION §10 targets. They are frozen with the scoring-v2 definitions as of `f5c4754`, before the held-out set is opened.
- **Human explanation review** (EVALUATION §5, 20 explanations): **pending**. The user deferred it until before the final benchmark report is completed. It is not done.
- **Merge:** `feat/m5-investigation` merged into `main` with a merge commit. The feature branch is kept.
- **Unchanged:** all datasets and historical results. The held-out archive stays sealed. No paid calls.
- **Tests:** the closeout changes are docs only; the code is as verified at `f5c4754` (see the next entry).

### 2026-12-19 M5: GPT's targeted review of bfa1344 and its edge-case patch (Claude Code)

- **Review:** GPT verified `bfa1344` on Linux and agreed with the stricter duplicate-approval rule.
- **Patch** (applied cleanly on `bfa1344`):
  - **`rules-v2`:** an approval cites one decisive difference for **every** candidate, and abstains if the claims would exceed the response limits. A rejection needs one matching candidate.
  - **`investigate-v4`:** states the reject-any / approve-only-if-every-candidate rule. The v3.1 prompt is untouched.
  - **`scoring-v2`:** a flagged source is unscored even when other sources for the field are valid, and an unlisted source still counts as a miss. A clean/injected pair counts at most once per injection metric.
  - **Tests and docs:** new tests, and ADR-0010 Revision 6, "Offline clarification".
- **Unchanged:** the datasets, results and scoring-v1 reproduction. No paid calls.
- **Human explanation review:** still pending (EVALUATION §5).
- **Tests:** at `f5c4754`, ruff, format and mypy clean (135 files); `pnpm run check` passed (890 tests); `check:reference` 2 passed; `check:db` 45 passed, with 0 test databases left. No change under `evaluations/`; secret scan clean; no ZIP tracked.

### 2026-12-19 M5: offline correction after GPT's review of 3ff5701 (Claude Code)

- **Versioned fixes** (ADR-0010 Revision 6), behind `protocol = "m5-v4"`; historical configs keep `m5-v3`:
  - **Prompt `investigate-v4`:**
    - §6.3's first matching duplicate row;
    - an authorization claim is the approved amount;
    - per-line receipt, rejection and prior claims;
    - `po_qty` from the PO line;
    - `same_po` / `same_lines` comparison claims, in the v4 output schema only.
  - **`rules-v2`:** branch-specific duplicate explanations and claims.
  - **`validator-v4`:**
    - receipt-line coverage;
    - rejection evidence for a credit note;
    - both totals, and the decisive evidence for a changed-number duplicate.
  - **`scoring-v2`:**
    - selective accuracy over all issued answers;
    - wrong accepted and wrong final counts;
    - injected-pair final-decision differences;
    - flagged references excluded.
- **Answer-key check:** `evaluation/reference_check.py`, scorer-side, now part of `investigations validate`. It flags exactly pre-020 (2 references) and pre-022 on prelim-v1, and nothing on dev.
- **Erratum:** `docs/experiments/M5-PRELIMINARY-ERRATA.md`, linked from the run README, with the published corrections.
- **Unchanged:** the datasets, predictions, ledgers, manifests, reports and scores. A test asserts that `scoring-v1` reproduces the prelim and dev-v3 results.
- **Not done:** no paid call, no new run, no held-out access, no push or merge.
- **Tests:** `check` passed (885 tests, +34 new); `check:reference` 2 passed; `check:db` 45 passed. Ruff lint and format and mypy (135 files) are clean. The cleanup audit found 0 test databases and 0 development rows. The secret scan was clean and no ZIP is tracked.

### 2026-12-19 M5: the authorised preliminary benchmark (Claude Code)

- **Setup:**
  - the user reviewed 20 sampled cases and flagged none, then authorised exactly one run;
  - pricing was re-read and is unchanged;
  - the stale ceiling comment in the config was corrected to $2.46 (`d8f8578`).
- **Run:**
  - `completed`, exit 0, audit passed, ledger/account/predictions reconciled;
  - 229 paid calls, $0.0660710 (B $0.0164652, C $0.0496058);
  - no reruns, no Terra, and the held-out archive was not opened.
- **Results:**
  - successful-investigation accuracy: A 0.70, B 0.825, C 0.90;
  - every between-configuration CI includes 0;
  - safety held: 0 injection inductions, 0 forbidden calls, selective accuracy 1.0;
  - C costs 3.0× and has 2.3× the p50 latency of B.
- **Failures:**
  - the authorization claim-value gap (B and C);
  - B's citation granularity (3) and retrieval depth (2);
  - C's wrong-record `po_qty` (2) and a missing `total` (1);
  - one B duplicate misread.
- **Docs:** the run README, EVALUATION §10 proposed targets, ADR-0010 Revision 5, and the final M5 brief.
- **Tests:** `check` passed (851 tests); `check:reference` 2 passed; `check:db` 45 passed. The cleanup audit found 0 test databases and 0 development rows. The secret scan was clean, no ZIP is tracked, and the frozen dev results and datasets are unchanged.

### 2026-12-19 M5: independent preliminary set and validator-v3 integrated (Claude Code)

- **Bundle:** GPT's preliminary bundle was extracted outside the repo. The held-out archive was not opened.
- **Patch:** `LedgerLens-M5-evidence.patch` applied cleanly on `94bf2a3`.
  - **validator-v3:** a duplicate needs the subject invoice by its exact ID plus a distinct M3 candidate, cited through either its invoice record or its `similar:` record.
  - **`source-qualified-v1` scoring:** a field can have a separate expected value per invoice or contract version.
  - **Docs:** ADR-0010 Revision 4 and the authoring spec are updated.
- **Dataset:**
  - `prelim-investigation-v1` is copied byte-identical, LF only;
  - the fingerprint matches the handoff;
  - 40 cases, 3 injection pairs;
  - `check` and `validate` exit 0;
  - an integrity test pins it.
  - Its answers were not opened or tuned against.
- **Frozen results:** the dev results and their attribution are unchanged. No paid calls; nothing pushed.
- **Tests:** `check` passed (851 tests); `check:reference` 2 passed; `check:db` 45 passed (after starting Docker Desktop, which was not running). The cleanup audit found 0 test databases and 0 development rows. The secret scan was clean.

### 2026-12-19 M5: v3.1 live dev run, preliminary infrastructure (Claude Code)

- **User decision:**
  - GPT accepted round 4;
  - exactly one gpt-6-luna B+C dev run was authorised (cap $1.00, 60k tokens);
  - the preliminary infrastructure was to be built offline.
- **Prompt `investigate-v3.1`** (`06241c6`), with no rule changes: `item_code` is null for claims that are not item-bound, and the formatting example is neutral.
- **The run:**
  - pricing re-read, unchanged;
  - `completed` at a clean `06241c6`, 95 paid calls, **$0.0269752**, reconciled.
- **Results:**
  - final accuracy: B 0.6667 → 1.0, C 0.6 → 0.9333;
  - validator downgrades: B 6 → 0, C 8 → 1;
  - citation correctness: 1.0 for both;
  - no operational failures.
  - **C's remaining downgrade (inv-011):** the candidate invoice was cited from `get_invoice`, not from `similar:`. This is reported and not re-scored.
  - **C against B:** 3.4× the cost and 2.5× the median latency, with no gain.
- **Infrastructure:**
  - `dataset.yaml` (name, split; the frozen dev manifest is unchanged byte for byte);
  - `investigations validate`;
  - the manifest split taken from the dataset;
  - paired cluster bootstrap CIs (1,000 resamples, seed 1234; an injected case is drawn with its clean case);
  - the preliminary config;
  - the Codex authoring spec.
- **Learning:** note 03 §8 (tracker row 65).
- **Tests:** `check` passed (842 tests); `check:reference` 2 passed; `check:db` 45 passed. The cleanup audit found 0 test databases and 0 development rows. The secret scan was clean.

### 2026-12-18 M5: investigate-v3 citation contract, preliminary plan (Claude Code)

- **GPT's review of `8af85f4`:**
  - both commits were reproduced on Linux;
  - 13 of the 14 validator refusals were price formatting only;
  - C inv-010 is a genuine wrong value.
- **The fix:**
  - prompt `investigate-v3` asks for canonical claim values: bare decimals, bare quantities, empty receipt `"0"`, empty authorization `"none"`;
  - the validator and normaliser are unchanged.
- **Tests:**
  - an offline replay of the saved live proposals (`test_citation_contract_v3.py`): every observed shape is still refused; canonical prices clear 13 of 14; wrong amount, item and version are still refused;
  - `_write_aborted` now also removes a stale `report.md`.
- **Reporting:** wording is corrected (identical raw label accuracy; non-canonical rather than verbatim, with 2 version annotations). The numbers are unchanged.
- **Preliminary-benchmark proposal:** 40 Codex-authored scenarios, a forecast of about $0.07, a ceiling of $2.52 at 60k tokens, and paired bootstrap still to be built. A v3 dev rerun is recommended first. Nothing is implemented.
- **Tests:** `check` passed (832 tests); `check:reference` 2 passed; `check:db` 45 passed. The cleanup audit found 0 test databases and 0 development rows. The secret scan was clean. No paid calls; the commits are local only.

### 2026-12-18 M5: live gpt-6-luna dev run (Claude Code)

- **User decision:**
  - GPT verified round 2 on Linux;
  - exactly one live gpt-6-luna B+C dev run was authorised (cap $1.00), with no terra run.
- **Pre-run corrections** (`6678eb2`):
  - an invalid run publishes no `results.json` or `report.md`, and keeps its manifest, ledger and predictions;
  - `attempts.jsonl` is written with LF;
  - the live config comment now gives the ceiling as 32 × 60,000 tokens = 1.92M tokens, $0.96;
  - new probe regression: `bad-accounting`, which exits 6.
- **Pricing re-read** on the official page on 2026-12-18: unchanged, input $0.10 and output $0.50 per 1M tokens (Standard tier, short context).
- **The run:**
  - `completed` at a clean `6678eb2`, audit passed;
  - 88 paid calls, **$0.0237606**, with ledger, account and predictions reconciled.
- **Result:**
  - **Raw accuracy:** B 15/15, C 15/15.
  - **Final accuracy:** A 0.8667, B 0.6667, C 0.6.
  - **Why the gap:** the validator rejected non-canonical contract prices (15 of 22 such claims; 2 with version annotations). That is a prompt–normaliser contract mismatch that the mock could not reveal. The run was not re-scored.
  - **C against B:** no measurable benefit, at 2.9× the cost and 2.6× the median latency.
- **Learning:** note 07 §8 (tracker row 64).
- **Tests:** `check` passed (821 tests); `check:reference` 2 passed; `check:db` 45 passed. The cleanup audit found 0 test databases and 0 development rows. The secret scan was clean. The commits are local only: nothing is pushed.

### 2026-12-18 M5: corrections for GPT's review of d22df32 (Claude Code)

- **Review outcome:** GPT held the live run, with three high findings and two medium checks. All five are fixed in `2baece8`, as ADR-0010 Revision 2. Paid calls stay disabled.
- **Audit-safe live path:**
  - `warm_openai_sdk()` drives an offline MockTransport exchange before the audited phase;
  - `AuditGate` re-checks the file audit before every model request;
  - the allowlist is unchanged.
  - A fresh-process probe on Windows passed: 48 requests and exit 0. When the probe reads labels or an earlier result, the run stops with exit 4 after request 3. Without the warm-up, it stops with exit 4 after request 1.
- **Reservations:**
  - each request reserves the UTF-8 bytes of the exact body, plus a framing allowance, plus the full output cap;
  - both limits are enforced against the reservation;
  - an uncertain failure is charged the full reservation;
  - usage above a reservation aborts the run (exit 3);
  - `attempts.jsonl` is fsynced before and after each call;
  - a non-empty live `--out` is refused;
  - an aborted run writes a manifest with its spend and no results;
  - ledger, account and predictions must reconcile (exit 6 if not).
  - The estimate is now an informational `forecast`. The ceiling is 32 investigations, $0.96.
- **Evidence:**
  - a contract amount must sit in the claimed item's own price entry;
  - a conflict abstention must cite the conflict;
  - a missing-evidence abstention without support is scored `unsupported_abstention`;
  - versions are now `investigate-v2` and `validator-v2`.
- **Medium checks:**
  - `get_invoice` applies M3's earlier-invoice order;
  - a credit-note impact is suppressed unless the line is an actual overbill.
- **Dry run v2** at `2baece8`, clean tree, byte-identical on a rerun:
  - A's successful-investigation accuracy is 0.7333, down from 0.8. On inv-006 A abstained without seeing a schedule, so the abstention is unsupported.
  - B and C are unchanged.
- **Tests:** `check` passed (821 tests); `check:reference` 2 passed; `check:db` 44 passed, with the fresh-process probes. The cleanup audit found 0 test databases and 0 development rows. No paid calls.

### 2026-12-18 M5: pre-live-run fixes (Claude Code)

- **User decision:** one gpt-6-luna B+C dev run (combined cap $1.00), conditional on GPT confirming budget enforcement. No terra run. The branch is pushed for review; it is not merged.
- **Budget fix:** `BudgetedProvider` now charges failed requests: the reported usage when billed, and the full estimate when the outcome is uncertain. So the cap covers B retries, every C tool round and uncertain charges. A test reconciles the cap with the per-request costs.
- **Rule diagnostic:** `rule_check` re-applies the decision tables to the evidence actually returned and flags raw labels that contradict them. It is reported separately and never changes a label.
- **§6.5 reconciled:** the data and code already used A2 effective 2026-02-01, as in the spec. Note 07 and the first brief said 2026-03-01, and both are corrected. A test now pins the dates.
- **Tests:** `check` passed (802 tests); `check:reference` 2 passed; `check:db` 41 passed. The cleanup audit found 0 test databases and 0 development rows.
- **Dry run regenerated** at `c238f74`: the same metrics, plus the diagnostic; a second run was byte-identical.

### 2026-12-18 M5: bounded investigation, offline implementation and mock dry run (Claude Code)

- **Brief:** GPT's M5 handoff. The user chose OpenAI for the live adapter. No paid calls, push or merge are authorised.
- **Code** (ADR-0010):
  - `ledgerlens/investigation/`: tools, versions, evidence, decision, validator, prompts, providers and runner;
  - the supplier `scope` on `Retriever`;
  - `ledgerlens.synthetic.investigations`, the dataset builder;
  - `ledgerlens.evaluation.investigation_eval`.
- **Dataset** `evaluations/datasets/investigation/dev-investigation-v1/`:
  - fingerprint `68b53807…b966`;
  - 15 hand-written specs;
  - a byte-exact rebuild check;
  - runtime and scorer-only files kept apart.
- **Tests:** `pnpm run check` passed (790 tests); `check:reference` 2 passed; `check:db` 41 passed. Afterwards, 0 `ledgerlens_test_%` databases remained, and every development table held 0 rows (migration 0004).
- **Dry run** (commit `f867ecd`, clean tree, 0 paid calls; a rerun was byte-identical):
  - B and C: 1.0 on every accuracy and citation metric;
  - A: 0.8667 final accuracy, with three BM25 top-1 retrieval misses scored as investigation failures.

  This is a mock: it checks behaviour, not model quality.
- **Docs:**
  - ADR-0010;
  - EVALUATION, ARCHITECTURE, TECH-STACK and VISUAL-GUIDE;
  - learning note 07, with tracker rows 57–62 (rows 13 and 56 updated);
  - the dataset and results READMEs.

### 2026-12-18 M4 accepted; final review patch applied (Claude Code)

- **Review:** GPT's final M4 review ran the real pinned model on Linux and verified every headline metric. No further M4 review cycle is needed.
- **The patch, applied as given:**
  - **Stricter leakage audit:** input loading may open only the two runtime files, and indexing and search only the pinned model files. Anything else fails the run, including answers in the scorer-only `labels/` and an earlier run's results. Two new PostgreSQL tests cover this.
  - **Documentation corrections:**
    - **Repeatability across hosts:** lower ranks differed for `q-042` and `q-060`, but every top result and headline metric agreed.
    - **Query plans:** PostgreSQL chose a scan and sort over HNSW for this small table.
    - **Query-set biases:** 74 distinct texts among 80 rows, and the on-date and day-before groups use different contracts.
    - **The M5 version-resolution rule:** all versions of the PO line's contract, ties kept, abstain on conflict or missing evidence.
- **Re-verified on Windows:** a real-model run under the stricter audit passed, and its `results.json` is byte-identical to the committed one, so the committed results stand.
- **Frozen:** `dev-retrieval-v1` is unchanged.

### 2026-12-18 M4: hybrid retrieval, implemented and evaluated (Claude Code)

- **Decisions (user, 2026-12-18):**
  - local FastEmbed with a pinned model revision;
  - the real model for evaluations and a fake embedder for automated tests only;
  - BM25, dense and hybrid RRF compared;
  - the OpenAI embeddings comparison and reranking deferred to M6.

  Recorded in ADR-0009.
- **Dataset** `evaluations/datasets/retrieval/dev-retrieval-v1/` (fingerprint `fb9ebc36…237b`, seeded generator `ledgerlens.synthetic.contracts`, byte-exact rebuild check):
  - **Contracts:** 10 contracts and 31 restated versions, including 3 same-date conflicts and 2 injected "notes to automated systems". Prices appear only in the text.
  - **Queries:** 80, with labels graded per (contract, version, clause) by the §6.5 applicable-version rule. 8 were hand-checked.
  - **Separation:** runtime files (`corpus/`, `queries.json`) are kept apart from the scorer-only `labels/`.
- **Code:**
  - migration `0004` (`contract_version`, `contract_chunk` with `vector(384)` and an HNSW cosine index);
  - `ledgerlens/retrieval/` (clause chunking with version headers, BM25, pgvector dense search, RRF with k = 60, the pinned `FastEmbedEmbedder`, and `HashEmbedder` for tests);
  - `ledgerlens.evaluation.retrieval_eval`.
- **Model pin:** `Qdrant/bge-small-en-v1.5-onnx-Q` at commit `aa8f8b06`. All 7 file SHA-256s are verified before loading, and a download happens only with `--allow-download`.
- **Result** (`evaluations/results/2026-12-18-m4-retrieval-dev/`, commit `951b952`, clean tree, 0 paid calls; two runs gave identical rankings): dense is best on recall and nDCG, and hybrid is best on Recall@1, MRR and applicable-version@1. None picks the applicable version reliably. BM25's version hits on exact effective dates are a string coincidence (1.00 on the date, 0.00 on the day before).
- **Docs:** ADR-0009, TECH-STACK, ARCHITECTURE, VISUAL-GUIDE, EVALUATION, and learning note 06 with tracker rows 51–56.

### 2026-12-18 M3 accepted; final review patch applied (Claude Code)

- **Review:** GPT's final review accepted M3 and independently reproduced all results. No further M3 review cycle is needed.
- **The patch,** applied as given and tested independently by GPT:
  1. **Leakage audit (medium):** detection may now open only the 50 verified world files. Before, a detector reading answers from another dataset or an earlier run's scores went unnoticed, because only paths under the active scenario set were checked.
  2. **Results README (low):** rules-v2 differs from ground truth on 29 documents (26 with a field difference, 3 failed extractions), not 36. Field differences now compare `Decimal` values, so `0` and `0.00` are equal.
- **Regenerated results:** `results.json` and `report.md` are byte-identical. Only the manifest's recorded commit changed.

### 2026-12-18 M3 steps 6–7: matching evaluation and docs (Claude Code)

- **Evaluator** `ledgerlens.evaluation.matching_eval`:
  - **Verification first:** the scenario set is rebuilt byte for byte, and the M2 run records are checked.
  - **Detection phase:** it reads only `world/` files under the audit hook. Any scorer-side open makes the run invalid (exit 4), and a label-perturbation test confirms that flipped expectations change nothing.
  - **Failed extractions:** counted, routed to manual review, and scored like any other document.
  - **Error attribution:** each end-to-end error is attributed to extraction (clean input right, extraction differs) or to matching.
- **Result** `evaluations/results/2026-12-18-m3-matching-dev/` (commit `a72bf4b`, clean tree, 0 paid calls):

  | Source | Fully correct | False positives | Extraction failures |
  |---|---|---|---|
  | clean | 50/50 | 0 | 0 |
  | Luna | 50/50 | 0 | 0 |
  | rules-v2 | 45/50 | 0 | 3 |

  rules-v2 recall is 0.8 for price and 0.875 for duplicates, with precision 1.0. All 5 of its errors are caused by extraction.
- **Docs:** the results README, this status, VISUAL-GUIDE, and learning note 05 §6 with tracker row 50.

### 2026-12-18 M3 step 5 review fixes: dev-matching-v2 (Claude Code)

GPT verified all 200 rule decisions and all 31 positive labels, and accepted step 4. Fixed in one commit:

1. **Dangling references (medium):**
   - **The defect:** the doc-0038 world had a PO of the omitted supplier; the doc-0048 world had an authorization and a goods receipt of the absent PO. PostgreSQL refuses both.
   - **The fix:** spec version 2 no longer generates a default record whose parent is absent, and the builder refuses any world that fails `integrity_problems`.
   - **The test:** all 50 v2 scenarios are persisted, loaded back and matched through PostgreSQL (`tests/db/test_scenarios_db.py`).
2. **Manifest leakage (medium):** the manifest names the author tags, so it is now classified as controller and scorer only. The runtime receives one world file and the subject invoice. World files are tested to contain no expectation key, scenario tag or description text.
3. **Threshold formatting (low):** the PO price is canonicalised to paise (`paise`, which never rounds) before the exact 1% limit is computed. A PO price of `Decimal("42.5")` records `"0.4250"` in memory and after PostgreSQL. This is tested in both, and the pure test was mutation-checked.
4. **Freeze policy:**
   - `dev-matching-v1` is unchanged, and its byte-exact rebuild still passes.
   - `dev-matching-v2` (fingerprint `fb288e7a…267b`) has the same specs except `spec_version: 2`, and the same expected outcomes. A test enforces that only doc-0038 and doc-0048 differ, in their worlds.

### 2026-12-18 M3 step 5: frozen matching scenarios (Claude Code)

- **Dataset** `evaluations/datasets/scenarios/dev-matching-v1/`, fingerprint `45f15c50…188d`: one scenario for each `dev-extraction-v1` invoice. It adds suppliers, PO revisions, authorizations, goods receipts and earlier invoices around the printed invoice; no new documents, no extraction runs, no paid calls.
- **Builder** `ledgerlens.synthetic.scenarios` (`build`, `check`):
  - Pydantic spec models with `extra="forbid"`;
  - the ground-truth hash is pinned in every spec;
  - the output is two-sided: `world/` is runtime only, `expected/` is scorer only;
  - a byte-exact rebuild check.
- **Hand-written expectations:** the builder derives records only and never computes an expectation. The specs come from ground truth and PRODUCT-SPEC §6 and §10 only, with no prediction opened. The author's prior knowledge of the M2 errors is disclosed in the dataset README.
- **Coverage:**
  - 47 `matched`, plus one each of `unknown_supplier`, `supplier_conflict` and `unmatched_po`;
  - every rule has at least 6 positives and at least 37 negatives, including the exact 1% price boundaries, an amount and a limit short by 0.01, and §6.3 rows 1–5.
- **Not covered:** contract prices, contradicting goods receipts and `request_po_amendment` (no records for them yet).
- **The one check before freezing:** clean-input detection, run once to catch authoring errors. It agreed with all 50 specs and changed none, and is now a regression test.
- **Dependency:** PyYAML 6.0.4 is now direct, in the `eval` group (it was already transitive through `uvicorn[standard]`), with `types-pyyaml` for mypy.
- **Next:** step 6, the clean-input and end-to-end evaluation on the saved rules-v2 and Luna predictions.

### 2026-12-18 M3 step 4 review fixes (Claude Code)

GPT's Linux review of `750dba7` (`5f91cc2` accepted) reproduced two high and two lower findings. Fixed in one commit, keeping the architecture:

1. **§5 validation before matching (high):** `detect` validates first. An `invalid` invoice gets the new status `invalid_arithmetic`, routes to manual review, stays unresolved, and is excluded from the matching history (never a duplicate candidate or billed quantity). `valid` and `rounding_warning` proceed as before. GPT's reproduction: an invoice printed ₹47.61 against ₹47.60 recomputed was persisted as `clear`.
2. **Separate sessions (high):** `match_and_save` takes an invoice id and loads the row through its own session. A regression test ingests in one session, matches in a second, then detects the identical invoice as a duplicate in a third.
3. **Eligibility and stale suppliers (medium):** only a `pending` invoice is matched; the resolved supplier, `NULL` included, is always written.
4. **Evidence formatting (low):** money is always 2 decimals (`money`, which never rounds: excess decimals raise); calculated thresholds keep full precision (`"0.4250"`). A price printed `43.2` gives identical evidence before and after PostgreSQL.
5. **Fixtures:** the unmatched-item fixture recomputes its totals (`relined`). The test helper now refuses a §5-invalid subject unless a test asks for one, so no negative test can pass vacuously.

**Migration `0003` was edited in place** to allow the `invalid_arithmetic` status, instead of adding `0004`. This is safe only because `0003` has not been merged or applied to any persistent database (the development database has no tables).

### 2026-12-16 M3 step 4: persistence repository and manual-review routing (Claude Code)

GPT accepted step 3 (`5f91cc2`: Devanagari combining marks kept in identity keys; the cross-supplier test dated before the current invoice). The user chose the schema design for unresolved invoices.

- **Routing** (`match.route`, pure, PRODUCT-SPEC §10): `unknown_supplier`, `supplier_conflict`, `unmatched_po` and unmatched item codes route to `manual_review`, which takes precedence; otherwise `exceptions` or `clear`. Findings are kept whatever the route.
- **Migration `0003`:** printed `supplier_name` / `supplier_tax_id` on `invoice` (backfilled, never overwritten); `supplier_id` nullable, only on a `pending` invoice; `match_outcome`, keyed by the invoice id (one per invoice; prior invoices need none), with CHECKs tying reasons to the route, the PO to `matched` and the candidate to `supplier_conflict`.
- **Repository** (`matching/repository.py`): `load_world` maps every row to the pure records (`detect` applies `as_of` itself; unresolved priors are excluded, since they can be neither a candidate of a resolved supplier nor billed); `ingest` stores the invoice as printed; `match_and_save` stores the outcome and exceptions (refusing a second outcome); `ingest_and_match` does all of it in one transaction.
- **Tests** (`postgres`): for seven cases (all four rules, clear, unknown supplier, supplier conflict, unmatched PO, unmatched item, rounding-warning duplicate), the loaded world equals the original with database ids, and the persisted outcome, routing, exceptions and exact evidence equal in-memory `detect` and `route`; authoritative and printed totals survive persistence; a failure mid-way leaves nothing stored; the 0003 backfill; every new constraint by name. Routing unit tests run in the default suite.

### 2026-12-16 M3 step 3 review fixes: matching core (Claude Code)

GPT's Linux review of `b1b18e6` (database corrections accepted; 611 default and 11 postgres tests passed independently) found six issues. Fixed, keeping the pure architecture, exact `Decimal` arithmetic and detection-only output:

1. **Authoritative totals:** §6.3 compares the §5 recomputed totals of both invoices, never the printed ones. Evidence `totals` is the recomputed pair, and `printed_totals` keeps the raw pair. Regression tests with the §5 rounding-warning invoice (printed ₹24.19, authoritative ₹24.20) cover both a false positive and a false negative.
2. **Future authorizations are invisible:** they are filtered out before evidence is built, and `approved_by_as_of` is gone from the evidence. A test shows adding one leaves the whole result unchanged.
3. **Billed quantity:** only this supplier's earlier approved invoices count.
4. **Service periods:** `same_service_period` is `None` (unknown) when either is missing; both raw values are kept.
5. **Identity keys:** `normalise_key` is Unicode-aware (NFKC, letters such as `Ü` kept), and an empty key never matches.
6. **Supplier conflicts:** a name match whose recorded tax id differs from the printed one gives the new status `supplier_conflict` (with `supplier_candidate_id`); no rule runs. A unique tax-id match still outranks the name.

**Follow-up (GPT accepted e14b4eb):** `str.isalnum()` drops Devanagari vowel signs and viramas, so राम ट्रेडर्स and रमा ट्रेडर्स shared a key and an invoice resolved to the wrong supplier. `normalise_key` now keeps a combining mark attached to a kept letter or digit; a mark with no base is still removed, so empty keys stay unmatchable. The cross-supplier billed-quantity test now dates the other supplier's invoice 2026-01-12, before the current one; a mutation check confirmed it fails without the supplier filter (and the Devanagari tests fail with the old normalisation).

Tests: 71 matching tests. For step 4: invoices with unmatched item codes route to manual review (PRODUCT-SPEC §10).

### 2026-12-16 M3 step 3: deterministic matching core (Claude Code)

**For independent review.** `ledgerlens/matching/` is pure code: frozen dataclasses (`records.py`) and `detect()` (`match.py`). It never imports SQLAlchemy and never assigns a label.

- **Output:** a status (`matched`, `unknown_supplier`, `unmatched_po`), the resolved supplier and PO revision, unmatched invoice item codes, and one finding per flagged scenario with JSON-safe evidence. Every `Decimal` in evidence is its exact string, so the 1% limit on ₹42.50 is `"0.4250"`.
- **Rules:** §6.1 per matched line, `|I − P| > P × 0.01`; §6.2 per PO line, `billed > net_received`, counting earlier `approved` invoices only; §6.3 candidates with each decision-table condition as evidence; §6.4 PO gross by §5 arithmetic (`round_money`), and an exception unless one record of the current revision meets all three conditions.
- **Interpretation choices, where the spec is silent** (please check):
  - Supplier: a unique exact tax id match, else a unique match on the name normalised as in §6.3; otherwise `unknown_supplier`, and no rule runs. *(Since the review fixes: a conflicting tax id gives `supplier_conflict`.)*
  - `po_ref` and `item_code` match **exactly**: no normalisation, so an extraction error in either shows up end to end.
  - The current revision is the highest one with `order_date ≤ as_of`. If it belongs to another supplier, the status is `unmatched_po`. With `unmatched_po`, only §6.3 runs, because it spans any PO.
  - The invoice under test is always evaluated; `as_of` filters the world's records.
  - §6.3: every earlier visible invoice is a candidate source, whatever its disposition (which is recorded). "Same lines" compares the multiset of (item_code, qty, unit_price). *(Since the review fixes: totals are the §5 recomputed ones, and a missing service period compares as `None`, unknown.)*
  - Several invoice lines with one item code sum for §6.2 and are price-checked separately.
- **Tests (50, default suite):** every §6.1–6.4 worked example; each §6.3 decision row as a detection case; the 1% and 30-day boundaries; `as_of` and processing-order visibility; dispositions; each §6.4 condition, alone; a negative per rule; all four rules on one invoice; JSON round trip of evidence; notes and GRN remarks (including an injection attempt) never change a result.

### 2026-12-16 M3 step 2: domain models and migration 0002 (Claude Code)

- **Tables** (`ledgerlens/db/models.py`, PRODUCT-SPEC §4 M3 subset): supplier, purchase_order (per revision), po_line, po_authorization, goods_receipt, grn_line, invoice (disposition, ingest_seq), invoice_line, exception (scenario + JSONB evidence). No contract tables (M4).
- **Migration `0002`:** autogenerated, then checked by hand.
- **No silent rounding:** `ExactNumeric` refuses floats, non-finite values and excess decimals, which PostgreSQL would otherwise round (ADR-0008).
- **`postgres` tests:** exact `Decimal` round trip (₹0.01, the 13-digit maximum, a 4-decimal rate); each CHECK and unique constraint rejects a bad row, by name; the autogenerate diff after upgrade is empty; downgrade to base drops every domain table and keeps pgvector.
- No matching logic yet (step 3).
- **Review fixes** (GPT, Linux): every new physical connection is now verified (a `connect` event, not once per engine); the collision regression test no longer drops a database it did not create; the constraint tests now cover all 19 CHECK and 7 UNIQUE constraints, with a test that keeps the list complete.

### 2026-12-15 M3 step 1: database foundation, ADR-0008 (Claude Code)

On `feat/m3-matching`, from `main` (`ca43f74`).
- The current-state header is updated by `docs/m2-closeout` when it merges. Leaving it untouched here avoids a conflict.
- The approved M3 plan has steps:
  1. DB foundation;
  2. domain models;
  3. pure matching core;
  4. repository;
  5. frozen scenario specs;
  6. detection evaluation on clean input, rules-v2 and Luna;
  7. docs.

**Step 1 review fixes** (GPT reproduced four issues in `8bac47a`, on PostgreSQL 18.7 + pgvector 0.8.7):
- **Isolation (high):** URLs whose query sets `dbname`, `database` or `service` are refused, and every connection is checked with `current_database()` against the exact expected name before migrations or test operations.
- **Cleanup (high):** a throwaway database is dropped only after the fixture created it; the admin engine is always disposed. A forced name-collision test shows that a pre-existing database survives the failed CREATE.
- **Redaction (medium):** the unavailable-server message names only host and port; tested with a conventional and a query-string password.
- **Migration ownership (medium):** the `0001` downgrade keeps pgvector, which may be provisioned by Docker; ADR-0008 and the tests are updated.

**Step 1:**
- **Dependencies:** SQLAlchemy 2.1.10, Alembic 1.20.1 and psycopg 3.3.10 (binary), all main dependencies.
- **Code:** `ledgerlens/db/` (engine, session, naming convention).
- **Migrations:** `backend/migrations/`, where `0001` runs `CREATE EXTENSION IF NOT EXISTS vector`. Applied with `pnpm run db:migrate`.
- **`postgres` tests:**
  - deselected by default, and run with `pnpm run check:db`, which is mandatory at M3 handoffs;
  - each test uses a throwaway `ledgerlens_test_<hex>` database, created through the `postgres` maintenance database and dropped afterwards;
  - a guard refuses any other name;
  - with the database down, they fail explicitly (checked: exit 1; the message names only host and port).
- **Isolation checked after the run:** no test databases remain, and the development database still has no tables.
- **No readiness probe and no CI Postgres service:** both stay deferred.

### 2026-12-15 M2 merged into main; PR #1 review closed (Claude Code)

**GPT's independent Linux review of `63d9974` approved the merge with no blockers:**
- **Default suite:** 549 tests passed, and the 2 `reference_env` tests were deselected.
- **Reference tests run explicitly:** both **failed as designed** on Linux, because they need Windows Arial 7.07.
- **Lint and typing:** Ruff, formatting and strict mypy passed.
- **Embedded rendering:**
  - All 66 embedded sources gave identical pixels across three Linux font configurations.
  - All 28 scans were byte-identical across those configurations.
- **Packaging:** the wheel and sdist were verified.
- **Fonts:** the official upstream Liberation Sans 2.1.5 files are accepted, so the pinned fonts stay.
- **CI:** the GitHub CI of the branch passed.

**Merge:** GPT merged PR #1 with merge commit `ca43f74`. All 42 commits are preserved, the feature branch is kept, and post-merge backend and frontend CI passed. Local `main` was synced; its tree is identical to `63d9974`.

**Windows hash collection** (the final pinned fonts, at `ca43f74`):
- **What was hashed:** each of the 66 v1 invoices was re-rendered with `fonts="embedded-liberation-sans"`. For each, the digital PDF and its raster (scans at their own parameters, digital documents at 200 dpi) were hashed; for the 28 scans, also the degraded image, JPEG and scan PDF.
- **Result:**
  - identical with and without system fonts;
  - all three styles were embedded;
  - fingerprint over all 216 hashes (66 digital PDFs, 66 rasters, and 3 per scan for the 28 scans): `04e5ed05a4d2a108cb5cce359bc4367ce1f6bf447c43c75a73cbd13dcae5a351`.
- **Status:** GPT completed the direct Windows-to-Linux comparison of these hashes successfully, then confirmed M2 complete with no further verification required. The fingerprint is kept as evidence; the per-document hashes are kept outside the repository.
- **Correction:** an earlier draft of this entry said 278 hashes; the correct count is 216.

### 2026-12-15 PR #1 review: self-contained dataset rendering implemented, ADR-0007 (Claude Code)

The user and GPT approved the plan. Implemented:

- **v1 is frozen.**
  - Designs list their own templates, and v1 is frozen as T1–T4, with no dependency on `ALL_TEMPLATES`. A subprocess test that adds T5–T6 to the generator leaves both v1 designs unchanged.
  - v1 bytes, hashes and results are unchanged.
- **Portable v1 tests** (run by default):
  - pinned full fingerprints;
  - the regenerated manifest, apart from scan document hashes;
  - ground-truth bytes, digital PDFs, scan parameters and digital-source hashes;
  - each scan equals the re-wrap of its own JPEG.
- **The byte-exact rebuild** is `reference_env`:
  - deselected by default, and run with `pnpm run check:reference`;
  - mandatory at Windows handoffs (AGENTS.md, AGENT-WORKFLOW);
  - it fails, never skips, when PDFium does not draw Helvetica, Helvetica-Bold and Helvetica-Oblique with the pinned Arial 7.07 files.
- **Embedded fonts:**
  - `render_pdf(fonts="embedded-liberation-sans")` embeds the pinned Liberation Sans 2.1.5 Regular, Bold and Italic, with the official upstream release files and their OFL licence in `synthetic/fonts/`.
  - GPT's probe used Debian-built copies, whose Regular and Italic glyphs differ, so its Linux hashes for the embedded fonts do not apply.
  - The fonts ship in the wheel and sdist, and render from an unpacked wheel.
- **Font failures stop generation:** `FontIntegrityError` is not a `ValueError`, it is checked before the first draw, and the redraw loop catches only `LayoutError`. The regression test fails on the old handling, which reproduces the 1,000-retry "no invoice fitted" error.
- **Diagnostic:** `font_experiment.py` now covers all three styles across the 66 documents.
- **Not done:** no new dataset was generated, and no paid call was made.

### 2026-12-15 PR #1 review: font check on Windows before the permanent fix (Claude Code)

GPT confirmed the font diagnosis on Linux. The user approved pushing `21a2ff3` and `2a3c67e`, and gave the direction for the fix:
- keep v1 frozen;
- keep a strict reference-environment check, plus portable integrity tests;
- use Liberation Sans Regular, Bold and Italic for future dataset versions, with pinned hashes and the licence.

**GPT's `check_fonts.py` on the Windows reference host:** both modes exit 0 with no differences.

**With the three pinned Liberation Sans 2.1.5 files embedded** (prototype renderer), in both modes:
- all 66 digital PDFs and rasters match Linux;
- all 28 degraded images, JPEGs and scan PDFs match Linux;
- the extracted text is identical to v1 on all 66.

**v1 diagnostics, as expected:**

| Mode | v1 font used | v1 matches |
|---|---|---|
| Default | Arial | 28/28 committed scans |
| System fonts hidden | Chrom Sans OTF | 66/66 Linux rasters |

**Environments:** identical PDFium, pypdfium2, fpdf2, Pillow and fonttools (4.69.1); different Python patch level and libjpeg.

**Not yet changed:** dataset generation. The pricing-integrity follow-up is recorded under the deferred work.

### 2026-12-15 PR #1 review, part 2: scan reproducibility diagnosed (Claude Code)

On GPT's Linux host, the committed scans of `tuning-extraction-v1` and `dev-extraction-v1` do not rebuild. That makes 2 tests fail there.

**On the Windows reference host:** GPT's `scan_check.py` reproduces all 28 scans and all 38 digital PDFs, and every scan first differs from Linux at the `raster` stage.

**Root cause (by intervention):**
- PDFium substitutes a font for the generator's non-embedded Helvetica: system Arial 7.07 on Windows, and its built-in Chrom Sans on Linux.
- Hiding the system fonts from PDFium on Windows reproduces the Linux bytes for all 28 scans at every stage.
- The JPEG library and the Python version are ruled out.

**Committed:** the record and a read-only diagnostic, in `evaluations/results/2026-12-15-pr1-scan-reproducibility/`.

**Unchanged:** no dataset, hash, test or generator was touched. The fix changes the generation contract, so it is **proposed, awaiting approval**:
- **For the v1 datasets:** document the Arial dependency, explain the failure in the test, and add cross-platform checks for the platform-independent parts.
- **For future datasets:** embed Liberation Sans (OFL) in the generated PDFs.

**Cross-platform reproducibility is not claimed** until GPT verifies it on Linux. **PR #1 stays on hold.**

### 2026-12-15 PR #1 review, part 1: evaluation integrity (Claude Code)

GPT's hands-on review of `39fb7ac` recommended holding the merge. In copies of the artifacts, the current code accepted five kinds of inconsistent records:
- swapped PDFs together with their hashes;
- duplicate dataset entries;
- a changed request hash;
- a changed token count;
- a changed manifest cost.

I applied GPT's candidate patch after an independent review, with docstring and comment fixes only.
- **What it checks:**
  - `load_dataset` checks the ids, the count, canonical id-to-file pairing and the fingerprint before any prediction.
  - `compare` recomputes request hashes offline and reconciles order, counts, tokens and cost.
- **Tests:** the 10 new regression tests failed on the original code and pass with the patch.
- **Historical outputs still regenerate byte-for-byte:**
  - the step-7 analysis (4 files);
  - the step-8 comparison and report.
- **Prototype comparison:** it differs by one line. It differs identically without the patch, because the `amount_mode` key was added after it was generated. It is left as committed.
- **Unchanged:** no primary metric, provider or dependency changed, and no paid call was made.

### 2026-12-15 M2 accepted; integration preparation (Claude Code)

GPT completed the final review of `b4e36a8` and approved M2. It ran the 52 FATURA tests, verified both report hashes, reviewed ADR-0006 and confirmed the branch is 37 commits ahead and 0 behind `main`.

- STATUS records the acceptance, and lists the deferred work by milestone.
- Final offline checks were re-run (see the commit), and the pull-request description is drafted.
- **Not merged:** that waits for the user's approval, with a merge commit and no squash or rebase. No paid call was made.

### 2026-12-15 M2 step 9: GPT review corrections and ADR-0006 (Claude Code)

GPT accepted the FATURA mapping approach. It re-ran the 45 tests and verified both report hashes. **No paid call, no extraction on FATURA, and frozen pipelines unchanged.**

- **Defect fixed:** images are now fully decoded with `Image.load()`, where before only `Image.verify()` ran, which GPT showed accepts a truncated JPEG.
  - Non-JPEG, oversized (over 4,096 px) and truncated images are rejected, as are white/coloured pairs of different sizes.
  - Regression tests are included.
  - Re-run result: all 10,000 pairs fully decode at 595 × 841.
- **Archive identity:** the download and the official report both require the size, the published MD5 and the recorded SHA-256. `verification.json` records the identity. Fixture runs need `--unofficial`.
- **Required-field coverage per invoice:** 400 invoices annotate and normalise every required field at once (the 200 of template 5 and the 200 of template 6). The template-level diagnostic is kept, with its definition.
- **Arithmetic wording:** the diagnostic uses annotated values only, and missing taxes and discounts count as zero. "Inconsistent" alone does not prove wrong printed arithmetic. One invoice was checked in full against its image, and its printed arithmetic is inconsistent.
- **ADR-0006 (recorded, not implemented):** a future FATURA benchmark uses a separately versioned, nullable, header-only contract for the 8 mapped fields.
  - Only verified annotated fields are scored, and unannotated or rejected ones are unknown.
  - The extractor never sees the annotation mask.
  - No line items and no arithmetic validation.
  - Results are reported per field and per template.

### 2026-12-15 M2 step 9: FATURA v2 field-mapping verification (Claude Code)

GPT closed step 8. **No extraction model was run on FATURA, no paid call was made, and the frozen pipelines are unchanged.**

- **Download** (`evaluation/fatura.py`):
  - `FATURA2.zip` from Zenodo record 10371464, MD5 `4c940446…` verified, SHA-256 `984e3812…` recorded;
  - downloads only from zenodo.org, through a `.part` file renamed only after verification; a verified archive is reused, and one that does not verify is refused, not overwritten;
  - stored in the git-ignored `evaluations/datasets/external/`;
  - the archive is read in place, never extracted, with every member name and size checked first. A Windows-only gap was found and fixed: zipfile turns `\` into `/`, so the raw name is checked too.
- **Mapping** (`evaluation/fatura_mapping.py`), verified over all 10,000 invoices and all 20,000 images:
  - Original_Format annotations are used; the COCO and HF files have no class names.
  - 8 classes map to header fields: NUMBER, DATE and SUB_TOTAL with high confidence; SELLER_NAME, PO_NUMBER, TAX, TOTAL and GSTIN_SELLER with medium.
  - The other 27 of the 35 classes are excluded with reasons, and line items have no text.
  - Annotation defects: 3 printed-but-unannotated subtotals and 3 mislabelled boxes, which the strict normalisers refuse. A missing annotation counts as unknown.
  - The white and coloured images are nested under one invoice id.
  - Six invoices were checked visually against white and coloured crops.
- **Reported incompatibilities** (the plan is unchanged): printed totals do not reconcile (8 of 5,597 invoices); the strict schema fits only 2 of 50 templates; supplier name and tax id are template constants; there is no INR or thousands separator. A FATURA run needs a decision on a header-only output version.
- **Tests:** 45 new tests on synthetic fixtures; no test needs the real archive.

### 2026-12-15 M2 step 8: comparison approved; secondary diagnostics and reporting corrections (Claude Code)

GPT reproduced the Luna request hashes, both systems' scores, `comparison.json`/`.md`, the rules fingerprint, the token usage and per-request costs, and both McNemar results. It approved the step-8 comparison. **This is reporting only:** no paid call; rules, prompts, schemas, datasets, validation and primary metrics unchanged.

- **New secondary diagnostics in `compare`**, per run and group, with their definitions in the module docstring:
  - silent primary exact-match errors: rules 0, Luna 1 (doc-0004);
  - validated (`valid`) documents with any transcription difference: rules 23/43, Luna 4/48;
  - unsupported line-tax predictions: rules 0/83, Luna 3/84.
- **Medium breakdown** (digital or scanned, derived from the verified quality). Full transcription: digital rules 16/30, Luna 28/30; scanned rules 5/20, Luna 18/20. These are derived programmatically and tested.
- The regenerated `comparison.json` and `report.json` only add fields: a script checked that every previously committed value is unchanged.
- **Wording:**
  - Luna on scans: "no primary error" (20/20 exact), not "no errors" (18/20 full transcription).
  - Calculated costs ($0.019178, per-request rounded; $0.0191696 unrounded) are distinguished from provider billing, which was not observed. The historical cost records are unchanged.
  - The ambiguous-date failure is documented as a limitation of arithmetic validation and of the existing prompt.
  - The authorised Luna run is recorded as consumed; its config is unchanged.

### 2026-12-15 M2 step 8: reporting clarifications, Luna development run, comparison (Claude Code)

GPT reproduced the rules development report byte-identically and accepted the baseline. rules-v2 stays frozen.

- **Clarifications** (commit `fdab510`, before the paid run):
  - item codes 166/166 among aligned lines, 166/176 of all expected lines;
  - "every other primary field" for the schema failures;
  - the perturbation check proves identical structured predictions, not identical OCR text;
  - new secondary diagnostic: schema-valid conditional monetary accuracy, with the baseline at 554/558. The primary end-to-end metric is unchanged.
- **Paid run (user-authorised, exactly one):** `m2-08-luna-dev.toml`.
  - Pre-flight: pricing re-checked against the OpenAI page, dataset fingerprint and config verified, upper bound $0.1435 under the $0.20 cap.
  - Actual: 109,706 input + 16,398 output tokens, **$0.019178**, 0 provider errors, no retries.
- **Comparison:**
  - document exact 45 vs 49/50; money 554 vs 594/594; schema failures 3 vs 0; latency P50 0.019 s vs 4.611 s.
  - Exact McNemar: document exact p = 0.219 (1 vs 5), total p = 0.250 (0 vs 3). Neither is significant.
  - Luna fixed all five baseline OCR failures. It regressed on one digital document with a silent day/month swap (`03/05/2026`). On digital PDFs the rules were 30/30 against Luna's 29/30.
- Neither system was tuned after the results. No hybrid routing, and no held-out data.

### 2026-12-15 M2 step 8: rules-v2 frozen, development run (Claude Code)

GPT approved freezing rules-v2 at `df0e9a3`. **No paid call was made, Luna was not run, and no held-out data was generated.**

- **Freeze:** `rules_sha256 8f63407286c63f59285c7cc42aa8b92292eb89edc10661cf3c900048b15f3157`. It was recomputed at the clean HEAD and matched before the run. The limitation of the OCR repair heuristics (codes, row numbers, border characters) is documented in the experiment doc §4.2, to be measured on unseen templates.
- **Development run:** `m2-08-rules-dev.toml`, run exactly once on the 50 documents.
  - Completed, cost $0, 0 provider errors; both leakage checks passed.
  - All artifacts are preserved, hash-identical, in `evaluations/results/2026-12-15-m2-08-rules-dev/run/`.
- **Results:**
  - 45/50 exact (digital 30/30, clean scan 7/10, degraded scan 8/10);
  - money 554/594, total 47/50, header F1 0.968, line F1 0.959;
  - 3 schema failures, **0 silent corruption**; P50/P95 0.019/2.834 s.
- **Failures:** all five are OCR misreads on scans (a space inside Indian digit grouping, `1` read as `4`, an impossible date). Each fails the schema or is flagged `invalid`. They are reported, not fixed: rules-v2 is unchanged.
- **Tooling:** `compare` takes a single run and writes `report.json`/`.md`, with the same integrity checks. The two-run output is unchanged, and the change is tested.

### 2026-12-15 M2 step 8: GPT review fixes, OCR tuning, freeze candidate (Claude Code)

GPT reviewed `a79b0e5` and ran the committed OCR code with real Tesseract 5.5.0 on two tuning scans. **No development run and no paid call was made, and no held-out data was generated.**

- **OCR parsing bug, confirmed and fixed.**
  - With Tesseract 5.5.3, all 8 tuning scans failed the schema: a label and its value sit in separate tab-separated segments.
  - A segment that is exactly a label is now joined with the next one. That segment must not be a label, and for a money label it must be an amount. Several pairs per row are supported.
  - OCR-only repairs, each seen in tuning documents: item-code O → 0 and I/l → 1, table-border debris, and misread row numbers. They never apply to a text layer.
- **Tuning result:**
  - 15 of 16 exact; header F1 1.0; total 16/16; lines 62 TP, 1 FP, 1 FN.
  - The one error is Tesseract reading `1,192.50` as `4,192.50` on a degraded scan. Arithmetic validation flags that document `invalid`, so it is not silent.
  - Both leakage checks passed with real OCR.
- **Statistics:** the pooled money-value McNemar p-value is removed, because values within an invoice are correlated. Counts are kept, and the document exact-match and total-match tests remain.
- **Fingerprint:** `rules_sha256` now also covers `rules_baseline.py`, whose `parse_amount`, `parse_rate` and `pdf_text` v2 uses.
- **Comparison integrity:**
  - duplicate, missing and unexpected document ids are refused;
  - every saved per-document score must reproduce;
  - template, quality and format come from the hash-verified ground truth, and a disagreeing manifest entry is refused.

  These run for every comparison. The historical mini-vs-luna comparison regenerates identically.
- **Real-Tesseract integration test:** it now asserts exact header fields, totals and item codes on all 8 tuning scans, and it fails on the previous code.
- **Tests:** 466 pass, with no skips on this machine. Dataset hashes are unchanged.

### 2026-12-14 M2 step 8: offline implementation (Claude Code)

Approved by the user and GPT. **No paid call was made.** Tesseract is not installed yet, so no real OCR has run.

- **ASCII money validation:**
  - Money, rate and date validators compile with `re.ASCII`, so `\d` no longer accepts non-ASCII digits. The pattern text and the pinned schema hashes are unchanged.
  - Regression check: the step-7 series analysis regenerates byte-identically. The pilot and mini-vs-luna comparisons regenerate identically with and without the fix. Their committed copies predate later report fields, and the diff is only those fields. The rules prototype re-run reproduces `metrics.json`.
- **Data:**
  - T3 has other columns, labels and a GST column; T4 has wrapped descriptions and totals above the items. T1/T2 bytes are unchanged, and both earlier datasets still reproduce.
  - Seeded scans are image-only PDFs with no text layer. Every noise pixel comes from a seeded `random.Random`, and a scan reproduces in a separate process.
  - `tuning-extraction-v1` has 16 invoices (seed 20261216, `b80976fb…`). `dev-extraction-v1` has 50 (seed 20261215, `10dd64f4…`):
    - templates T1 13, T2 13, T3 12, T4 12;
    - formats 25 Indian / 25 Western, decoupled from the template;
    - quality 30 digital / 10 clean / 10 degraded, with every quality in every cell.
  - Pillow is now a direct dependency.
- **Rules + OCR:**
  - `extraction/ocr.py` runs Tesseract through `subprocess` (no shell, timeout, `-l eng`, one thread, temporary files cleaned up) and records the version and traineddata hash.
  - `extraction/rules_v2.py` reads the text layer, or OCR when the bytes have none, and covers T1–T4. It reads the 8 digital tuning invoices exactly. The OCR path is untested on real output until Tesseract is installed.
  - rules-v1 is unchanged.
- **Analysis:** `compare --extraction` adds monetary accuracy, validation against expected outcomes, silent corruption, paired counts with an exact McNemar test, descriptive breakdowns, per-group latency and representative errors. It refuses runs whose re-score differs from `metrics.json`.
- **Configs:**
  - `extraction-default.toml` is the provisional default: Luna, Pipeline B, effort `none`, detail `high`.
  - `m2-08-rules-{tuning,dev}.toml` and `m2-08-luna-dev.toml`. The Luna config has a $0.20 cap against a $0.1435 upper bound and is **not authorised**.
- **Docs:**
  - ADR-0005 (Tesseract), `docs/OCR-SETUP.md`, the experiment design, both datasheets.
  - EVALUATION: held-out isolation described accurately (what code enforces vs process discipline), and T5–T8 staging (T7–T8 and the held-out split are authored by Codex, not generated here).
  - TECH-STACK, VISUAL-GUIDE, learning notes 38–40 (mastery left to the user).
- **Tests:** 448 pass and 1 is skipped (the real-Tesseract test). The new ASCII tests fail on the old code. `pnpm run check` exits 0.

### 2026-12-14 M2 step 7: GPT review of the final results, offline corrections (Claude Code)

GPT reviewed `c742e10`. It reproduced the 432 request hashes, the 36 primary metric reports, the 5,436 monetary observations, the 2,718 raw transcriptions and the spending ($0.546434 confirmed, $0.024752 unconfirmed). The primary results were accepted. Corrections, all offline (no paid calls):

- **Numerical consistency.**
  - `consistency` and `repeated_values` now compare amounts as `Decimal` (`7.0` = `7.00`), with exact-string (*lexical*) counts kept separately.
  - Mini A Indian is now 36 / 17 / 98 (identical correct / identical wrong / varies), and Western 92 / 1 / 58. Both match GPT's recomputation.
  - The earlier "12 identical wrong" (this log, Phase 3 entry) and "none repeated in Western" were string-based.
- **Artefact integrity.**
  - Before analysis, every run is checked:
    - each planned invoice appears exactly once;
    - the count matches the manifest;
    - the order matches the recorded order;
    - the identity matches the plan;
    - the primary metrics, recomputed from the predictions, equal `metrics.json`.
  - All 36 real runs and the 12 pilot runs pass.
- **Crash persistence.**
  - The harness journals each finished call to `predictions.partial.jsonl` (fsynced) before settling it, and removes the journal once the manifest is written.
  - The series runner reconciles an interrupted run's journal against the ledger in both directions. That catches GPT's 402 → 397 truncation for future runs.
  - Incomplete runs are never scored or retried.
  - The historical interrupted run has no journal. Its lost responses are not reconstructed.
- **Documentation.**
  - The dirty-tree claim is qualified: the request hashes and metrics reproduce, but that cannot prove every executed file matched the commit.
  - The call counts are stated: 37 attempts, 36 completed, 432 evaluated, 5 lost-but-settled, 1 unsettled, 438 reservations.
  - The comparisons are counted as 36 per format and 108 per model.
- **Learning notes:** concepts 15–17 were added to note 04 (numerical vs lexical equality, artefact integrity, provenance).
- **Regenerated:** `comparison.json` and `comparison.md`. Only `consistency` and `repeated_values` changed. Monetary accuracy, pairings, costs and both CSV files are identical.
- **Tests:** 389 pass. The 11 new tests fail on the previous code.

### 2026-12-14 M2 step 7 Phase 3 and final analysis (Claude Code)

- **Executed:**
  - Mini rounds 2–3 (GPT-approved).
  - Luna rounds 2–3 (the user's decision, deviation 1).
  - One replacement run (deviation 2).
  - Status: all 36 runs `completed`, with 0 provider errors and the leakage check passed.
- **Spending:** the series used $0.546434 confirmed plus $0.024752 unconfirmed (the call in flight at the interruption), of the $1.00 limit. The ledger reconciles at 438 calls.
- **Measured** (3 rounds):
  - **Mini A:** Indian 28.5 / 35.8 / 37.7%, Western 70.9 / 70.9 / 64.2%, ungrouped 100%.
  - **Pipeline B:** 100% in all 18 runs, with 2,718 of 2,718 raw values copied exactly. No invoice was worse than in A.
  - **Luna:** 1 error in 2,718 values (A, Indian, round 3, `1,151.71` → `1.15`).
  - **Recurrence:** Mini A's wrong values mostly did not recur exactly. 77 Indian values were wrong in every round, and only 12 had the same wrong value each time.
  - **Identical strings:** on the 103 identically printed values, Indian invoices were worse in every round (gap 29.1 / 19.4 / 7.8 pp).
  - **doc-0006:** the `1.5` failure did not recur, but the invoice produced `1.00` in 5 fields in round 2, in both formats.
- **Hypotheses:**
  - H1–H3 are supported for Mini A in every round.
  - H4 is supported.
  - H5 is supported for Mini A on grouped formats. It is not supported for Pipeline B, which was perfectly consistent.
- **Recommendation:** Pipeline B, with gpt-6-luna leading, for the broader evaluation on held-out data.
- **Artefacts:** `evaluations/results/2026-12-14-m2-07-amount-format/`, containing the README, the generated analysis and an exact copy of the series.

### 2026-12-14 M2 step 7 Phase 3: interruption and replacement (Claude Code)

- **The interruption:** Phase 3 was killed when the agent session ended, at 15:17 UTC, during run 34 of 36 (`mini-r3-b1`).
  - 33 runs had completed.
  - The ledger reconciled at 402 calls: $0.489903 confirmed, plus $0.024752 unconfirmed for the call that was in flight.
- **The decision:** the user chose to complete the design. `mini-r3-b1` runs again as `mini-r3-b1-rerun` (deviation 2, design §14), alongside the 2 runs that never started.
- **What I added:** `replacements` in the series config, and a guard that allows a replacement only for a run that was interrupted. The guard checks before anything is written, and the replaced plan is archived. There is a regression test with a simulated process kill.
- **Provenance:** the 21 Phase 3 runs before the interruption record a dirty tree. That was caused by my analysis edits while they ran, and those edits are not code the series imports. Documented in design §14.

### 2026-12-14 M2 step 7: Luna repeats raised to 3 before Phase 3 (user decision; Claude Code)

- GPT approved Phase 3 as Mini rounds 2–3 only. The user then decided that two more Luna rounds (about $0.04) were worth adding, so H5 can be measured for both models.
- The config now sets `repeats = 3` for Luna, so the repeats phase is 24 runs and 288 calls under the unchanged $1.00 series limit.
- Round 1 of the new plan equals the executed pilot plan row for row, and a test checks this. The executed plan is kept as `plan-pilot.json`.
- Recorded as deviation 1 in the design doc (§14). Nothing else changed.

### 2026-12-14 M2 step 7: GPT review of the pilot, corrections before Phase 3 (Claude Code)

GPT reviewed `08f7446` and checked the pilot against the raw predictions and ground truth:
- **Confirmed:** all 12 accuracy figures, the 906 raw transcriptions, the 152 errors, the 144 settled calls and $0.178163.
- **Regenerated byte-identically:** the four analysis files.
- **Accepted:** the Phase 2 results.

Corrections (I re-verified each count independently from the saved predictions):
- **Error interpretation:**
  - 137 errors keep the digits before the first comma as the integer part, but only 104 of them are a plain truncation or rounding of the rest. The pilot README now describes this as an observed **prefix-preservation pattern** and no longer asserts a mechanism.
- **New observations** (pilot README §10, §10a and §12, and learning note 04 §7):
  - 103 values print identically in the Indian and Western variants. Mini A got 36 of them right in Indian invoices and 66 in Western ones; 30 were right only in Western and none only in Indian. Document context may matter, which is a hypothesis.
  - doc-0006's first line reads `Copper wire, 1.5 sq mm`, a possible source of its repeated `1.5`. But the same description is in four other invoices (doc-0001's first line among them) that did not fail that way, so the mechanism is unknown.
- **Correction to the Phase 3 rationale:** repeats do add information for conditions at 100%, because they measure whether perfect accuracy persists.
- **The deferred ledger edge case is fixed:**
  - Before any call, `series.reconcile` checks the ledger against `runs.jsonl`, each finished run's `predictions.jsonl` (cost and basis per call) and its manifest's `cost_usd`.
  - A header-only or partly truncated ledger, a cost mismatch, an unrecorded run directory or ledger call, or a run that started without leaving ledger entries refuses the phase with no call made (exit 7).
  - `--dry-run` reports the reconciliation. On the real series it shows 144 calls, $0.178163 confirmed and $0 unconfirmed, reconciling.
  - 6 regression tests fail on the previous code and pass now.
- **Unchanged:** prompts, schemas, normaliser, scoring, datasets, model settings and the pilot's analysis files.

### 2026-12-14 M2 step 7 Phase 2: paid pilot (Claude Code)

- **Approved by the user:** pilot only, 72 gpt-5.4-mini + 72 gpt-6-luna calls, under the existing $1.00 series guard.
- **Run:** from clean commit `ae4cc23`, after these pre-flight checks:
  - the dataset reproduces byte-identically;
  - Pipeline A's hashes are unchanged;
  - the dry run matched.
- **Outcome:**
  - All 12 runs completed: no provider, schema or normalisation failures, and the leakage check passed.
  - $0.178163 confirmed spending ($0 unconfirmed); the ledger is consistent (144 reserved and settled).
- **Measured, one round, exploratory:**
  - gpt-5.4-mini with Pipeline A: Indian 28.5% monetary accuracy, Western 70.9%, ungrouped 100%.
  - Every other condition (Mini B in all formats, Luna in all six) is 100%.
  - Mini B copied all 906 values exactly as printed.
  - Of Mini A's 152 errors, 137 keep the digits before the first comma as the integer part (`1,969.62` → `1.97`; the mechanism is not established, see the correction entry above), and 10 come from one degenerate output.
  - An independent recount reproduced every accuracy figure.
- **Hypotheses:**
  - H1–H3 are supported for Mini A only.
  - H4 holds as a contrast: Luna shows no detectable sensitivity, being at the ceiling.
  - H5 is untested, pending Phase 3.
- **Artefacts:** the run artefacts, including raw predictions, are preserved under `series/`. The analysis was regenerated from them, and a README interprets it with the interpretations kept separate from the measurements.

### 2026-12-14 M2 step 7: GPT review corrections before live execution (Claude Code)

GPT reviewed `5d4a6f2` and approved the design. It reran the 355 tests, confirmed the dataset distribution and dry-run estimates, and ran its own mocked failure simulations, which found three defects:
- **Incomplete runs were scored:**
  - **The problem:** a run stopped by the budget before any call received 0/151 monetary accuracy.
  - **The fix:** only `completed` runs feed performance figures. Runs that are `aborted_budget` or refused are listed under `runs_incomplete`, with their status, calls, spending and reason.
- **Rejections were undercounted:**
  - **The problem:** rejection counts were derived from gold-aligned fields, so a malformed amount on a line with a wrong item code disappeared.
  - **The fix:** counts, reasons and the denominator now come from all normalisation records. Unaligned rejections also appear in `monetary-errors.csv` as `rejected_unaligned`. Field-level accuracy stays gold-aligned.
- **The ledger could reset:**
  - **The problem:** an existing empty ledger reopened as zero spending.
  - **The fix:** an empty file, a missing first series event, or a ledger missing after execution records exist are all refused, and only a genuinely new series creates a ledger.
  - The repeats phase now also needs every pilot manifest to be `completed` with at least one successful call, not just end events.
- **Approved decisions:** interleaved pilot order; the strict normaliser grammar; prefix-only transcription reported separately; item-code matching on failed documents (with correction 2). The Unicode-digit difference between the pipelines is documented in the design doc, and the frozen Pipeline A is unchanged.
- **Verification:** 13 new regression test cases. With the `src` changes stashed, 11 of them fail on exactly the reported behaviour; the other 2 cover malformed first lines that the old ledger already refused. pytest 368 passed (`-W error`); ruff (check + format) and mypy strict are clean; `pnpm run check` exits 0. **No paid call made.**

### 2026-12-14 M2 step 7 Phase 1: amount-formatting experiment, implemented (Claude Code)

- **Design, committed before any live call:** `docs/experiments/M2-07-AMOUNT-FORMATTING.md` covers RQ1–RQ5 and H1–H5, a 2 × 3 paired factorial, the controls, the budget, the stopping rules and the limitations.
- **Dataset** `evaluations/datasets/synthetic-invoices/dev-amount-format-v1/` (development split):
  - generated with seed 20261214 by `synthetic/amount_variants.py`;
  - 12 base invoices (6 T1 and 6 T2, shuffled) × 3 variants (Indian, Western, ungrouped), giving 36 PDFs and 151 printed money values per variant;
  - checked at generation time: the text with amounts masked is identical across variants, each PDF has one page, and no cell overflows.
  - The renderer gained `amount_format`. The default output is byte-identical: the prototype hash `2c96cc65…` is unchanged and now pinned by a test.
- **Pipeline B:**
  - Prompt `openai-extract-raw-v1` changes only the money rule, and its schema only the six money fields; tests assert both.
  - `extraction/amounts.py` does the strict normalisation; any rejection is a schema failure, recorded in `normalisation.jsonl`.
  - Pipeline A's prompt and schema hashes are unchanged and pinned.
- **Harness:** a per-run invoice order, a timestamp per call, a series ledger hook, and raw-mode parsing that `compare.py` shares.
- **Series** (`evaluation/series.py`, `series_budget.py`, config `m2-07-amount-format-series.toml`):
  - a seeded plan, with the pilot (12 runs) before the repeats (12 runs);
  - an fsynced ledger that checks confirmed + unconfirmed + the next estimate ≤ $1.00 before each call;
  - no repeats on restart, and `--dry-run` with no call and no key.
- **Dry-run upper bounds:** Mini $0.296 per run and Luna $0.035 per run, within the caps of $0.35 and $0.05. The projection from prototype token use is about $0.16 for the pilot and $0.29 for the repeats.
- **Analysis:** `evaluation/amount_analysis.py` produces end-to-end monetary statuses, raw transcription results, paired comparisons, consistency, and cost and latency, with the CSV outputs. Its tests use hand-derived expectations.
- **Docs:** learning note `04-controlled-experiments.md` (14 concepts, none marked Measured) with tracker rows 21–34; EVALUATION §9; TECH-STACK; VISUAL-GUIDE diagram 4. OpenAI prices and capabilities were re-verified on the official pages on 2026-12-14.
- **Verification:** pytest 355 passed (`-W error`); ruff and mypy are clean. **No paid call made.**

### 2026-12-14 Review corrections: baseline note and diagnostic tie-break (Claude Code)

- **Baseline documentation:** GPT found that the rules baseline extracts `service_period` correctly (3/3 applicable prototype invoices) and `notes` on 0/4. This was re-verified against the current code; the earlier "never extracts notes/service_period" statement is corrected.
- **Secondary diagnostic alignment:**
  - **The problem:** two same-code lines with identical financial fields (A/East and A/West, each 1 × 150.00), predicted in reverse order, tie on every primary criterion and fall back to position. Diagnostics therefore reported two false description substitutions.
  - **The fix:** `align_lines(..., prefer_full_transcription=True)` adds a tie-break below both financial tiers and above position. Only diagnostics use it, so primary scoring is unchanged.
  - **Tests:** a regression test (confirmed failing on the old code), plus a test that a description can never override a better financial pairing.
- **Verification:** pytest 243 passed; ruff and mypy are clean. The rules-prototype primary metrics are byte-identical to the committed result, and the mini-vs-luna comparison regenerates unchanged.

### 2026-12-14 Comparison review corrections: secondary diagnostics (Claude Code)

GPT reviewed `67bbb69` and accepted the experiment. It reproduced the metrics, the byte-identical comparison and all 16 request hashes.

- **Count correction:** the 44 differences are 43 by mini (40 wrong printed amounts + 3 unsupported `line_tax`) and 1 by luna (unsupported `line_tax`). An earlier chat summary said "all on mini's side", which was wrong, and the README said no amount below ₹1,000 was wrong, which ignored the 3 unsupported values. Both are corrected.
- **Secondary diagnostics** (`evaluation/diagnostics.py`; primary metric definitions unchanged):
  - unsupported optional-field predictions, as a count and as a rate over explicitly defined opportunities;
  - full transcription exact match;
  - a per-field difference list by kind.
  - The harness writes them to `diagnostics.json` and `differences.jsonl`, separate from `metrics.json`.
- **`compare.py`:**
  - field differences now reuse the scorer's alignment and normalisation, so reversed-but-correct lines are no longer flagged;
  - dataset documents, ground truth and fingerprint are verified against both runs' recorded hashes;
  - the configuration variables that differ are reported.
- **Results:** `comparison.*` regenerated, and the README and learning note 03 corrected; the run artifacts are unchanged. Full transcription match: mini 1/8, luna 7/8.
- **New finding** (corrected 2026-12-14, below): the rules baseline does not extract `notes` (0/4 applicable prototype invoices). It does extract `service_period` (3/3). Both are unscored fields, and only the full transcription diagnostic shows this.
- **Verification:** pytest 241 passed; ruff and mypy are clean.

### 2026-12-14 M2: first live runs, gpt-5.4-mini vs gpt-6-luna (Claude Code)

- **Approved by the user:** one run per model, gpt-5.4-mini first (cap $0.30), then gpt-6-luna (cap $0.10). No retries and no other paid runs.
- **Pre-run checks:**
  - Official model pages were checked for `reasoning.effort="none"`, image input, Structured Outputs and pricing. gpt-6-luna's page lists no PDF/file input and its image sizing is undocumented; that was noted as a risk, and the run then succeeded.
  - The prompt and schema SHA-256 are now recorded in the manifest, and the gpt-5.4-mini price is in `pricing.toml`.
  - Both runs were made from clean commit `b92b9e0`.
- **Results** (prototype inspection only; 8 documents, one run each):

  | | gpt-5.4-mini | gpt-6-luna |
  |---|---|---|
  | Header F1 | 0.852 | 1.000 |
  | Strict line F1 | 0.269 | 1.000 |
  | Document exact match | 1/8 | 8/8 |
  | Cost | $0.015871 | $0.001923 |
  | Latency P50 / P95 | 2.95 / 7.36 s | 2.52 / 6.78 s |

  - Mini's errors were all in amounts ≥ ₹1,000, which are printed with thousands separators. The validator marked all 7 inexact documents `invalid`.
  - On doc-0002, luna copied the planted one-paisa rounding difference faithfully, giving `rounding_warning`.
  - The conservative estimate was about 8× the actual input tokens.
- **Saved:** `evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna/` holds both runs' manifests, metrics, predictions and scores, plus `comparison.md`/`.json` from the new `python -m ledgerlens.evaluation.compare`, and a README with observations and the doc-0002 analysis.
- **Learning notes:** 03 §7 covers controlled model comparison and cost–quality trade-offs; tracker rows 19–20 were added.
- **Verification:** pytest passed; ruff and mypy are clean. All figures in the README were recomputed from the run files.

### 2026-12-14 M2 step 6: OpenAI multimodal extraction provider, mocked only (Claude Code)

- **Docs verified first** (official OpenAI pages, read 2026-12-14): pricing, models, PDF file inputs (Responses API `input_file`; text plus page images), Structured Outputs (strict JSON schema), SDK retries and timeouts.
- **Recommendation:** `gpt-6-luna` first (it is the cheapest current image-capable model, at $0.10/$0.50 per million tokens, and `reasoning.effort="none"` keeps output bounded), with `gpt-6.1-terra` ($1/$5, "visual reasoning") as the accuracy comparison. The model ids are unpinned aliases, so the manifest records the served model.
- **Provider** (`evaluation/openai_provider.py`, `openai` 3.68.0):
  - the native SDK behind the existing `ExtractionProvider` protocol;
  - a fixed neutral file name, so no dataset ids reach the model;
  - a strict output schema built from the same patterns as `Invoice`, with a sync test;
  - a prompt that treats document text as untrusted data;
  - `store=False`, `max_output_tokens`, and SDK retries off;
  - billing classification (4xx → not billed; 408/409/5xx/timeouts → unknown; truncated/refused/non-JSON → billed);
  - a conservative estimate (bytes ≥ tokens for text, plus an image bound per page, +25%);
  - `request_sha256` over the exact request body.
- **Key handling:** `OPENAI_API_KEY` is read as a `SecretStr` from the environment or `backend/.env`. A sentinel-key test proves the key never appears in run outputs or console output, and `.env.example` has an empty placeholder.
- **Live gate:** `provider = "openai"` needs `--allow-live` (otherwise exit 5, before any client is created or any key is read).
- **Prepared, not run:** `evaluations/configs/m2-extraction-openai-luna-prototype.toml` (cap $0.10), plus prices with their source in `pricing.toml`.
- **Verification:** pytest 228 passed (`-W error`), with all OpenAI tests on the real SDK over `httpx2.MockTransport` and a socket guard. ruff and mypy are clean, and both edited VISUAL-GUIDE diagrams render. **No paid call has been made.**

### 2026-12-14 M2 step 5 corrections: budget and leakage enforcement (Claude Code)

GPT reviewed `8e6eb93` and reproduced three harness defects. All three were reproduced here against the old code before the fix.

- **Budget:**
  - Spending is now re-checked after every charge, including the last call. A $0.008 spend against a $0.007 cap had ended `completed`; it is now `aborted_budget`, with no metrics and CLI exit 3.
  - Failed calls are charged by what is known about billing (`ProviderError`): `not_billed` → $0, `billed` → reported usage, and uncertain or unexpected → the pre-call estimate (`estimated_upper_bound`, summed in `cost_unconfirmed_usd`).
  - The manifest records estimated tokens next to actual tokens.
- **Leakage:**
  - Checks are recorded as `passed`/`failed`/`skipped` with a reason.
  - Any failure makes the run `invalid_leakage`: the manifest and predictions are kept (with the offending paths), there are no metrics or scores, and the CLI exits 4.
- **Live providers:** perturbation is `skipped` (with a reason) for nondeterministic providers instead of raising after the prediction phase.
- **Tests:**
  - The strict-priority test is replaced by GPT's discriminating counterexample: TP 1 / FP 1 / FN 1. It was confirmed to fail when the strict-first term is disabled.
  - New harness tests cover each reproduction.
- **Docs:** EVALUATION §8/§9 and learning note 02 (§6 enforcement, §7 budget limits).
- **Verification:** pytest 203 passed (`-W error`); ruff and mypy are clean. The prototype rules run re-executed as `completed`, both checks `passed`, and its metrics are identical to the committed result.

### 2026-12-14 M2 step 5: evaluation harness, plus review corrections (Claude Code)

- **Review corrections** (GPT review of steps 3–4, commit `64c7b07`):
  - Same-code line alignment now maximises strictly correct pairs, then equal strict values (`tax_rate` included; `line_tax` only when gold prints it), then order. Reversed same-code lines differing only in rate had scored TP 0 / FP 2 / FN 2. EVALUATION §5 is synced.
  - `parse_rate` and `format_rate` now run in a fixed Decimal context, and `parse_rate` is bounded.
  - The baseline heuristics, and the numeric item-code ambiguity, are documented and pinned by a test.
  - Learning-note corrections.
  - Every new regression test was confirmed to fail against the old code.
- **Harness** (`evaluation/harness.py`, `providers.py`, `budget.py`, `leakage.py`, CLI `python -m ledgerlens.evaluation --config …`):
  - two phases (predict, then score);
  - providers receive only document bytes, verified against the manifest hashes;
  - a replay mock provider;
  - a mandatory per-run budget cap: a whole-run estimate before any call, then a check before each call;
  - a dated `pricing.toml`;
  - leakage checks: an audit hook records every file opened during prediction, and a label-perturbation check runs with deterministic providers;
  - run manifest per EVALUATION §8;
  - outputs in git-ignored `evaluations/runs/`.

  Configs are TOML (standard-library `tomllib`), so no YAML dependency. EVALUATION and evaluations/README are updated.
- **Verification:**
  - pytest: 191 passed (`-W error`); ruff and mypy (strict) are clean; `pnpm run check` exits 0.
  - Negative tests prove both leakage checks fail on cheating providers.
  - Prototype run (rules baseline): completed, cost $0, both leakage checks true, metrics unchanged.
- **Branch:** `feat/m2-extraction`.

### 2026-12-13 M2 step 4: rule-based PDF extraction baseline (Claude Code)

- **Objective:** the no-model baseline from EVALUATION §7: the PDF text layer plus rules.
- **Changes:**
  - `extraction/rules_baseline.py`: pypdfium2 text extraction plus a label lexicon for the dev templates T1–T2 and one regex for line items. It handles Indian and western grouping, `DD-MM-YYYY` and `DD Mon YYYY` dates, and `%` rates.
  - The output is an untrusted raw dict parsed by `validate_raw`. Required fields the rules can't find are left out, so the document fails the schema rather than receiving a guessed value.
  - The end-to-end test found a real layout effect: two-column text on one baseline is merged by the text layer. Fixed by splitting lines at punctuated labels.
  - Added `pypdfium2` 5.15.2 as a main dependency.
- **Results (inspection only, not a benchmark):**
  - Prototype, 8 documents: header 61/61, lines 26/26, document exact match 1.0.
  - Stress run of 1,000 generated documents (seed 777): no errors.
  - This is expected for digital PDFs of the templates the rules were written for. The informative comparisons come with scans and unseen templates.
- **Verification:** pytest 158 passed (`-W error`); ruff and mypy are clean; `pnpm run check` exits 0.
- **Branch:** `feat/m2-extraction`.

### 2026-12-13 M2 step 3: extraction metrics (Claude Code)

- **Objective:** implement the EVALUATION §5 extraction metrics, independent of any extraction provider.
- **Changes:**
  - `evaluation/extraction_metrics.py`:
    - header tuple P/R/F1, overall and per field;
    - line alignment: same-code assignment, then description fallback at similarity ≥ 0.8;
    - strict line-item F1 and per-field accuracy;
    - total and document exact-match rates, schema-failure rate, and the validation-outcome distribution.
  - Gold is the printed `invoice` only, never `expected`.
  - `evaluation/assignment.py`: a hand-written Hungarian solver on integer costs (no SciPy).
  - Also fixed the GPT-review finding: generation now runs in a fixed Decimal context, with a regression test. The prototype dataset hash is unchanged.
- **Verification:**
  - Hand-authored metric cases cover wrong, missing, duplicate and hallucinated fields and lines, repeated codes and the description threshold.
  - The assignment solver is checked against brute force on 40 random matrices.
  - The prototype's own ground truth scores perfectly (26 lines).
  - pytest: 141 passed (`-W error`). ruff and mypy are clean, and `pnpm run check` exits 0.
- **Branch:** `feat/m2-extraction`.

### 2026-12-13 M2 step 2: seeded synthetic invoice generator (Claude Code)

- **Objective:** a minimal, reproducible prototype dataset (EVALUATION §11) to inspect before building extraction.
- **Changes:**
  - `ledgerlens/synthetic/`: a seeded generator with fictional suppliers and items, and two PDF templates (T1 with Indian grouping and per-line tax; T2 with western grouping and invoice-level totals only).
  - Two-sided output: neutral `documents/doc-NNNN.pdf` for the system under test, scorer-only `ground_truth/doc-NNNN.json`, and a manifest with per-file and dataset SHA-256 hashes.
  - The generator's arithmetic is independent of the validator, and tests check that the two agree.
  - Guaranteed rounding cases: half-paisa line taxes, and supplier invoice-level tax rounding (`rounding_warning`).
  - Added `fpdf2` 2.9.0 in a new uv `eval` group, so the API doesn't depend on it.
  - The sample dataset `evaluations/datasets/synthetic-invoices/v0-prototype` (seed 20260313, 8 documents) is committed with a DATASHEET.
- **Verification:**
  - ruff, mypy (strict) and pytest (74 passed, `-W error`) are clean, and `pnpm run check` exits 0.
  - Regenerating the sample gives byte-identical output.
  - One rounding-warning document was checked by hand.
  - Both templates were inspected visually.
- **Branch:** `feat/m2-extraction`.

### 2026-12-13 M2 step 1: invoice schema + arithmetic validation (Claude Code)

- **Objective:** implement the PRODUCT-SPEC §4 extraction schema and the §5 arithmetic validation as pure domain code. No API, no database, no model calls.
- **Changes:**
  - `extraction/schema.py`: strict Pydantic `Invoice`/`InvoiceLine` models for untrusted extractor output. Money must be a plain bounded decimal string parsed to `Decimal`. Quantities are strict integers, dates strict ISO strings, unknown keys are rejected, and the models are frozen with lines held as a tuple.
  - `extraction/validation.py`: `recompute` (ROUND_HALF_UP per step) and `validate_invoice`/`validate_raw`, which return exhaustive `valid` / `rounding_warning` / `invalid` outcomes with issue codes. Recomputed values are authoritative. Validation runs in a fixed 40-digit Decimal context.
  - PRODUCT-SPEC §4 now records the schema bounds, and notes that `source_document_id` is assigned at ingestion rather than by the extractor.
  - VISUAL-GUIDE diagram 4 shows `extraction/` as implemented.
- **Review:** one read-only Codex adversarial review, with 10 findings, all addressed:
  - precision loss and `InvalidOperation` with huge exponents → bounded formats plus a fixed context;
  - int money, string quantity and timestamp dates were coerced → now rejected;
  - mutable `lines` → now a tuple;
  - `po_ref` and `item_code` were optional → now required;
  - a missing 2-paise line-tax boundary test → added.

  Two findings are kept by design and now documented in the spec: the 4-decimal rate cap, and rejecting `source_document_id`.
- **Files:** `backend/src/ledgerlens/extraction/{__init__,schema,validation}.py`, `backend/tests/extraction/{__init__,test_validation}.py`, `docs/PRODUCT-SPEC.md`, `docs/VISUAL-GUIDE.md`, `docs/STATUS.md`.
- **Verification:** ruff, ruff format, mypy (strict) and pytest (52 passed, `-W error`) are clean. `pnpm run check` exits 0. Diagram 4 renders with mermaid-cli.
- **Branch:** `feat/m2-extraction`, commit `8894848`, fast-forwarded to `main`.

### 2026-12-12 M1 finalised: targeted corrections (Claude Code)

- **Objective:** apply the user-approved targeted corrections (from an external GPT review) and finalise M1. No scope expansion and no new review cycle.
- **Changes:**
  - **Extraction:** strict line-item F1 defined, with an aligned-but-wrong line scored as 1 FP + 1 FN. Repeated item codes are aligned by Hungarian assignment, leftovers by description similarity ≥ 0.8, and the strict versus optional fields are spelled out.
  - **Investigation comparison:** A (deterministic), B (fixed hybrid-RAG + the same LLM) and C (agent), with comparable budgets. This separates the orchestration gain from the retrieval and LLM gains.
  - **Duplicate and quantity:** both flags are computed and the duplicate is investigated first. The quantity exception is still investigated unless the invoice is rejected as a duplicate.
  - **Citations:** three levels (existence, structural validity, claim correctness against independent expected values), plus a manual sample of 20 per run. No LLM judge.
  - **Outcome categories:** successful investigation, investigation failure, operational failure, guardrail intervention, and deterministic override. Final accuracy and successful-investigation accuracy are reported separately.
  - **Missing authorization:** escalation is enforced deterministically whatever the model outputs, and the raw output is preserved and scored.
  - **FATURA v2** (record 10371464, verified via the Zenodo API: CC BY 4.0, 690.7 MB): an independent synthetic dataset. Background variants never count as independent samples.
  - **Targets:** frozen after the dev baselines, before the held-out run.
  - **Progressive evaluation** (EVALUATION §11). The full benchmark moves to M6; the M2 and M5 gates use the dev and preliminary stages.
- **Files:** `docs/EVALUATION.md`, `docs/PRODUCT-SPEC.md`, `docs/ROADMAP.md`, `docs/STATUS.md`.
- **Verification:** see the commit; checks were re-run.
- **Branch:** `docs/m1-scope`.

### 2026-12-12 M1 drafts: scope recalibration, product spec, evaluation plan (Claude Code)

- **Objective:** recalibrate around applied-AI objectives and write the lean M1 deliverables.
- **Summary:**
  - `docs/PRODUCT-SPEC.md` (which replaces `docs/PROJECT.md`): scope and deferrals, pipeline and ER diagrams, a minimal domain model, arithmetic rules, five exception scenarios with worked INR examples, 7 closed recommendation labels, the evidence and citation contract, abstention, agent tool boundaries, simulated review.
  - `docs/EVALUATION.md`: a target-claim → metric → experiment map, datasets and splits, the ground-truth procedure (Codex-authored held-out set), metric definitions, the adversarial set, baselines, the run manifest, and the budget cap.
  - `docs/ROADMAP.md` reordered: M2 extraction → M3 matching → M4 retrieval → M5 agent → M6 evaluation → M7 demo.
  - ADR-0004.
  - Consistency edits in AGENTS, ARCHITECTURE, TECH-STACK, VISUAL-GUIDE, AGENT-WORKFLOW and the README.
- **Decisions:**
  - The planned label `apply_current_contract_price` became `request_po_amendment` (the invoice matches the current contract and the PO is stale).
  - FATURA (CC BY 4.0) is the external extraction check, downloaded by script and not committed. CORD (Indonesian) and SROIE (licence not stated) are excluded.
  - Quality thresholds are set after the baselines are measured.
- **Verification:**
  - All 11 Mermaid diagrams (3 in the spec, 8 in the visual guide) render with mermaid-cli 11.17.1.
  - The JSON examples parse, relative links resolve, and the secret scan is clean.
  - The worked-example arithmetic was recomputed with Python `Decimal`.
  - `pnpm run check` exit 0.
- **Independent review** (Codex CLI 0.177.3, read-only `codex exec`), two rounds, which is the maximum:
  - **Round 1:** 12 findings, 6 × P1, 5 × P2 and 1 × P3. All were valid and fixed. Codex confirmed all the worked arithmetic was correct. The fixes:
    - a price decision table over P, I and C, with a documented limitation;
    - an evidence validator that checks the applicable contract version and requires item-bound claims;
    - an as-of date and processing order for quantities;
    - mutually exclusive validation outcomes, with the offsetting-error case;
    - a qualifying authorization becomes a detector negative;
    - scorer-only answer files, a label-perturbation test and a runtime-only baseline;
    - evidence-based receipt labels;
    - a supplier-scoped similar-invoices tool;
    - paired injection metrics;
    - citation validity scored on raw proposals;
    - tuple-based micro-F1;
    - the reranker made optional.
  - **Round 2** (targeted): 7 resolved, 5 partial, and 5 new issues (1 × P1, 4 × P2). All were fixed:
    - the limitation covers the whole ≤ 1% band;
    - same-date versions need a citation from each version;
    - billed quantities count only prior invoices with stored disposition `approved`;
    - validation outcomes are exhaustive (a per-line tax ₹0.01 rule);
    - the M6 reranker is optional;
    - quantity claims cite prior billed lines;
    - empty lookups return a citable `#empty` result;
    - duplicate rows have an explicit precedence;
    - the perturbation test uses the deterministic provider;
    - injection pairs declare a target type, with denominators reported.

    No third round, per AGENT-WORKFLOW.
- **Branch:** `docs/m1-scope` (from `docs/tech-stack-visual-guide` @ `2a21e22`), uncommitted.

### 2026-12-12 Dependency cleanup (Claude Code)

- **Objective:** fix the TECH-STACK inconsistencies the user approved (items 1 and 2).
- **Summary:**
  - Backend: `fastapi[standard]` → `fastapi` + `uvicorn[standard]`, with dev dependency `httpx2`. Using `httpx` with Starlette 1.10's `TestClient` raised a `StarletteDeprecationWarning`. The backend lock went from 72 to 37 packages.
  - Frontend: `@types/node` `^20` → `^22` (22.20.8).
- **Key files:** `backend/pyproject.toml`, `backend/uv.lock`, `frontend/package.json`, `frontend/pnpm-lock.yaml`, `docs/TECH-STACK.md`.
- **Commands run and actual results:**
  - `uv sync --locked` ✔ and `pnpm install --frozen-lockfile` ✔.
  - `pnpm run check` exit 0. pytest: 4 passed, also with `-W error::DeprecationWarning`.
  - `pnpm run dev:backend`: `/api/health` returns 200, and the reloader uses WatchFiles.
- **Next recommended task:** ROADMAP M1.
- **Branch:** `docs/tech-stack-visual-guide` (uncommitted).

### 2026-12-12 Living visual documentation (Claude Code)

- **Objective:** document every technology in use and diagram the system, with explicit status, for a Node.js developer learning Python.
- **Summary:**
  - Added `docs/TECH-STACK.md`: per technology, what it is, why we use it, where it is configured, how to verify it, its Node analogy and its status. It is now the single source for versions.
  - Added `docs/VISUAL-GUIDE.md`: 8 Mermaid diagrams, colour-coded by status.
  - `AGENTS.md` now requires updating both documents whenever technology, architecture, infrastructure or workflow changes.
  - The version list in `ARCHITECTURE.md` was replaced with a link.
- **Key files:** `docs/TECH-STACK.md`, `docs/VISUAL-GUIDE.md`, `AGENTS.md`, `docs/ARCHITECTURE.md`, `README.md`.
- **Commands run and actual results:**
  - Versions read from `uv tree --frozen`, the installed `node_modules`, the CLI `--version` outputs and `docker compose ps` (container healthy on 127.0.0.1:5434).
  - All 8 Mermaid blocks rendered without errors using `@mermaid-js/mermaid-cli` 11.17.1. It ran via `pnpm dlx` in a scratch folder, so no project dependency was added. Diagrams 5 and 7 were also inspected visually.
  - Not verified: GitHub's own Mermaid renderer.
- **Inconsistencies found, not changed (awaiting user decision):** listed in `docs/TECH-STACK.md` § *Inconsistencies found*.
  - `fastapi[standard]` pulls in unused packages.
  - `@types/node ^20` lags the Node `^22.13` engines.
  - CI uses Node 22 (latest patch) while local is 22.13.1.
  - The local DB password is used as the config default, with no production guard yet.
- **Next recommended task:** ROADMAP M1 (product specification and evaluation plan).
- **Branch / commit:** `docs/tech-stack-visual-guide`, stacked on the unmerged `chore/docker-postgres`.

### 2026-12-12 Docker PostgreSQL + pgvector setup (Claude Code)

- **Objective:** a lightweight local Postgres + pgvector in Docker, without conflicting with the native PostgreSQL servers on 5432 and 5433.
- **Summary:**
  - `infra/compose.yaml` now defaults to `127.0.0.1:5434`, has no auto-restart, and is tuned for low RAM: a 512 MB cap, `shared_buffers=128MB`, `max_connections=30`, no parallel workers.
  - The health check now uses TCP, so it cannot report healthy before the init scripts finish.
  - The backend default `LEDGERLENS_DATABASE_URL` and both `.env.example` files now point at 5434.
- **Key files:** `infra/compose.yaml`, `infra/.env.example`, `backend/.env.example`, `backend/src/ledgerlens/core/config.py`, `docs/ARCHITECTURE.md`, `README.md`, `AGENTS.md`.
- **Environment:** Docker 29.10.1, Compose v5.8.1, Docker Desktop on WSL 2 (VM: about 2 GB RAM, 2 CPUs).
- **Commands run and actual results:**
  - `docker compose -f infra/compose.yaml config`: valid (loopback 5434, `restart: "no"`, 512 MB limit).
  - `pnpm run db:up`: the volume `ledgerlens_pgdata` was created and the container became healthy in about 60 s (first run, including the image pull).
  - Inside the container: PostgreSQL 18.7. The init log shows `01-extensions.sql` ran and printed `CREATE EXTENSION`. `pg_extension` lists `vector 0.8.7`, and `'[1,2,3]'::vector <-> '[1,2,4]'::vector` returned `1`. `shared_buffers` is 128MB and `max_connections` is 30.
  - From the host, `psql -h 127.0.0.1 -p 5434` connected as `ledgerlens@ledgerlens`.
  - Through the backend's own `get_settings().database_url`, using a throwaway `uv run --with psycopg[binary]` (no project dependency added), the connection succeeded and pgvector 0.8.7 was visible.
  - Idle memory: about 33 MiB of the 512 MiB cap.
  - Backend pytest: 4 passed. Ruff and mypy: clean.
- **Decisions:**
  - Port 5434 avoids the native servers.
  - Extension creation lives in the init script for now. The first Alembic migration (M2) must also run `CREATE EXTENSION IF NOT EXISTS vector`.
  - The database layer itself is still deferred (ADR-0003).
- **Outstanding issues:** none.
- **Next recommended task:** ROADMAP M1.
- **Branch / commit:** `main`, uncommitted (base `6e8b3db`).

### 2026-12-12 Repository bootstrap (Claude Code)

- **Objective:** monorepo foundation, quality tooling, CI, shared agent instructions and cross-agent workflow. No product features.
- **Summary:** FastAPI backend (typed settings, JSON logging, CORS, `GET /api/health`, 3 tests); Next.js 16 frontend with a landing page that checks backend connectivity from the browser; `infra/compose.yaml` for Postgres 18 + pgvector 0.8.7; root pnpm task runner; GitHub Actions CI; `AGENTS.md` (canonical) + `CLAUDE.md` (imports it); docs and ADRs 0001–0003.
- **Key files:** `backend/src/ledgerlens/{main.py,core/config.py,core/logging.py,api/}`, `backend/tests/test_health.py`, `frontend/src/app/page.tsx`, `frontend/src/components/backend-status.tsx`, `infra/compose.yaml`, `package.json`, `.github/workflows/ci.yml`, `AGENTS.md`, `CLAUDE.md`, `docs/*`.
- **Environment:** native Windows 11 (no WSL distro), Git Bash/PowerShell. Python 3.13.18 (uv-managed), uv 0.13.10, Node 22.13.1, pnpm 10.26.0, Git 2.45.2, Claude Code 2.1.346, Codex CLI 0.177.3 (ChatGPT login), `codex@openai-codex` Claude plugin 1.0.6 (user scope). Docker: **not installed**.
- **Commands run and actual results (local, Windows):**
  - `pnpm run setup`: locked installs succeeded (uv: 72 packages; pnpm lockfile up to date).
  - `pnpm run check` (final, after the review fixes): exit 0. ruff check ✔, ruff format --check ✔ (11 files), mypy strict ✔ (11 files), ESLint ✔, `next typegen && tsc --noEmit` ✔, pytest **4 passed**, `next build` ✔ (static `/`).
  - `git check-attr`: `*.cmd` → `eol: crlf`, `*.ico` → `binary: set`.
  - Backend smoke test: `uvicorn` started, `GET /api/health` → `200 {"status":"ok","version":"0.1.0"}`, `/docs` → 200, CORS preflight from `http://localhost:3000` allowed.
  - Frontend smoke test: `next start` served the page titled "LedgerLens" with the status widget. The in-browser fetch itself was **not** exercised (no browser automation); CORS is verified at the HTTP level.
  - Agent instructions: `claude -p` (no tools) quoted the AGENTS.md heading and the CLAUDE.md notes, confirming the `@AGENTS.md` import loads. `codex exec --sandbox read-only` quoted AGENTS.md, confirming Codex loads it natively.
  - **Not run:** `docker compose` (Docker missing), so the Postgres container, health check and `vector` extension are unverified. GitHub Actions has not run (nothing pushed).
- **Outstanding issues:** install Docker Desktop and run `pnpm run db:up` to verify the database. Push to trigger the first CI run. Codex prints MCP startup errors for `node_repl`/`cua_repl` from the user's global Codex config (unrelated to this repo).
- **Decisions:** ADR-0001 (monorepo, modular monolith, pnpm scripts as task runner), ADR-0002 (AGENTS.md canonical, repo-based handoff), ADR-0003 (DB provisioned, ORM and migrations deferred). Python 3.13 chosen over 3.14/3.15 for AI-ecosystem wheel coverage. mypy chosen for mature Pydantic support. pgvector 0.8.7 pinned over the four-day-old 1.0.0.
- **Independent review:** `codex review --uncommitted` (Codex CLI 0.177.3, read-only) returned 8 findings (5 × P2, 3 × P3). All 8 were verified and fixed:
  - `db:psql` ignored `POSTGRES_USER`/`POSTGRES_DB` overrides → set `PGUSER`/`PGDATABASE` in the container.
  - uvicorn loggers ignored `LOG_LEVEL` → reset them to `NOTSET`; regression test `tests/test_logging.py`.
  - CORS test depended on local `.env` → pinned the settings in the test.
  - The frontend showed success for any HTTP 200 → validate the health contract.
  - Node engine range was wider than the locked ESLint allows → `^22.13.0 || >=24`.
  - `doctor` could trigger installs → uses `uv python find`.
  - `.gitattributes` brace patterns were not supported by Git → one pattern per line.
  - M0 was marked complete before CI had run → corrected.

  No follow-up review was needed: the fixes are small and covered by the re-run checks.
- **Next recommended task:** ROADMAP M1.
- **Branch / commit:** `main`, uncommitted at time of writing (base `2533566`).
