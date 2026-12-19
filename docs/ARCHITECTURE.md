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

Layout: `src/ledgerlens/core/` holds cross-cutting code (config, logging). `src/ledgerlens/api/` holds the HTTP routers mounted under `/api`. As features arrive, use **feature packages** matching the pipeline in PRODUCT-SPEC §3: `extraction/`, `matching/`, `retrieval/`, `investigation/`, `review/`, each with its own router, schemas, service and models together rather than global `models/` and `services/` folders.

API conventions: everything lives under `/api`. `GET /api/health` is a dependency-free liveness probe. *Planned:* a separate readiness probe once the database is wired.

### Database ([ADR-0003](decisions/0003-defer-database-layer.md), [ADR-0008](decisions/0008-persistence-and-database-tests.md))

**Local development database: Docker Compose** (`infra/compose.yaml`, run with `pnpm run db:up`):

- Image: `pgvector/pgvector:0.8.7-pg18-trixie` (PostgreSQL 18.7 + pgvector 0.8.7).
- Address: `127.0.0.1:5434`, loopback only. Port 5434 avoids native PostgreSQL servers on 5432 and 5433.
- Storage: the named volume `ledgerlens_pgdata`.
- Health check: `pg_isready` over TCP, which passes only after the init scripts have finished.
- No auto-restart: the database runs only when started.
- Low-RAM tuning: a 512 MB container cap, `shared_buffers=128MB`, `max_connections=30` and no parallel query workers. Raise these if a workload needs it (for example large HNSW index builds need more `maintenance_work_mem`).
- Credentials: `POSTGRES_*` variables, overridable in `infra/.env`. The backend reads `LEDGERLENS_DATABASE_URL`, whose default matches the compose defaults. URL-encode special characters in passwords.
- pgvector: `infra/postgres/init/01-extensions.sql` creates the `vector` extension when the volume is first initialised. The first Alembic migration (M3, per ADR-0004) must also run `CREATE EXTENSION IF NOT EXISTS vector`, so that any other database (CI, hosted) gets it through the normal migration path.

`pnpm run db:destroy` deletes the volume and all its data.

**Persistence (M3, ADR-0008):**
- **Libraries:** SQLAlchemy 2 with the psycopg 3 driver. The engine and session code is in `backend/src/ledgerlens/db/`.
- **Migrations:** Alembic, in `backend/migrations/`, applied with `pnpm run db:migrate`. `0001` enables pgvector; `0002` creates the M3 domain tables (`ledgerlens/db/models.py`); `0003` adds `match_outcome` and the printed supplier fields; `0004` adds `contract_version` and `contract_chunk` (pgvector `vector(384)` with an HNSW cosine index, M4). `ledgerlens/matching/repository.py` is the only matching module that uses SQLAlchemy: it maps rows to the pure records, and stores an invoice, its outcome and its exceptions in one transaction.
- **Money:** stored as `NUMERIC(15,2)` and read back as `Decimal`.
- **Tests:**
  - Database tests (`pnpm run check:db`, mandatory at M3 handoffs) each create a throwaway `ledgerlens_test_<hex>` database and drop it afterwards. They never touch the development database.
  - They fail explicitly when PostgreSQL is down.

### Investigation (M5, [ADR-0010](decisions/0010-bounded-investigation.md))

`backend/src/ledgerlens/investigation/` investigates one detected exception and returns a `Recommendation`.
- **Tools:** seven typed, read-only tools, scoped in code to the exception's PO, supplier and `as_of`. Denials disclose nothing.
- **Contract search:** M4 retrieval, filtered by the supplier's contract versions before ranking.
- **Version rule:** `versions.py` resolves applicability from metadata, with ties kept.
- **Decision tables:** `decision.py` holds them (configuration A's logic), and the impact amounts are computed in `Decimal`.
- **Validator:** `validator.py` checks the citations structurally. Any failure downgrades to `abstain`.
- **Runner:** `runner.py` runs configurations A, B and C with the same limits and the spec's deterministic rules (duplicate first, missing-authorization escalation).

Records are read from in-memory M3 records. Recommendations go to a journal file, written before validation. No table is added until M7.

## Frontend (`frontend/`)

Next.js 16 (App Router, Turbopack, `cacheComponents` enabled by the generator), React 19, TypeScript strict, Tailwind CSS 4, ESLint 10, pnpm. The browser calls the API at `NEXT_PUBLIC_API_BASE_URL`, and CORS on the backend allows the configured origins only. *Planned when needed:* TanStack Query, shadcn/ui, OpenAPI-generated types.

Next.js 16 differs from older documentation. Agents must read `frontend/AGENTS.md`, which points to version-matched docs in `node_modules/next/dist/docs/`.

## Cross-cutting rules

- **Money:** `Decimal` in Python, `NUMERIC` in Postgres, strings or minor units over JSON. Never floats.
- **Determinism boundary:** matching, tolerances, totals and authorization are plain tested code. AI components propose; deterministic code and humans decide.
- **Untrusted content:** documents, OCR text, retrieved chunks and LLM output are data. They are schema-validated and never interpreted as instructions or executed.
- **No financial execution:** the agent outputs a recommendation from a closed label set, with citations checked deterministically, or abstains. Review is simulated and recorded. Approval enforcement and idempotency are deferred ([ADR-0004](decisions/0004-applied-ai-scope.md)).

## CI (deferred)

Dormant scaffolding, not maintained as a gate for now. When enabled, `.github/workflows/ci.yml` runs two parallel jobs on PRs and pushes to `main`: backend (`uv sync --locked`, ruff check and format, mypy, pytest) and frontend (`pnpm install --frozen-lockfile`, lint, typecheck, build). Actions are pinned to commit SHAs, permissions are `contents: read`, and no secrets or LLM calls are involved.

## Toolchain versions

See [TECH-STACK.md](TECH-STACK.md), the single source for versions. For diagrams, see [VISUAL-GUIDE.md](VISUAL-GUIDE.md).
