# Tech stack

Every significant technology in the repository: what it is, why we use it, where it lives, how to check it, and its closest Node.js/TypeScript equivalent. **This file is the single source for versions.** The lockfiles (`backend/uv.lock`, `frontend/pnpm-lock.yaml`) are authoritative, and this file mirrors them. Design rationale lives in [ARCHITECTURE.md](ARCHITECTURE.md) and [decisions/](decisions/). Diagrams are in [VISUAL-GUIDE.md](VISUAL-GUIDE.md).

Last verified: **2026-12-20**, on the primary dev machine (Windows 11, Docker Desktop on WSL 2).

## Status legend

| Status | Meaning |
|---|---|
| **Implemented** | We wrote code or config for it, and it is in the repo |
| **Configured** | Config exists, but it has not been run in this environment |
| **Verified** | Run, with the result observed (date above) |
| **Deferred** | Exists or is decided, but intentionally parked (user decision: CI/CD and deployment come later) |
| **Planned** | Not in the repo yet. Arrives at the roadmap milestone shown |

## Summary

| Area | Technology | Version | Status |
|---|---|---|---|
| Backend language | Python | 3.13.18 | Verified |
| Python toolchain | uv | 0.13.10 | Verified |
| Web framework | FastAPI (on Starlette) | 0.168.0 (Starlette 1.10.0) | Implemented · Verified |
| ASGI server | Uvicorn | 0.56.0 | Verified |
| Validation | Pydantic | 2.14.4 | Implemented · Verified |
| Config | pydantic-settings | 2.16.4 | Implemented · Verified |
| Lint/format | Ruff | 0.17.7 | Verified |
| Type check | mypy (strict) | 2.4.1 | Verified |
| Tests | pytest (+ FastAPI `TestClient` / httpx2 2.18.1) | 9.2.0 | Verified (964 tests by default, including the real-Tesseract test; plus 2 `reference_env` tests run by `pnpm run check:reference` and 145 `postgres` tests run by `pnpm run check:db`) |
| PDF text layer | pypdfium2 (PDFium; BSD-3 / Apache-2.0) | 5.15.2 | Implemented · Verified (M2 rule baseline) |
| LLM provider SDK | openai (Apache-2.0; uses httpx2) | 3.68.0 | Implemented · Verified with mocked HTTP; two user-approved live prototype runs (2026-12-14) |
| Scenario specs | PyYAML (MIT; `safe_load` only), main dependency since M7.1 (was group `eval`), with `types-pyyaml` in `dev` | 6.0.4 | Implemented · Verified (M3 scenario builder, M7.1 demo case loader) |
| Synthetic PDFs | fpdf2 (LGPL-3.0; pulls fonttools), main dependency since M7.1 (was group `eval`) | 2.9.0 | Implemented · Verified (M2 generator, M7.1 rendered sample PDFs) |
| File uploads | python-multipart (Apache-2.0), the parser FastAPI needs for `UploadFile`, [ADR-0012](decisions/0012-demo-application.md) | 0.0.37 | Implemented · Verified (M7.1 upload endpoint tests) |
| Embedded dataset fonts | Liberation Sans 2.1.5 Regular/Bold/Italic (SIL OFL 1.1), vendored and hash-pinned in `synthetic/fonts/`, [ADR-0007](decisions/0007-self-contained-dataset-rendering.md) | 2.1.5 (official upstream release) | Implemented · Verified on Windows and on Linux; the direct Windows-to-Linux hash comparison of the final files matched (GPT, 2026-12-15) |
| Images | Pillow (MIT-CMU), main dependency | 13.0.0 | Implemented · Verified (seeded scans, OCR page images) |
| OCR engine | Tesseract (Apache-2.0), system install via the command line, [ADR-0005](decisions/0005-tesseract-ocr-baseline.md) | 5.5.3 (UB Mannheim build 20260724) | Implemented · Verified (mocked tests + real-engine integration test on the 8 tuning scans) |
| Frontend runtime | Node.js | 22.13.1 (engines: `^22.13.0 \|\| >=24`) | Verified |
| JS package manager | pnpm | 10.26.0 | Verified |
| Frontend framework | Next.js (App Router, Turbopack) | 16.5.1 | Implemented · Verified |
| UI library | React | 19.3.1 | Implemented · Verified |
| Language | TypeScript (strict) | 5.9.3 | Verified |
| Styling | Tailwind CSS | 4.3.3 | Implemented · Verified |
| Lint | ESLint (+ eslint-config-next) | 10.17.0 | Verified |
| Database | PostgreSQL (Docker) | 18.7 | Configured · Verified |
| Vector search | pgvector extension 0.8.7; `pgvector` Python 0.5.1 (MIT, SQLAlchemy `Vector`), [ADR-0009](decisions/0009-hybrid-retrieval-local-embeddings.md) | 0.8.7 / 0.5.1 | Implemented · Verified (M4 dense search, HNSW cosine index) |
| Containers | Docker Engine / Compose | 29.10.1 / v5.8.1 | Verified (database only) |
| CI | GitHub Actions | `ci.yml` | Configured · **Deferred** (no run observed) |
| Agents | Claude Code / Codex CLI / Codex plugin | 2.1.346 / 0.177.3 / 1.0.6 | Verified |
| ORM, migrations, driver | SQLAlchemy 2 (MIT), Alembic (MIT), psycopg 3 binary (LGPL-3.0), [ADR-0008](decisions/0008-persistence-and-database-tests.md) | 2.1.10 / 1.20.1 / 3.3.10 | Implemented · Verified (migrations `0001`–`0010`; `pnpm run check:db` on throwaway databases) |
| API contract | `openapi-typescript` (MIT, frontend dev dependency) generates `frontend/src/lib/api/schema.d.ts` from the committed, server-less OpenAPI export; `pnpm run api:types` / `api:check`, [ADR-0012](decisions/0012-demo-application.md) | 7.13.0 | Implemented · Verified (M7.1) |
| Frontend unit tests | Node's built-in test runner (`node --test`, `--experimental-strip-types`): pure helpers only (money, rate and date formatting, decimal comparison, the editable draft, URL parsing, evidence highlighting, validator failure text, the review target and the PDF fit zoom); no new dependency | Node 22.13.1 | Implemented · Verified (27 tests, part of `pnpm run test`; not yet in the dormant CI workflow) |
| Frontend API client | `openapi-fetch` (typed by the generated `paths`) | 0.17.0 | Implemented · Verified (M7.1 frontend) |
| Browser smoke test | `scripts/smoke/` (`pnpm run smoke`): a ~150-line driver over the Chrome DevTools Protocol, using Node's built-in `fetch` and `WebSocket` and a locally installed Chrome or Edge (`CHROME_PATH`). Playwright was not added: it would download its own browsers for eight read-only page checks. Not part of `pnpm run check` (needs running servers and the seed) | Node 22.13.1 | Implemented · Verified (M7.5: 16 screen checks, desktop and phone) |
| Demo seed | `ledgerlens.demo.seed` (`pnpm run demo:seed`): loads eight development cases through the public HTTP API with `urllib` (offline modes only); the same code is tested end to end through FastAPI's test client in `check:db` | stdlib | Implemented · Verified (M7.5) |
| Frontend server state | `@tanstack/react-query` (queries, job polling, invalidation) | 5.108.9 | Implemented · Verified (M7.1 frontend) |
| UI primitives | shadcn/ui (CLI 4.24.1, copied into `src/components/ui/`) on `radix-ui` 1.9.1, `class-variance-authority` 0.7.1, `cn` 0.5.2, `tw-animate-css` 1.5.0 (dev) | see left | Implemented · Verified (M7.1 frontend) |
| Icons | `lucide-react` | 1.94.0 | Implemented · Verified (M7.1 frontend) |
| PDF rendering | `pdfjs-dist` (client-only, module worker) | 6.5.438 | Implemented · Verified (M7.1 frontend) |
| Fonts | Inter and JetBrains Mono through `next/font/google` (self-hosted at build time) | Next 16.5.1 | Implemented · Verified (M7.1 frontend) |
| Embeddings | fastembed (Apache-2.0) on onnxruntime (MIT), BAAI/bge-small-en-v1.5 (MIT) pinned to Hugging Face commit `aa8f8b06`, [ADR-0009](decisions/0009-hybrid-retrieval-local-embeddings.md) | 0.10.0 / 1.32.0 | Implemented · Verified (M4; tests use a hashing stand-in; the M7.3 demo uses it through a per-text memo, and recorded investigations require it) |
| Lexical search, fusion | BM25 and RRF, written in Python (`ledgerlens/retrieval/`) | n/a | Implemented · Verified (M4) |
| Agent loop | Bounded investigation in Python (`ledgerlens/investigation/`), OpenAI Responses function tools through the existing `openai` SDK, [ADR-0010](decisions/0010-bounded-investigation.md) | n/a (no new dependency) | Implemented · Verified offline (M5; mock provider and mocked HTTP only, no live run) |
| AI stack (remaining) | reranker | none | **Planned** (an optional M6 experiment) |

---

## Backend

### Python 3.13
- **What:** the backend language. Most AI and ML libraries are Python-first, which is the main reason the backend isn't Node.
- **Why here:** 3.13 has the broadest wheel support across the AI ecosystem. 3.14 and 3.15 exist but are newer than many ML packages support.
- **Where:** `backend/.python-version` (`3.13`) and `requires-python = ">=3.13,<3.14"` in `backend/pyproject.toml`.
- **Verify:** `cd backend && uv run python --version`
- **Node analogy:** the Node.js runtime version pinned by `.nvmrc` plus `engines.node`.
- **Status:** Verified.

### uv
- **What:** an all-in-one Python tool. It installs Python itself, creates the virtual environment (`backend/.venv`), resolves and locks dependencies, and runs commands inside the environment.
- **Why here:** one fast tool instead of pyenv + pip + venv + pip-tools. The lockfile makes installs reproducible.
- **Where:** `backend/pyproject.toml` (dependencies; the `[dependency-groups] dev` group holds tooling) and `backend/uv.lock`.
- **Verify:** `uv sync --locked` (fails if the lock is stale) and `uv tree --depth 1`.
- **Node analogy:** pnpm + nvm combined. `pyproject.toml` ≈ `package.json`, `uv.lock` ≈ `pnpm-lock.yaml`, `.venv/` ≈ `node_modules/`, `uv run X` ≈ `pnpm exec X`, the dev group ≈ `devDependencies`.
- **Status:** Verified.

### FastAPI (on Starlette)
- **What:** an async web framework. Routes are plain functions with type hints. FastAPI validates requests and responses from those types and generates OpenAPI docs.
- **Why here:** typed contracts with little code, plus automatic `/openapi.json` for generating frontend types later.
- **Where:** `backend/src/ledgerlens/main.py` (the `create_app()` factory, CORS, docs toggle) and `api/router.py` (`/api` prefix) / `api/health.py`.
- **Verify:** `pnpm run dev:backend`, then open http://localhost:8000/api/health and http://localhost:8000/docs.
- **Node analogy:** **NestJS without the DI container.** `APIRouter` ≈ a controller, a route function ≈ a controller method, Pydantic models ≈ DTOs with `class-validator`, `Depends()` ≈ providers. The built-in Swagger is like `@nestjs/swagger`. Starlette, the layer underneath, ≈ Express/Fastify.
- **Status:** Implemented (health, and the M7.1 demo API: `api/{meta,demo,documents,extractions,jobs}.py`, errors as RFC 9457 problem details in `api/problems.py`) · Verified.
- **Note:** we install plain `fastapi`, not `fastapi[standard]`, whose extras (fastapi-cli, Jinja2, OpenTelemetry, …) we don't use. Individual extras are added only when a feature needs them: `python-multipart` for invoice uploads (M7.1).

### python-multipart
- **What:** the `multipart/form-data` parser that FastAPI's `UploadFile` and `File()` require.
- **Where:** `backend/src/ledgerlens/api/documents.py` (`POST /api/workspaces/{id}/documents`). The bytes are then checked by `demo/storage.py` (PDF signature, pdfium, 10 MB, 10 pages) before anything is stored.
- **Node analogy:** `multer` behind `@UseInterceptors(FileInterceptor())`.
- **Status:** Implemented · Verified (upload tests in `tests/api/`).

### Uvicorn
- **What:** the ASGI server that actually listens on a port and runs the FastAPI app.
- **Where:** the root `package.json` script `dev:backend`, which runs `uvicorn ledgerlens.main:app --reload --port 8000`. It is installed as `uvicorn[standard]`, which adds WatchFiles (fast `--reload`), httptools and websockets.
- **Verify:** the startup log shows `Uvicorn running on http://127.0.0.1:8000`.
- **Node analogy:** the `http.createServer().listen()` part. `--reload` ≈ `nodemon` or `tsx watch`.
- **Status:** Verified.

### Pydantic v2
- **What:** data validation and serialisation driven by type hints, with a Rust core.
- **Where:** response models (`HealthResponse` in `api/health.py`), and the base class of `Settings`.
- **Node analogy:** **Zod** (or class-validator DTOs). `BaseModel` ≈ `z.object()`, and validation errors become 422 responses automatically.
- **Status:** Implemented · Verified.

### pydantic-settings
- **What:** typed configuration loaded from environment variables and an optional `.env` file, validated at startup.
- **Where:** `backend/src/ledgerlens/core/config.py`. Variables use the `LEDGERLENS_` prefix, and the template is `backend/.env.example`. `database_url` is a `SecretStr`, so it never shows up in logs or reprs.
- **Verify:** `uv run python -c "from ledgerlens.core.config import get_settings; print(get_settings().environment)"`
- **Node analogy:** `@nestjs/config` with a Zod or Joi schema, plus `dotenv`.
- **Status:** Implemented · Verified.

### Logging (stdlib + small JSON formatter)
- **What:** Python's built-in `logging` module, with our ~40-line JSON formatter. Uvicorn's loggers are routed through it.
- **Where:** `backend/src/ledgerlens/core/logging.py`. `LEDGERLENS_LOG_JSON=false` switches to human-readable output.
- **Node analogy:** a minimal `pino`.
- **Status:** Implemented · Verified (regression test `tests/test_logging.py`).

### fpdf2
- **What:** a pure-Python PDF writer. It renders the synthetic invoices as digital PDFs with a real text layer, and wraps the synthetic scans' JPEGs (embedded verbatim) in image-only PDFs. It pulls in fonttools.
- **Where:** `backend/src/ledgerlens/synthetic/render.py`. A main dependency since M7.1: the demo API renders the investigation cases' sample PDFs with it (until then it lived in the `eval` group).
- **Why this one:** small and pure Python, with type hints, and output that is byte-reproducible with a fixed creation date. LGPL-3.0 is fine for an unmodified library dependency.
- **Status:** Implemented · Verified (`tests/synthetic/`).

### PyYAML
- **What:** the standard YAML parser. It reads the hand-written matching scenario specs and the supplier master.
- **Where:** `backend/src/ledgerlens/synthetic/scenarios.py` (a main dependency since M7.1, because the demo API loads case worlds through this module). Specs are parsed with `yaml.safe_load` only, which builds plain data and never Python objects, and then validated by Pydantic models with `extra="forbid"`.
- **Why:** YAML is easier than JSON to read and review as hand-written specs. PyYAML was already installed through `uvicorn[standard]`, so it adds no new package; it is now declared directly because our code imports it.
- **Node analogy:** `js-yaml` with its safe schema, followed by a zod `.strict()` schema.
- **Status:** Implemented · Verified (`tests/synthetic/test_scenarios.py`).

### Pillow
- **What:** the standard Python imaging library. It degrades the synthetic scans (rotation with an enlarged canvas, blur, contrast, seeded additive noise, JPEG) and writes the PNG page images given to OCR.
- **Where:** `backend/src/ledgerlens/synthetic/scan.py`, `backend/src/ledgerlens/extraction/ocr.py`. It was transitive through fpdf2 and is now a **direct main dependency** (M2 step 8), because product-side OCR code imports it.
- **Reproducibility:** no global random state, and `Image.effect_noise` is not used because it takes no seed. The scan bytes depend on the Pillow/libjpeg version, which `uv.lock` pins and each dataset manifest records.
- **Status:** Implemented · Verified (`tests/synthetic/test_extraction_dataset.py`, including a cross-process reproduction test).

### Tesseract (system program, not a Python package)
- **What:** the open-source OCR engine, used by the rules-v2 baseline for image-only PDFs ([ADR-0005](decisions/0005-tesseract-ocr-baseline.md)). It is called through `subprocess` with an argument list, no shell, a timeout, `-l eng` and `OMP_THREAD_LIMIT=1`. Its version and language-data hash are recorded per run.
- **Where:** `backend/src/ledgerlens/extraction/ocr.py`. Install and verify with `docs/OCR-SETUP.md`.
- **Node analogy:** shelling out to a CLI with `child_process.execFile` (never `exec`).
- **Status:** Implemented · Verified.
  - The mocked tests run everywhere.
  - On the dev machine, with Tesseract 5.5.3 installed, the integration test OCRs all 8 tuning scans and requires exact header fields, totals and item codes, plus repeatable output.
  - Where Tesseract is absent, as in CI, that test is skipped.

### pypdfium2
- **What:** Python bindings for PDFium, Chrome's PDF engine, shipped as prebuilt wheels. It reads the text layer of digital PDFs for the rule-based extraction baseline, and rasterises pages for the synthetic scans and for OCR.
- **Where:** `backend/src/ledgerlens/extraction/rules_baseline.py`. It's a main dependency, because extraction is product code. It ships no type information, so mypy ignores missing imports for it (`[[tool.mypy.overrides]]`).
- **Status:** Implemented · Verified (`tests/extraction/test_rules_baseline.py`).
- **Fonts (ADR-0007):** PDFium draws a non-embedded font with a substitute from the host. The v1 datasets' scans therefore regenerate byte for byte only on the Windows reference host, checked by `pnpm run check:reference`. New datasets embed the pinned Liberation Sans fonts.

### openai (OpenAI Python SDK)
- **What:** the official client for the OpenAI API. LedgerLens uses the **Responses API** with a PDF `input_file` (the API passes the model both the text layer and page images) and **strict Structured Outputs** (a JSON schema mirroring `Invoice`).
- **Where:** `backend/src/ledgerlens/evaluation/openai_provider.py` (`OpenAIProvider`, `make_client`, `EXTRACTION_SCHEMA`, `PROMPT`). The key is `OPENAI_API_KEY`, read as a `SecretStr` from the environment or the git-ignored `backend/.env` (template: `backend/.env.example`).
- **Why this one:** the native SDK, as requested; it sits behind the provider-independent `ExtractionProvider` protocol, so metrics, budget and leakage checks are unchanged.
- **Safety:** SDK retries are disabled (`max_retries=0`) so the harness accounts for every attempt; `max_output_tokens` bounds each call; `store=False`; a run with this provider needs the explicit `--allow-live` CLI flag. Tests use the real SDK over `httpx2.MockTransport` with a fake key and a socket guard: no network, no cost.
- **Node analogy:** the `openai` npm package; `httpx2.MockTransport` ≈ `nock` / `msw` for HTTP mocking.
- **Status:** Implemented · Verified with mocked HTTP in tests; two user-approved live prototype runs on 2026-12-14 (gpt-5.4-mini, gpt-6-luna). The M2 step 7 series (Pipeline B prompt `openai-extract-raw-v1`) ran its user-approved pilot and repeats on 2026-12-14 (438 calls, $0.546434 confirmed; results in `evaluations/results/2026-12-14-m2-07-amount-format/`).

### Ruff
- **What:** a linter and formatter in one tool, written in Rust.
- **Where:** `[tool.ruff]` in `backend/pyproject.toml`. Rules include bugbear, pyupgrade, bandit security (`S`) and timezone-aware datetimes (`DTZ`).
- **Verify:** `pnpm run lint:backend`, or `pnpm run format` to fix formatting.
- **Node analogy:** ESLint + Prettier in one binary.
- **Status:** Verified.

### mypy (strict, with the Pydantic plugin)
- **What:** a static type checker. Python type hints are not enforced at runtime, and mypy is what makes them count.
- **Where:** `[tool.mypy]` in `backend/pyproject.toml` (`strict = true`).
- **Verify:** `pnpm run typecheck:backend`
- **Node analogy:** `tsc --noEmit` with `strict: true`.
- **Status:** Verified.

### pytest
- **What:** the test runner. Tests are plain `test_*` functions using `assert`. The FastAPI `TestClient` (built on httpx) calls the app in-process, with no real server.
- **Where:** `backend/tests/` and `[tool.pytest.ini_options]` in `pyproject.toml`.
- **Verify:** `pnpm run test` (4 tests: health, CORS allow/deny, log levels).
- **Node analogy:** Jest/Vitest, with `TestClient` ≈ **supertest**. `TestClient` needs the dev dependency `httpx2`: Starlette 1.10 deprecates using the older `httpx` for this.
- **Status:** Verified.

## Frontend

### Node.js and pnpm
- **What:** the JS runtime and a disk-efficient package manager with strict dependency isolation.
- **Where:** `engines` and `packageManager: pnpm@10.26.0` in `frontend/package.json` and in the root `package.json`. `@types/node` is `^22` (22.20.8 locked), matching the Node 22 runtime. `frontend/pnpm-workspace.yaml` exists only to list `ignoredBuiltDependencies` (sharp, unrs-resolver: their install scripts are skipped). The frontend is **not** part of a workspace.
- **Verify:** `pnpm run doctor` and `pnpm --dir frontend install --frozen-lockfile`.
- **Status:** Verified.

### Next.js 16 (App Router, Turbopack)
- **What:** the React framework: routing, server and client components, bundling (Turbopack) and production builds.
- **Where:** `frontend/src/app/` (`layout.tsx`, `providers.tsx`, `/cases`, `/w/[ws]`, `/w/[ws]/documents/[doc]`) and `frontend/next.config.ts` (`cacheComponents`, `partialPrefetching`, the Tailwind Turbopack loader).
- **Verify:** `pnpm run dev:frontend` serves http://localhost:3000, and `pnpm run build` prerenders `/` and `/cases` statically and the workspace and playground routes as partial prerenders.
- **Cache Components:** dynamic route pages read `params` inside `<Suspense>` (`params.then(...)`), and client components that call `usePathname` or `useParams` sit inside a Suspense boundary, or the build fails.
- **Important:** Next 16 APIs differ from older docs. Read `frontend/AGENTS.md` and the version-matched docs in `frontend/node_modules/next/dist/docs/`.
- **Status:** Implemented (M7.1 demo screens: Cases, Workspace, Extraction playground; M7.2: Invoice history, Invoice detail with the three-way comparison) · Verified.

### React 19
- **Where:** the interactive panels under `frontend/src/features/` and `frontend/src/components/` are client components (`"use client"`); page shells stay server components.
- **Status:** Implemented · Verified (the M7.1 journey was driven end to end in headless Chrome against the dev servers; no browser test is committed yet, see M7.5).

### TypeScript (strict)
- **Where:** `frontend/tsconfig.json` (`strict: true`, the `@/*` → `src/*` alias). The `typecheck` script runs `next typegen && tsc --noEmit`, because `typegen` generates the route types (for example `LayoutProps`).
- **Verify:** `pnpm run typecheck:frontend`
- **Status:** Verified.

### Tailwind CSS 4
- **What:** utility-first CSS. v4 is configured from CSS (`@import "tailwindcss"` in `src/app/globals.css`), so there is no `tailwind.config.js`.
- **Where:** `globals.css`, plus the `@tailwindcss/turbopack` loader in `next.config.ts`. There is no PostCSS config. `globals.css` holds the M7 design tokens (M7-PLAN §10) in the shadcn variable format, mapped with `@theme inline`.
- **Status:** Implemented · Verified (via the build).

### Data and UI libraries (M7.1 frontend)
- **openapi-fetch:** one client, `frontend/src/lib/api/client.ts`, typed by the generated `paths`. Errors become an `ApiError` carrying the RFC 9457 problem `code`. Node equivalent: a typed fetch wrapper.
- **TanStack Query:** `frontend/src/lib/api/hooks.ts`. Thin `useXxx` hooks; `useJob` polls every second until a terminal status; mutations never retry, and a 4xx is never retried.
- **shadcn/ui:** components copied by the CLI into `frontend/src/components/ui/` (configured by `frontend/components.json`), built on Radix (`radix-ui`), `class-variance-authority` and `cn` (shadcn's class-merging package, replacing `clsx` and `tailwind-merge`). We own and edit the copies.
- **lucide-react:** icons. Status is never shown by colour alone: always an icon plus text.
- **pdfjs-dist:** `frontend/src/features/playground/pdf-viewer.tsx` loads it by dynamic import in the browser only, with its module worker, and draws highlight boxes from the API's field locations over the canvas.
- **Status:** Implemented · Verified (lint, typecheck, build, and the manual headless journey).

### Frontend unit tests (Node test runner)
- **What:** `node --test` with type stripping runs `src/**/*.test.ts` directly, with no bundler or test framework. Only pure modules are tested (they use type-only imports, which stripping erases); `tsconfig.json` sets `allowImportingTsExtensions` so the tests can import `./format.ts` as Node requires.
- **Verify:** `pnpm run test:frontend`
- **Node analogy:** exactly this; Vitest or Jest would add a dependency for no gain at this size. Component and browser tests are an M7.5 decision.
- **Status:** Implemented · Verified.

### ESLint 10
- **Where:** `frontend/eslint.config.mjs` (flat config: `core-web-vitals` plus TypeScript rules from `eslint-config-next`).
- **Verify:** `pnpm run lint:frontend`
- **Status:** Verified.

## Data and infrastructure

### PostgreSQL 18 in Docker Compose
- **What:** the relational database, run in a container only for local development. The apps themselves run natively.
- **Where:** `infra/compose.yaml`, with optional overrides in `infra/.env` (template `infra/.env.example`).
  - Bound to **127.0.0.1:5434** (loopback only; 5432 and 5433 are native servers on the dev machine).
  - Named volume `ledgerlens_pgdata`.
  - TCP `pg_isready` health check.
  - Low-RAM tuning: a 512 MB cap, `shared_buffers=128MB`, `max_connections=30`.
  - `restart: "no"`.
- **Credentials:** local-only defaults in `infra/compose.yaml`, overridable through `POSTGRES_*` variables. The backend reads `LEDGERLENS_DATABASE_URL`, whose default matches. Never commit real credentials.
- **Verify:** `pnpm run db:up` (waits until healthy), `pnpm run db:psql`, or `docker compose -f infra/compose.yaml ps`. pgAdmin can connect to 127.0.0.1:5434.
- **Node analogy:** the usual `docker-compose.yml` with a `postgres` service, next to a NestJS app.
- **Status:** Configured · Verified (PostgreSQL 18.7, healthy, about 33 MiB idle). Used by the M3 persistence layer (ADR-0008). Tests use throwaway databases only.

### pgvector
- **What:** a Postgres extension that adds a `vector` column type and similarity operators and indexes, for semantic search (RAG).
- **Where:** created by `infra/postgres/init/01-extensions.sql` on the **first** initialisation of the volume, and by Alembic migration `0001` (`CREATE EXTENSION IF NOT EXISTS vector`) on any database.
- **Verify:** in psql, `\dx` lists `vector 0.8.7`, and `SELECT '[1,2,3]'::vector <-> '[1,2,4]'::vector;` returns `1`.
- **Status:** Implemented · Verified. Since M4, `contract_chunk.embedding` is a `vector(384)` column with an HNSW `vector_cosine_ops` index (migration `0004`). The Python package `pgvector` provides the SQLAlchemy `Vector` type and `cosine_distance`.

### fastembed and the pinned embedding model
- **What:** fastembed runs ONNX exports of embedding models on onnxruntime: CPU-only, with no PyTorch and no API. LedgerLens uses BAAI/bge-small-en-v1.5 (384 dimensions) from `Qdrant/bge-small-en-v1.5-onnx-Q`.
- **Where:** `backend/src/ledgerlens/retrieval/embeddings.py`. The model is pinned to commit `aa8f8b060edb00e03bfdd08813a2949946c8ba55`, and the SHA-256 of all 7 files is checked before loading. The files live in `~/.cache/ledgerlens/models/`, outside the repository, and are downloaded only with `--allow-download`.
- **Why:** it is free, offline and reproducible (ADR-0009). Tests use `HashEmbedder`, so CI never downloads a model.
- **Node analogy:** like running `@xenova/transformers` (transformers.js) locally instead of calling an embeddings API.
- **Status:** Implemented · Verified (the M4 evaluation; two runs gave identical rankings).

### Docker Desktop
- **Where:** used only for PostgreSQL. The Docker VM on the dev machine has about 2 GB RAM and 2 CPUs, so keep added services lightweight.
- **Status:** Verified.

## Repository tooling

### Root task runner (`package.json` scripts)
- **What:** the root `package.json` has **no dependencies**. Its scripts delegate to `uv --directory backend …` and `pnpm --dir frontend …`.
- **Commands:** `setup`, `dev:*`, `db:*`, `lint`, `format`, `typecheck`, `test` (since M7.1 `test:backend` then `test:frontend`), `build`, `check`, `doctor`, and since M7.1 `api:types` (export the OpenAPI schema, generate the TypeScript types) and `api:check` (`scripts/api-check.mjs`: fails if either committed file is stale; part of `check`).
- **Node analogy:** exactly what it looks like: npm scripts as a cross-platform Makefile ([ADR-0001](decisions/0001-monorepo-modular-monolith.md)).
- **Status:** Verified (`pnpm run check` exits 0).

### `scripts/doctor.mjs`
- **What:** a read-only toolchain check (node, pnpm, uv, Python 3.13, git, docker, claude, codex).
- **Verify:** `pnpm run doctor`
- **Status:** Verified.

### Git hygiene
- `.gitignore`: secrets, `.venv`, `node_modules`, build output, agent-local files, restricted evaluation data.
- `.gitattributes`: LF line endings everywhere except `.cmd`, `.bat` and `.ps1`.
- `.editorconfig`: basic formatting defaults.
- `.claude/settings.json`: denies agent **reads** of `.env`, key and restricted-data files. In practice Claude Code also refuses to **write** `backend/.env`, so developers create it themselves.
- **Status:** Implemented · Verified (`git check-ignore`, `git check-attr`).

### GitHub Actions CI
- **Where:** `.github/workflows/ci.yml`. Two parallel jobs (backend: locked install, Ruff, mypy, pytest; frontend: frozen install, lint, typecheck, build). Actions are pinned to commit SHAs, permissions are `contents: read`, and there are no secrets or LLM calls.
- **Triggers:** pull requests and pushes to `main`.
- **Status:** Configured · **Deferred**. No run has been observed or checked from this machine (the `gh` CLI is not installed). The workflow does **not** start a Postgres service yet; it doesn't need one until M3.

### Coding agents
- **Claude Code 2.1.346:** reads `CLAUDE.md` → `@AGENTS.md`.
- **Codex CLI 0.177.3:** reads `AGENTS.md` natively. Logged in with ChatGPT.
- **The `codex@openai-codex` plugin 1.0.6:** lets Claude Code request Codex reviews, delegate tasks and transfer sessions.
- **Where:** `AGENTS.md`, `CLAUDE.md`, `frontend/AGENTS.md`, [AGENT-WORKFLOW.md](AGENT-WORKFLOW.md).
- **Status:** Verified (both agents quoted the loaded instructions; a Codex review ran on the bootstrap).

## Inconsistencies found (2026-12-12)

Open items are listed for the user to decide on.

1. ~~**`fastapi[standard]` is broader than needed.**~~ **Fixed 2026-12-12:** replaced by `fastapi` + `uvicorn[standard]`, with `httpx2` as a dev dependency. The backend lock went from 72 to 37 packages.
2. ~~**`@types/node` was `^20`** while the engines require Node 22.~~ **Fixed 2026-12-12:** now `^22` (22.20.8).
3. **CI runs on Node `22`** (latest 22.x), while local is 22.13.1. That's compatible, but not the identical patch version.
4. **The config default for `database_url` contains the local Docker password** (also in `infra/compose.yaml` and `.env.example`). It's local-only and documented, but production must always set `LEDGERLENS_DATABASE_URL`, and there is no guard for that yet (planned with the database layer in M3).
5. **The bootstrap log entry in [STATUS.md](STATUS.md) says "Docker: not installed".** That was true at the time; it's historical, and the newer entry supersedes it.
