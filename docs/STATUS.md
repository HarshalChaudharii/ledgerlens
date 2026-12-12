# Status

## Current state

- **Focus (user decision, 2026-12-12):** core implementation first. CI/CD, Docker and deployment are **deferred**. `.github/workflows/ci.yml` and `infra/compose.yaml` stay as dormant scaffolding and are not acceptance gates for now. Keep the code portable (env-based config) so they can be enabled later.
- **Milestone:** M0 is accepted on local verification. M1 (product specification and evaluation plan) has not started.
- **Local database:** native PostgreSQL 18 on Windows at `localhost:5433`, with role and database `ledgerlens` (created in pgAdmin). The connection URL lives only in the git-ignored `backend/.env`. pgvector is **not** installed yet; it is needed from M4, and on Windows it must be built from source (see `docs/ARCHITECTURE.md`).
- **Next actions:** (1) the user enables LOGIN on the `ledgerlens` role and creates `backend/.env`; (2) draft the product specification and evaluation plan (ROADMAP M1) for user approval. Do not write product code before M1 is approved.
- **Blockers:** none for M1.
- **File ownership / active branches:** none.

## Log

Newest first. Use the template in `docs/AGENT-WORKFLOW.md`.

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
