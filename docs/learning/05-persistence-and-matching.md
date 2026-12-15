# 05 · Persistence and deterministic matching (M3)

How LedgerLens stores its domain records in PostgreSQL and matches invoices against them deterministically. It starts with the persistence layer (M3 step 1, [ADR-0008](../decisions/0008-persistence-and-database-tests.md)); later sections are added as each M3 step lands.

---

## 1. ORM, migrations and isolated test databases

**Status:** Implemented (M3 step 1).

**What:**
- An **ORM** (SQLAlchemy 2) maps Python classes to tables. A **migration** (Alembic) is a versioned, reviewable script that moves a schema from one revision to the next.
- An **isolated test database** is a fresh, throwaway database per test, so tests can never damage real data.

**Why:**
- The schema is code, and it must evolve in reviewed steps on every machine identically. `CREATE TABLE` by hand on one laptop does not reproduce anywhere.
- Tests that share the development database can corrupt it, or pass only because of leftover rows.

**How it works in LedgerLens:**
- **Code:** `ledgerlens/db/` builds the engine from `LEDGERLENS_DATABASE_URL`. `backend/migrations/` holds a linear history: `0001` enables pgvector, and the domain tables follow.
- **Tests:**
  - Each `postgres` test connects to the server's `postgres` maintenance database, creates `ledgerlens_test_<hex>`, migrates it and drops it with `WITH (FORCE)`.
  - A guard refuses any other database name, so the development database is never connected to.
  - A name check alone is not enough: a URL query such as `?dbname=ledgerlens` can silently redirect the connection. So such URLs are refused, and each connection asks the server `SELECT current_database()` before anything runs.
  - Cleanup drops only what the fixture itself created. If CREATE fails because the name exists, that database belongs to someone else and is left alone.
  - If PostgreSQL is down, the tests **fail** with a message. They never skip, so a missing database cannot be mistaken for a pass.
- **Running them:** a default `pytest` deselects these tests, so it needs no Docker. `pnpm run check:db` runs them, and it is mandatory at M3 handoffs.

**Node/NestJS analogy:**
- SQLAlchemy ≈ TypeORM or Prisma's client.
- Alembic revisions ≈ TypeORM migrations, or `prisma migrate` files.
- `alembic upgrade head` ≈ `prisma migrate deploy`.

**Alternatives:**
- Transactions rolled back after each test: faster, but they still connect to a shared database, and some DDL and `CREATE EXTENSION` behave differently inside them.
- SQLite in memory: a different engine, with no `NUMERIC` exactness guarantees and no pgvector.

**Limitations:** creating a database per test costs a fraction of a second, and the `postgres` tests need Docker running.

**Code references:**
- `backend/src/ledgerlens/db/engine.py`, `backend/migrations/env.py`;
- `backend/tests/db/pg.py` (`throwaway_database`, `guard_test_database`).

**Interview question:** *"How do your integration tests avoid touching real data?"*

**Self-check:** why should a test that cannot reach the database fail rather than skip?
