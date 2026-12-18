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
   - `0001` runs `CREATE EXTENSION IF NOT EXISTS vector` (ADR-0003). Its downgrade is a deliberate no-op: the extension may already be provisioned outside Alembic (the Docker init script creates it on fresh volumes), so Alembic does not own it and never drops it.
4. **Money and quantity columns:**

   | Value | Column type | Python type |
   |---|---|---|
   | Money | `NUMERIC(15,2)` (fits the extraction schema's 13 integer digits) | `Decimal`, never float |
   | Tax rates | `NUMERIC(6,4)` | `Decimal`, never float |
   | Quantities | `INTEGER` | `int` |
   | Dates | `DATE` | `date` |

   - **No silent rounding:** PostgreSQL rounds excess decimals into `NUMERIC(p,s)` without an error (`0.005` becomes `0.01`). The money and rate columns therefore use `ExactNumeric`, a thin `TypeDecorator` over `Numeric` that refuses a bound value that is not a finite `Decimal` with at most `s` decimals. Floats are refused outright.
   - **Domain tables** (`0002`, PRODUCT-SPEC §4, M3 subset): `supplier`, `purchase_order` (one row per revision, unique on `(po_number, revision)`), `po_line` (unique `item_code` per PO), `po_authorization` (per revision), `goods_receipt` (against a PO number), `grn_line`, `invoice` (with `disposition` and a unique `ingest_seq`), `invoice_line`, and `exception` (scenario + JSONB evidence). CHECK constraints enforce positive quantities, non-negative money, rates in [0, 1], `0 ≤ qty_rejected ≤ qty_received`, and the closed disposition and scenario sets. Contract tables wait for M4.
   - **Match outcomes** (`0003`, M3 step 4): `invoice.supplier_name` and `supplier_tax_id` keep the supplier as printed (backfilled from `supplier` for existing rows) and are never overwritten; `invoice.supplier_id` is the resolved supplier and may be `NULL`, only on a `pending` invoice. `match_outcome` shares the invoice's primary key, so an invoice has at most one; prior scenario invoices need none. It records the status, the route (`manual_review`, `exceptions`, `clear`), the manual-review reasons (non-empty exactly when the route is `manual_review`), unmatched item codes, the matched PO revision (set exactly when matched) and, for `supplier_conflict` only, the conflicting supplier. Exceptions are stored whatever the route. Its downgrade fails, by design, while an invoice is unresolved.

5. **Tests:**
   - **Default suite:** the matching logic is pure code, tested with no database.
   - **Schema drift:** a `postgres` test asserts that Alembic's autogenerate comparison of the migrated database against the models is empty. Alembic does not compare CHECK constraints, so a second test proves each one, by name, rejects a bad row, and a third asserts those cases cover every named CHECK and UNIQUE constraint.
   - **Persistence and migration tests** are marked `postgres`. A default `pytest` deselects them, and they run with `pnpm run check:db`.
   - **Isolation:**
     - Each test creates a fresh database named `ledgerlens_test_<hex>` on the configured server, through the `postgres` maintenance database. A guard refuses any other name, including the development database's. The development database is never connected to.
     - A URL whose query parameters could select another database (`dbname`, `database`, `service`) is refused before any connection.
     - Every new physical connection, admin and test, is checked with `current_database()` against the exact expected name (a SQLAlchemy `connect` event), and each engine connects once before migrations or test operations run.
   - **Cleanup:** the database is dropped (`WITH (FORCE)`) only after this fixture has created it, so a CREATE failure (for example a name collision) leaves an existing database untouched. Engines, including the admin engine, are always disposed.
   - **Unavailable server:** the tests fail with an explicit message that names only the host and port, never the URL: user, password and query parameters may hold credentials. They never skip.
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
