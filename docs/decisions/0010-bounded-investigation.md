# ADR-0010: Bounded investigation: scoped read-only tools, a structural validator, configurations A/B/C

- Status: Accepted for implementation (M5, 2026-12-18). M5 acceptance stays open until a live B/C run is approved and reported.
- Date: 2026-12-18

## Context

M5 (ROADMAP) investigates each flagged exception and recommends one of seven labels, or abstains (PRODUCT-SPEC §6–§8). EVALUATION §7 asks whether an agent (C) beats a fixed RAG workflow (B) that uses the same LLM, with a deterministic baseline (A) beside them. GPT's M5 handoff adds three requirements:
- resolve contract versions from the complete metadata and keep ties;
- take the price only from an item-specific clause that was actually returned;
- abstain on conflicting or missing evidence.

The user chose OpenAI for the live adapter. No paid call is authorised.

## Decision

1. **Records stay in memory.** An investigation reads the M3 `World` records and the subject invoice. Only contract search uses PostgreSQL: the M4 index, built in a transaction that is rolled back. There is no migration. Recommendations are journaled to files, not to a table; a table waits for the M7 demo.
2. **Seven typed, read-only tools, scoped in code** (`investigation/tools.py`).
   - Scope is the exception's PO (current revision), its supplier, and records visible on `as_of`.
   - A denied call returns a generic `out_of_scope` result. It reveals nothing about whether the record exists, and it is logged.
   - An empty in-scope lookup returns a citable `#empty` record.
   - Results are JSON inside a delimited block, with `<` and `>` escaped.
3. **Supplier scope filters before ranking.** `Retriever` takes `scope`, a set of (contract id, version) pairs for the supplier's versions signed by `as_of`. BM25 indexes only those chunks, and dense search filters in SQL. With `scope=None`, the M4 behaviour is unchanged.
4. **Version applicability is metadata, not ranking.** `applicable_versions` returns every version tied for the latest `effective_from` that is on or before the order date. It never sees the ranked list. The decision tables (`investigation/decision.py`) are configuration A's logic. Configurations B and C are checked against the same rules by the validator.
5. **The validator checks structure, not label consistency** (`investigation/validator.py`, PRODUCT-SPEC §7 checks 1–4).
   - **Existence:** the id must be in this investigation's ledger.
   - **Value and item:** both must be present in the cited record.
   - **Contract checks:** the same contract and an applicable version, a citation from **each** tied version, and equal prices across them.
   - **Required claims:** per label, and the label must be allowed for the exception type.
   - **On failure:** the label is downgraded to `abstain` with cause `validator`.
   - **Not checked:** it never asks whether the label follows from the table. That is a reasoning error, which evaluation must see.
   - **A separate diagnostic:** after validation, the runner re-applies the decision tables to exactly the evidence the investigation's tools returned, and records `rule_check` (the rule label, and whether the raw label agrees). It is reported beside the outcome categories (contradictions, and those that passed the validator) and never alters the final label.
6. **Deterministic code keeps the final say where the spec requires it.**
   - **Missing authorization:** always `escalate_missing_authorization`, and the raw output is kept.
   - **Duplicates:** a duplicate is investigated before its quantity exception, and a final `reject_duplicate` marks that quantity exception superseded.
   - **Impact amounts:** computed in `Decimal` only. The model never computes an amount.
7. **Limits:**
   - at most 12 tool calls;
   - a 60,000-token budget per investigation, checked against an upper-bound estimate before each call;
   - a 120 s wall clock;
   - a 2,000-token output cap;
   - one schema retry.

   An API error abstains with cause `provider`, an operational failure added beside `budget` and `schema`. Raw output, the proposal and the trace are journaled **before** validation.
8. **Configurations:**
   - **A:** prescribed tool calls, one BM25 search at k = 1, then the decision tables. No LLM is used.
   - **B:** the same prescribed calls, plus one hybrid search at k = 5, then one LLM call (and one schema retry).
   - **C:** the LLM chooses tools until it answers.

   All three share the tool layer, its scoping and the validator. B and C also share the prompt version, the schema, `k` and the budgets.
9. **Providers:**
   - **Mock:** a deterministic `MockAgentProvider` that reads only the request.
   - **Scripted:** a `ScriptedProvider` for failure paths.
   - **OpenAI:** `OpenAIAgentProvider` (Responses API, strict function tools, `store=False`, no parallel calls, SDK retries off). It is tested only on a mocked transport, and a live run needs `--allow-live` (exit 5 without it).
10. **Cost integrity** (the STATUS follow-up). The manifest records the token rates, the SHA-256 of `pricing.toml`, and the rule "per request, 6 decimal places, ROUND_HALF_UP". Costs are recomputed per request from tokens. A run-level cap (`BudgetedProvider`, one per run, shared by B and C) applies to every model request: each B call and its schema retry, and each C tool-call round.
   - **Before each request:** its upper-bound estimate must fit under the cap.
   - **After each request:** the charge is the reported usage. A failed request is charged its reported usage if billed, its **full estimate** if the outcome is uncertain, and nothing only if it was rejected before generation.
   - **SDK retries are off,** so there are no hidden attempts.
   - **Residual risk:** at most one call's actual cost above its estimate can pass the cap. The run then stops at once (exit 3).

## Consequences

- **Baseline A is honest, and therefore weak where ranking is weak.** With top-1 retrieval, A abstains as missing evidence when the applicable chunk is not ranked first (a tie, or a future version ranked higher). This is reported as an investigation failure, not hidden by a validator downgrade.
- **Mock results check behaviour only.** They cannot show whether B or C is better; that needs a live run, which needs the user's approval of the model, the cap and the run count.
- **The dev set is small and authored by Claude.** `dev-investigation-v1` has 15 cases (12 base and 3 injection counterparts), with expectations written by hand from PRODUCT-SPEC. It is for development only. The independent held-out set (EVALUATION §7) is still to be authored by Codex.
- **Later work is constrained.** Adding a recommendations table later (M7) means a migration. Any change to the validator or prompt needs a new `PROMPT_VERSION` and fresh runs.
