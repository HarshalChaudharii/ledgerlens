# ADR-0008: Persistence layer (SQLAlchemy 2, Alembic, psycopg 3) and isolated database tests

- Status: Accepted (M3 step 1, 2026-12-15)
- Date: 2026-12-15

## Context

ADR-0003 provisioned PostgreSQL 18 + pgvector and deferred the ORM, migrations and driver until a data model existed. M3 defines that model (PRODUCT-SPEC §4) for deterministic matching.

**The user's requirements:**
- an isolated test database, so that the development database is never modified or truncated;
- persistence tests are mandatory at M3 handoffs and fail explicitly when PostgreSQL is unavailable;
- a minimal setup, with no infrastructure expansion.

## Decision

1. **Libraries:**

   | Library | Version | Licence | Role |
   |---|---|---|---|
   | SQLAlchemy | 2.1.10 | MIT | ORM; typed `DeclarativeBase` models |
   | Alembic | 1.20.1 | MIT | Migrations |
   | psycopg 3 | 3.3.10 | LGPL-3.0 | Driver; the `binary` wheel bundles libpq |

   All three are main dependencies, because the domain model is product code.
2. **Database code:** `backend/src/ledgerlens/db/`.
   - `make_engine()` takes its URL from `LEDGERLENS_DATABASE_URL` (a `SecretStr`), and the URL is never logged.
   - Constraint names follow a fixed naming convention, so migrations stay stable.
3. **Migrations:**
   - They live in `backend/migrations/`, as a linear history with short revision ids (`0001`, `0002`, …), applied with `pnpm run db:migrate`.
   - `env.py` reads the URL from settings, or uses a connection supplied by the caller.
   - Only online migrations are supported.
   - `0001` runs `CREATE EXTENSION IF NOT EXISTS vector` (ADR-0003), and its downgrade drops the extension.
4. **Money and quantity columns:**

   | Value | Column type | Python type |
   |---|---|---|
   | Money | `NUMERIC(15,2)` (fits the extraction schema's 13 integer digits) | `Decimal`, never float |
   | Tax rates | `NUMERIC(6,4)` | `Decimal`, never float |
   | Quantities | `INTEGER` | `int` |
   | Dates | `DATE` | `date` |

5. **Tests:**
   - **Default suite:** the matching logic is pure code, tested with no database.
   - **Persistence and migration tests** are marked `postgres`. A default `pytest` deselects them, and they run with `pnpm run check:db`.
   - **Isolation:** each test creates a fresh database named `ledgerlens_test_<hex>` on the configured server, through the `postgres` maintenance database, and drops it afterwards (`WITH (FORCE)`). A guard refuses any other name, including the development database's. The development database is never connected to.
   - **Unavailable server:** the tests fail with an explicit message (the URL shown with its password masked). They never skip.
   - **`check:db` is mandatory at every M3 handoff** (AGENTS.md, AGENT-WORKFLOW).
6. **Not added:** a readiness probe, a CI Postgres service (CI stays deferred), a repository abstraction layer, and async drivers.

## Consequences

**Benefits:**
- Development data stays safe: tests never touch it, and no truncation is needed.
- Every test starts from a known-empty database.
- The default suite still runs without Docker.

**Costs:**
- Creating a database per test adds a fraction of a second, which is acceptable at this scale.
- `check:db` needs `pnpm run db:up`, so Docker Desktop must be running.
- The ADR-0003 items for a readiness probe and a CI Postgres service remain deferred.
