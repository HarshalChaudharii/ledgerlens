# ADR-0001: Single repository, modular monolith, no monorepo tooling

- Status: Accepted
- Date: 2026-12-12

## Context

LedgerLens has a Python backend, a TypeScript frontend, evaluation assets and docs, and is developed by one person with AI agents. Agents work best when all context is in one place. The two stacks share no code.

## Decision

- One Git repository: `backend/`, `frontend/`, `evaluations/`, `docs/`, `infra/`, `scripts/`.
- The backend is a **modular monolith**: one deployable FastAPI app, organised by feature packages.
- No Nx, Turborepo or pnpm/uv workspaces. Each of `backend/` and `frontend/` has its own manifest and lockfile and builds independently.
- Common commands live in the root `package.json` as pnpm scripts that delegate to `uv --directory backend` and `pnpm --dir frontend`. Node is already required for the frontend, and this works the same on Windows, macOS and Linux without installing make or just.
- Developers run the apps natively. Docker is used only for PostgreSQL.

## Consequences

- Simple CI (two independent jobs) and simple mental model.
- Cross-stack contract drift is possible. This will be mitigated by generating TypeScript types from the backend's OpenAPI schema when the first real endpoints exist.
- Running both dev servers needs two terminals (no extra process-manager dependency).
