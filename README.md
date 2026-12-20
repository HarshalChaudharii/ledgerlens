# LedgerLens

An applied-AI project on accounts payable. It does multimodal invoice extraction with deterministic validation, hybrid retrieval (BM25 + embeddings + RRF) over contracts, and runs a bounded tool-using agent that investigates exceptions. The agent gives evidence-cited recommendations or abstains. Accuracy, latency, cost and prompt-injection resistance are all measured reproducibly.

> **Status:** foundation (M0) and the specification and evaluation plan (M1) are complete: [`docs/PRODUCT-SPEC.md`](docs/PRODUCT-SPEC.md) and [`docs/EVALUATION.md`](docs/EVALUATION.md). No product features are implemented yet. See [`docs/STATUS.md`](docs/STATUS.md) and [`docs/ROADMAP.md`](docs/ROADMAP.md).

## Repository layout

| Path | Contents |
|---|---|
| `backend/` | Python 3.13 · FastAPI · Pydantic · uv |
| `frontend/` | Next.js 16 (App Router) · TypeScript strict · Tailwind 4 · pnpm |
| `evaluations/` | Benchmarks, datasets, experiment configs and results (empty for now) |
| `docs/` | Product spec, architecture, [tech stack](docs/TECH-STACK.md), [visual guide](docs/VISUAL-GUIDE.md), roadmap, status, evaluation, agent workflow, ADRs |
| `infra/` | Local Docker Compose (PostgreSQL 18 + pgvector) |
| `scripts/` | Dev utilities (`doctor.mjs`) |
| `AGENTS.md`, `CLAUDE.md` | Instructions for coding agents |

## Prerequisites

- [uv](https://docs.astral.sh/uv/) 0.13+ (installs Python 3.13 automatically)
- Node.js 22.13+ or 24+ (required by the locked ESLint 10) and pnpm 10 (`corepack enable` or a standalone install)
- Docker Desktop (Compose v2), for the development database only. The apps run natively.

Run `pnpm run doctor` to check your toolchain.

## Quick start

```bash
pnpm run setup                      # locked installs: uv sync --locked + pnpm install --frozen-lockfile
pnpm run db:up                      # PostgreSQL 18 + pgvector on 127.0.0.1:5434 (waits until healthy)
cp backend/.env.example backend/.env           # optional: the defaults already match the Docker database
cp frontend/.env.example frontend/.env.local   # optional

# two terminals:
pnpm run dev:backend                # http://localhost:8000/api/health  ·  docs at /docs
pnpm run dev:frontend               # http://localhost:3000 shows backend connectivity
```

## Commands (repo root)

| Command | Does |
|---|---|
| `pnpm run check` | Everything CI does: lint, typecheck, test, build |
| `pnpm run lint` / `format` | Ruff + ESLint / Ruff formatter |
| `pnpm run typecheck` | mypy (strict) + `tsc --noEmit` |
| `pnpm run test` | pytest + frontend unit tests (Node's built-in test runner) |
| `pnpm run build` | Next.js production build |
| `pnpm run db:up` / `db:down` / `db:logs` / `db:psql` | Start (and wait for healthy), stop, view logs, open psql |
| `pnpm run db:destroy` | Stop the database **and delete all its data** |

Backend and frontend are independent projects. You can also work inside each one directly (`cd backend && uv run pytest`, `cd frontend && pnpm dev`).

## Working with AI coding agents

Claude Code and Codex share instructions through `AGENTS.md` and project state through `docs/STATUS.md`. The review, delegation and handoff procedure is in [`docs/AGENT-WORKFLOW.md`](docs/AGENT-WORKFLOW.md).
