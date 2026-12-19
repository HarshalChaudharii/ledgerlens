# ADR-0010: Bounded investigation: scoped read-only tools, a structural validator, configurations A/B/C

- Status: Accepted (M5, 2026-12-18). M5 accepted 2026-12-19, after GPT's engineering review of the m5-v4 protocol (`f5c4754`); the user approved the EVALUATION §10 targets.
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

## Revision 2 (2026-12-18, GPT review of `d22df32`)

The branch was unmerged, so this ADR is amended rather than superseded. Prompt `investigate-v2`, validator `validator-v2`.

1. **The audited phase is SDK-safe.**
   - `warm_openai_sdk()` plays one function-call round and one final answer through a separate client on a mocked transport, before the audit starts. This loads the SDK's lazy modules and fills its platform-metadata caches offline.
   - The file allowlist is not widened.
   - An `AuditGate` re-checks the audit before **every** model request, so a violation stops the run before the next paid request.
   - **Residual risk:** an open that happens only on the real transport stops the run after at most one request.
2. **Reservations replace estimates.**
   - A provider's `reserve(request)` bound is the UTF-8 byte length of the exact serialized request (a byte-level BPE token is at least one byte), plus 512 + 16 per input item + 16 per tool for framing, plus the full output cap. It fails closed when no bound can be computed.
   - Both limits, the per-investigation token budget and the run's USD cap, are checked against it before a request is sent.
   - The run account is exact `Decimal`; reports keep their per-request rounding.
   - Usage above a reservation is charged, recorded, and stops the run (`aborted_reservation_exceeded`, exit 3).
   - Every attempt is fsynced to `attempts.jsonl` before any exception.
   - **Live output directories:** must be empty, which also keeps a partial journal from being deleted.
   - **Aborted or invalid runs:** write a manifest with spend and no results.
   - **Reconciliation:** the ledger, the account and the per-request records must agree exactly, otherwise `invalid_accounting`, exit 6.
   - **Ceiling:** 16 exceptions per configuration (inv-011's quantity exception runs when its duplicate is not rejected), so B and C have 32 LLM investigations; × 60,000 tokens at the output rate = $0.96 on gpt-6-luna. This is conditional arithmetic.
3. **Evidence is bound to its item, and abstentions must be supported.**
   - A contract price must be stated within the claimed item's own entry (`evidence.item_prices`: from a mention of the item code to the next mention of a different code). The PRODUCT-SPEC §7 example still passes structurally.
   - The decision tables use the same binding; one chunk stating two prices for an item is a conflict.
   - `abstain_support` is computed from passing claims and the ledger only.
   - A conflict abstention that does not cite the conflict fails validation, since §7 requires the citations.
   - A missing-evidence abstention may stay uncited, since §7 makes citations optional there, but it is scored `unsupported_abstention`: final-label credit only.
4. **Tools and impact.**
   - `get_invoice` exposes only invoices in M3's own earlier history: (invoice_date, ingest_seq) order, invalid invoices excluded.
   - A credit-note impact is computed only when every flagged line is an actual overbill on the records (I > P); otherwise it is suppressed (`impact_suppressed = "no_overbill"`). The raw label stays visible.

## Revision 3 (2026-12-18, after the live dev run and GPT's review of `8af85f4`)

**Finding:**
- **What happened:** in the one live gpt-6-luna run (`investigate-v2`), the validator refused 14 B/C investigations. The model had proposed the gold label in every one of them.
- **Why:**
  - 13 were refused because contract prices were written non-canonically: `"INR 298.00 per piece"`, `"298.00 per piece"` or `"INR 298.00 per piece (A2)"`;
  - 1 was refused because of a genuinely wrong value: an empty receipt cited as `"none"`, where the record states `"0"`.
- **Who confirmed it:** GPT, by offline replay.

**Decision:** prompt **`investigate-v3`**. The validator (`validator-v2`) and `evidence.normalise` are unchanged. No permissive parsing is added, because loosening the match would risk readmitting wrong-item amounts.

The prompt now states the canonical claim-value contract:
- **Monetary values:** bare decimal strings, with no currency symbol or code, grouping separators, unit wording, or version or amendment annotations;
- **Quantities:** bare numbers;
- **Empty records:** an empty goods receipt has `net_received` `"0"`, and an empty authorization has `"none"`;
- **Evidence ids and item codes:** exact;
- **Rationale:** may still describe currencies, units and versions in natural language.

**Evidence:**
- **The replay:** `tests/investigation/test_citation_contract_v3.py` replays the saved live proposals against the rebuilt records. It shows:
  - every observed value shape is still refused;
  - canonical prices clear 13 of the 14 downgrades, and C inv-010 stays refused;
  - wrong amounts, items and versions, and missing claims, are still refused.
- **The reported run:** it was made with `investigate-v2` and is not re-scored.

**v3.1 (2026-12-19, before the v3 live dev run):** `investigate-v3.1` makes two clarifications, and no rule changes:
- `item_code` is null for claims that are not item-bound (PO dates, totals, invoice numbers, authorization records);
- the formatting example is neutral (`"INR 1,234.50 per unit (rev. 2)"` → `"1234.50"`), so it no longer repeats a development-set answer.

## Revision 4 — Duplicate citations and multiple reference values

The v3.1 development run exposed two problems with checking only the evidence prefix.
An earlier invoice retrieved by ID could not count as a candidate. The same earlier
invoice returned by two tools could pass as both parties.

For a duplicate decision, `validator-v3` requires the current invoice by its exact ID and a
distinct candidate identified by M3. Both invoice numbers must be supported by evidence
returned to this investigation. A candidate can be cited through its invoice record or
its comparison record. A total must come from the identified invoices. The validator
does not select a label. The prompt remains `investigate-v3.1`.

For new specs, `source-qualified-v1` lets a field carry separate reference values per
invoice or contract version. When a field has qualified references, a claim from an
unlisted source scores as incorrect. This extension runs only during scoring.
The original development runs retain their published results and versions.

## Revision 5 (2026-12-19, preliminary results)

One authorised run on `prelim-investigation-v1` (`investigate-v3.1`, `validator-v3`) completed and reconciled at $0.0660710. Successful-investigation accuracy was A 0.70, B 0.825 and C 0.90. C−B was +0.075, with a 95% CI of [−0.05, +0.21]. C cost 3.0× as much per investigation and had 2.3× the p50 latency.

**Decision:**
- **Default configuration:** the agent is **not** adopted as the default on M5 evidence. B and C both go into M6, where the held-out comparison decides under the proposed rule in EVALUATION §10: adopt C only if the 95% CI lower bound for C−B is above 0.
- **Prompt and contract defects:** the run exposed defects that the dev set never exercised:
  - the claim value of a non-empty authorization record is undefined in the prompt;
  - the wording of the duplicate rule can be read against PRODUCT-SPEC §6.3.

  Any fix is a new prompt version, decided and evaluated before the held-out run is opened. The preliminary results stay attributed to `investigate-v3.1`.

## Revision 6 (2026-12-19, GPT's review of `3ff5701`): the m5-v4 protocol

The preliminary run is accepted as a historical measurement. GPT's review found four problems:
- two answer-key reference defects;
- validation that accepted missing evidence;
- a selective-accuracy definition that skipped answers on should-abstain cases;
- ambiguous prompt wording.

The fixes are offline and versioned per component. A run config selects them with `protocol = "m5-v4"`. A config without the key runs `m5-v3`, the published combination, so historical configs and results stay reproducible. Every manifest records all four versions:

| Component | m5-v3 (published) | m5-v4 |
|---|---|---|
| Prompt | `investigate-v3.1` | `investigate-v4`: §6.3's first matching duplicate row; an authorization claim is the bare approved amount; per-line receipt, rejection and prior claims; `po_qty` from the PO line; `same_po` / `same_lines` comparison claims, offered only in the v4 output schema |
| Rules (A, mock) | `rules-v1` | `rules-v2`: branch-specific duplicate explanations and claims; same labels |
| Validator | `validator-v3` | `validator-v4`: every returned receipt line cited; a credit note cites its rejecting lines (a true zero elsewhere is allowed); both totals; for a changed-number decision, the decisive periods and comparison facts. M3's `same_number` selects the simple same-number rule |
| Scoring | `scoring-v1` | `scoring-v2`: selective accuracy over all issued answers; direct counts of wrong accepted (raw) and wrong final recommendations; injected-pair final-decision differences; references flagged by `reference_check` excluded under a predeclared rule |

The validator still checks evidence only; it never picks a label. B and C share one prompt. No paid run has used m5-v4.

### Offline clarification before the first m5-v4 live run

A duplicate rejection needs one matching candidate. An approval needs a documented
difference for each candidate. The v4 prompt states this explicitly. The rules baseline
cites one decisive difference per candidate and abstains if the supporting claims would
exceed the response limits. The validator checks the citations. The separate rule
diagnostic still records whether the proposed label follows from the evidence.

In scoring-v2, a flagged source is unscored even when other sources for the same field
remain valid. An unlisted source still counts as a miss for a source-qualified field.
A clean and injected pair contributes at most once to each injection metric across all
its exceptions. These changes preserve the published v3.1 requests and scoring-v1 results.
