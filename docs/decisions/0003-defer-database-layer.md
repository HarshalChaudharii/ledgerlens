# ADR-0003: Provision Postgres/pgvector now, defer ORM and migrations

- Status: Accepted
- Date: 2026-12-12

## Context

The planned stack is PostgreSQL + pgvector with SQLAlchemy 2 and Alembic. The data model (invoices, POs, receipts, exceptions, approvals, audit) is not specified yet (roadmap M1).

## Decision

- Provision the database now: `infra/compose.yaml` runs `pgvector/pgvector:0.8.7-pg18-trixie`, bound to localhost, with a persistent volume, a health check, and `CREATE EXTENSION vector` on first init. pgvector 1.0.0 was four days old at bootstrap, so the mature 0.8.x line was pinned.
- Configure `LEDGERLENS_DATABASE_URL` (psycopg 3 driver URL) in typed settings.
- **Do not** add SQLAlchemy, Alembic, psycopg, models, migrations or repository abstractions until M2, when the data model is approved.

## Consequences

- No unused dependencies and no throw-away migrations.
- The local container is bound to `127.0.0.1:5434` (5432 and 5433 are used by native servers on the primary dev machine) and tuned for low RAM. See `docs/ARCHITECTURE.md`.
- M2 must add: the dependencies, the Alembic environment, a first migration that runs `CREATE EXTENSION IF NOT EXISTS vector` (the init script only covers fresh Docker volumes), a session/engine module, a readiness probe, and a Postgres service container in CI for integration tests.
