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
  - A name check alone is not enough: a URL query such as `?dbname=ledgerlens` can silently redirect the connection. So such URLs are refused, and every new physical connection asks the server `SELECT current_database()` (a SQLAlchemy `connect` event; checking one connection per engine is not enough, because a pool opens more).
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

---

## 2. Exact money columns: `NUMERIC` ↔ `Decimal` without silent rounding

**Status:** Implemented (M3 step 2).

**What:** money is stored as `NUMERIC(15,2)` and read back as Python `Decimal`, so ₹0.01 stays exactly ₹0.01. A float column (`double precision`) cannot represent most decimal fractions exactly.

**Why:** an exact type is necessary but not sufficient. PostgreSQL **rounds** a value with too many decimals instead of rejecting it: `0.005` written to `NUMERIC(15,2)` is stored as `0.01`, with no error. A bug upstream would be hidden by the database.

**How it works in LedgerLens:**
- `ExactNumeric` wraps `Numeric` and checks each value before it is sent: it must be a finite `Decimal` with at most the column's decimals. Otherwise it raises, so nothing is rounded silently.
- CHECK constraints keep the remaining invariants in the database itself: quantities ≥ 1, money ≥ 0, rates in [0, 1], and `qty_rejected ≤ qty_received`.
- A test asserts the migrated schema equals the models (an empty autogenerate diff). Alembic does not compare CHECK constraints, so another test proves each one rejects a bad row.

**Node/NestJS analogy:** like a TypeORM `ValueTransformer` that validates before writing, or using `decimal.js` instead of `number` for money.

**Limitations:** the check runs only on writes through SQLAlchemy; raw SQL bypasses it (the CHECK constraints still apply).

**Code references:** `backend/src/ledgerlens/db/models.py` (`ExactNumeric`), `backend/migrations/versions/0002_domain_tables.py`, `backend/tests/db/test_models.py`.

**Self-check:** why is `NUMERIC(15,2)` alone not enough to keep money exact?

---

## 3. Detection versus decision, and testing a rule by its decision table

**Status:** Implemented (M3 step 3).

**What:**
- *Detection* answers "does this invoice raise this exception?" and records the evidence: computed values and record ids.
- *Decision* answers "what should be done?" (a label). LedgerLens keeps them apart: `detect()` only flags; the expected labels are written by hand in scenario specs and resolved in M5.

**Why:**
- If the code that detects an exception also produced the expected label, an evaluation would compare the system with itself.
- Deterministic evidence is what the agent must later cite, so it must be exact and serialisable: decimals as strings, never floats.

**How it works in LedgerLens:**
- `ledgerlens/matching/match.py` has no database access. It takes frozen records and returns flags with evidence.
- Each spec rule is tested **by its table**: every worked example, every decision-table row as a detection case, both sides of each boundary (exactly 1%, 30 vs 31 days, amount = gross), and a negative per rule.
- Free text (invoice notes, GRN remarks) is never read by the rules, and a test proves that adversarial notes change nothing.
- **Compare authoritative values, not printed ones.** A rounding-warning invoice prints ₹24.19 while its §5 total is ₹24.20. Comparing printed totals would both invent duplicates (two different invoices that print the same figure) and miss them (the same invoice printed two ways). The duplicate check therefore recomputes both totals and records the printed ones beside them.
- **Unknown is a third value.** Two invoices without a service period have not been shown to cover the same period, so the comparison is `None`, not `True`. Normalising Unicode text also needs care: `str.isalnum()` is false for combining marks, so dropping them merges राम and रमा. LedgerLens keeps marks attached to a kept letter. The same idea makes an empty normalised key match nothing, and makes a name match that contradicts a printed tax id a `supplier_conflict` instead of a silent resolution.

**Node/NestJS analogy:** a pure domain service with no repository injected, tested with table-driven `it.each` cases.

**Limitations:** the rules are only as good as the keys they match on: an extraction error in `po_ref` or `item_code` makes a line unmatched. End-to-end metrics (step 6) measure exactly that.

**Code references:** `backend/src/ledgerlens/matching/`, `backend/tests/matching/test_match.py`.

**Self-check:** why must the expected label never be computed by the code under test?

---

## 4. A thin repository, atomic writes and routing to manual review

**Status:** Implemented (M3 step 4).

**What:**
- A *repository* translates between database rows and domain records, and decides nothing itself.
- An *atomic* write stores several rows in one transaction: all of them or none.
- *Routing* sends each matched invoice to manual review, to exception handling, or to clear.

**Why:**
- The rules stay pure and fast to test, and one round-trip test proves the database adds nothing and loses nothing: records loaded back equal the originals, and results stored equal results computed in memory.
- Half-stored results (an invoice without its outcome, or an outcome without its exceptions) would be silently wrong.
- PRODUCT-SPEC §10: an invoice the rules cannot fully match (unknown or conflicting supplier, unmatched PO, unknown item code) needs a person. That route wins, but the exceptions found are still stored, so the reviewer sees them.

**How it works in LedgerLens:**
- `ledgerlens/matching/repository.py`: `load_world`, `ingest`, `match_and_save`, and `ingest_and_match` inside one `session.begin()`.
- The printed supplier fields are stored as extracted and never overwritten; matching only fills in the resolved supplier.
- CHECK constraints keep the outcome consistent: reasons exist exactly when the route is manual review.

**Node/NestJS analogy:** a TypeORM repository used by a domain service, with `dataSource.transaction(...)` around the writes.

**Two lessons from review:**
- *Validate before you match.* Matching an invoice whose printed arithmetic is invalid produces confident but meaningless results, and storing it would pollute the history later invoices are compared against. So §5 validation gates matching.
- *An ORM object belongs to its session.* A change to an object from a closed session is not saved by another session. Passing ids and loading the row in the session that writes avoids it.

**Limitations:** matching an invoice twice is refused rather than re-run; re-matching workflows are out of scope (ADR-0004).

**Code references:** `backend/src/ledgerlens/matching/repository.py`, `backend/src/ledgerlens/matching/match.py` (`route`), `backend/tests/db/test_repository.py`.

**Self-check:** why test that a failure part-way through leaves nothing stored?

## 5. Frozen scenario specs: hand-written expectations, two-sided data

**Status:** Implemented (M3 step 5).

**What:** an evaluation scenario states the records around a case and the outcome a person expects, and it is frozen (hashed and pinned) before the system is measured on it.

**Why:**
- **Never computed by the system:** if LedgerLens computed the expected answer, the evaluation would only prove that the code agrees with itself.
- **Never shaped by predictions:** writing specs while looking at model errors biases the set towards or away from them.
- **Two sides:** the runtime side holds no answer, so nothing under test can read one.

**How it works in LedgerLens:**
- `specs/*.yaml` are written by hand. `ledgerlens.synthetic.scenarios` builds `world/` (runtime) and `expected/` (scorer-only), and derives records only.
- Each spec pins the hash of the ground truth it was written against. A test pins the dataset fingerprint and rebuilds every file byte for byte.
- One set of expectations scores both clean input (ground truth) and end-to-end input (saved predictions), so the two can be compared.

**Node/NestJS analogy:** test fixtures checked into the repository with snapshot hashes; the snapshot is the frozen expectation, and regenerating it is a reviewed change.

**Limitations:**
- The same person wrote the matcher and the specs, so they can share a misreading of the spec (a correlated error). This is why the held-out set is authored independently (EVALUATION §4).
- A clean-input check before freezing only catches authoring slips. It cannot catch a misreading both sides share.

**Code references:** `backend/src/ledgerlens/synthetic/scenarios.py`, `backend/tests/synthetic/test_scenarios.py`, `evaluations/datasets/scenarios/dev-matching-v1/README.md`.

**Self-check:** why must a scenario's expected flags be literals in the spec, rather than computed by the builder from the records it creates?

## 6. Clean-input versus end-to-end evaluation, and error attribution

**Status:** Implemented (M3 step 6).

**What:** the same downstream component (matching) is scored twice against the same frozen expectations:
- on **clean input** (ground truth), to measure the component alone;
- **end to end**, on what the upstream component (extraction) actually produced, to measure the pipeline.

Each end-to-end error is then attributed to a stage.

**Why:**
- A pipeline number alone hides where errors come from. In LedgerLens, clean input is 50/50, so every end-to-end error is extraction's, and the fix belongs there, not in matching.
- **Never drop failures:** dropping failed extractions would inflate the end-to-end score. They are counted and routed to manual review, which is what the product does (PRODUCT-SPEC §10).
- **A difference is not always an error:** an upstream difference may not change the downstream outcome. Luna's extraction differs from ground truth on 4 documents, yet all 50 matching outcomes are right.

**How it works in LedgerLens:**
- `ledgerlens/evaluation/matching_eval.py` runs a detection phase, which may read only the runtime files and is audited, then a scoring phase that reads the expectations.
- Each source is reported per rule (TP, FP, FN, TN, precision, recall).
- An error counts as caused by extraction when clean input is right on that document and the extraction differs.

**Node/NestJS analogy:** a unit test of a service with fixed inputs, next to an end-to-end test through the real upstream service. When only the end-to-end test fails, you know which layer to look at.

**Limitations:** the attribution is per document and binary. Two compensating errors, one in extraction and one in matching, would be missed. With 50 synthetic documents the rates have wide uncertainty; confidence intervals come in M6.

**Code references:** `backend/src/ledgerlens/evaluation/matching_eval.py`, `backend/tests/evaluation/test_matching_eval.py`, `evaluations/results/2026-12-18-m3-matching-dev/README.md`.

**Self-check:** rules-v2 has 0 false positives but recall 0.8 on price. Which property matters more for an accounts-payable control, and why does routing to manual review make the misses tolerable?
