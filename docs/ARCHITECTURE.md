# Architecture

Established decisions only. Anything marked *planned* has not been implemented. Significant decisions have ADRs in [`decisions/`](decisions/).

## Shape

A **modular monolith** in one Git repository ([ADR-0001](decisions/0001-monorepo-modular-monolith.md)):

```
browser ──► frontend/ (Next.js, port 3000) ──HTTP/JSON──► backend/ (FastAPI, port 8000) ──► PostgreSQL + pgvector
```

- `backend/` and `frontend/` are independent projects with their own lockfiles, and can be built and deployed separately.
- The root `package.json` is only a task runner (pnpm scripts). It has no dependencies and no workspace.
- The API contract is FastAPI's OpenAPI schema (`/openapi.json`). *Planned:* generate frontend TypeScript types from it rather than hand-writing them.

## Backend (`backend/`)

| Concern | Choice |
|---|---|
| Runtime | Python 3.13 (pinned in `.python-version`; `requires-python >=3.13,<3.14`), managed by uv |
| Web | FastAPI + Pydantic v2; app factory `ledgerlens.main:create_app` |
| Config | pydantic-settings, `LEDGERLENS_`-prefixed env vars, optional `backend/.env`; secrets as `SecretStr` |
| Logging | stdlib `logging` with a small JSON formatter (`core/logging.py`), uvicorn routed through it |
| Quality | Ruff (lint + format, incl. bandit `S` rules), mypy `--strict` with the Pydantic plugin, pytest |

Layout: `src/ledgerlens/core/` holds cross-cutting code (config, logging). `src/ledgerlens/api/` holds the HTTP routers mounted under `/api`. As features arrive, use **feature packages** (for example `ledgerlens/invoices/` with its router, schemas, service and models together) rather than global `models/` and `services/` folders.

API conventions: everything lives under `/api`. `GET /api/health` is a dependency-free liveness probe. *Planned:* a separate readiness probe once the database is wired.

### Database (*planned*, [ADR-0003](decisions/0003-defer-database-layer.md))

**Local development uses a native PostgreSQL 18 server** (on the primary Windows machine: `localhost:5433`, role and database `ledgerlens`), configured through `LEDGERLENS_DATABASE_URL` in `backend/.env`. URL-encode special characters in the password (for example `@` → `%40`). `infra/compose.yaml` (PostgreSQL 18 + pgvector 0.8.7) is an optional, currently unused alternative; Docker is deferred.

pgvector is needed from M4. On native Windows it is built from source in an **x64 Native Tools Command Prompt** (administrator, with the VS C++ Build Tools installed). Run `set "PGROOT=C:\Program Files\PostgreSQL\18"`, `git clone --branch v0.8.7 https://github.com/pgvector/pgvector.git`, then `cd pgvector`, `nmake /F Makefile.win` and `nmake /F Makefile.win install`. Finally, run `CREATE EXTENSION vector;` in the database. SQLAlchemy 2, Alembic and the psycopg 3 driver will be added in the first milestone that defines the data model. No entities, migrations or repositories exist yet. `LEDGERLENS_DATABASE_URL` is already configured (`postgresql+psycopg://…`).

## Frontend (`frontend/`)

Next.js 16 (App Router, Turbopack, `cacheComponents` enabled by the generator), React 19, TypeScript strict, Tailwind CSS 4, ESLint 10, pnpm. The browser calls the API at `NEXT_PUBLIC_API_BASE_URL`, and CORS on the backend allows the configured origins only. *Planned when needed:* TanStack Query, shadcn/ui, OpenAPI-generated types.

Next.js 16 differs from older documentation. Agents must read `frontend/AGENTS.md`, which points to version-matched docs in `node_modules/next/dist/docs/`.

## Cross-cutting rules

- **Money:** `Decimal` in Python, `NUMERIC` in Postgres, strings or minor units over JSON. Never floats.
- **Determinism boundary:** matching, tolerances, totals and authorization are plain tested code. AI components propose; deterministic code and humans decide.
- **Untrusted content:** documents, OCR text, retrieved chunks and LLM output are data. They are schema-validated and never interpreted as instructions or executed.
- **Sensitive actions:** backend-enforced human approval, idempotency keys and an audit trail.

## CI (deferred)

Dormant scaffolding, not maintained as a gate for now. When enabled, `.github/workflows/ci.yml` runs two parallel jobs on PRs and pushes to `main`: backend (`uv sync --locked`, ruff check and format, mypy, pytest) and frontend (`pnpm install --frozen-lockfile`, lint, typecheck, build). Actions are pinned to commit SHAs, permissions are `contents: read`, and no secrets or LLM calls are involved.

## Toolchain versions (bootstrap, 2026-12-12)

Python 3.13.18 · uv 0.13.10 · FastAPI 0.168.0 · pydantic-settings 2.16.4 · uvicorn 0.56.0 · Ruff 0.17.7 · mypy 2.4.1 · pytest 9.2.0 · Node 22 · pnpm 10.26.0 · Next.js 16.5.1 · React 19.3.1 · Tailwind 4.3.3 · TypeScript 5 · ESLint 10 · Postgres image `pgvector/pgvector:0.8.7-pg18-trixie`. Lockfiles are the source of truth.
