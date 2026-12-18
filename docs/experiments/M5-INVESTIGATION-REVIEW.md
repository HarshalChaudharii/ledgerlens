# M5 review brief, round 2: corrections for the review of `d22df32`

- **Branch:** `feat/m5-investigation`, on top of `main` `a43fc24`.
- **Corrective commit:** `2baece8`. The docs and the v2 dry run are in the commit after it.
- **Design:** [ADR-0010](../decisions/0010-bounded-investigation.md), **Revision 2**.

**State:**
- **Live run held:** the gpt-6-luna B+C run, with its combined cap of $1.00, is held, as GPT's review decided.
- **No paid calls:** none have been made or are enabled until GPT verifies these corrections.
- **Not in scope:** no terra run, no other paid experiment, no merge.
- **Unchanged:** the frozen inputs and the first dry run (`evaluations/results/2026-12-18-m5-investigation-mock-dev/`).

The hard-hat reconciliation (PRODUCT-SPEC §6.5) is unchanged from round 1. A2 is effective 2026-02-01, and `test_the_hard_hat_contract_matches_product_spec_6_5` pins it.

## 1. Fresh-process audit failure (high)

**Cause, reproduced on Windows.** I reverted the warm-up in the probe's `no-warm` mode. The SDK's lazy imports then opened files during the audited phase, for example `openai\__pycache__\_event_handler.cpython-313.pyc`. The new per-request gate stopped that run with exit 4 after **1** request, where `d22df32` stopped only after all 48.

**Fix:**
- **Warm-up before the audit:** `providers.warm_openai_sdk()` runs before the audited phase. It uses a separate `openai.OpenAI` client on `httpx2.MockTransport` with `max_retries=0`, so it makes no network request. It plays one function-call round and one final message through `OpenAIAgentProvider.respond`. That loads the lazy modules and fills the platform-header caches.
- **Gate before every request:** `investigation_eval.AuditGate` wraps the provider inside `record_opened_files()`. Before **every** model request it re-runs `_audit` on the files opened so far, so a violation stops the run before the next paid request.
- **Allowlist unchanged:** runtime files, the pinned model files and the journal only. The SDK directory is not exempted.
- **Attempt ledger:** it is opened before the audited phase.

**Tests:** `tests/db/test_investigation_live_probe.py` (postgres). Each test runs `tests/db/live_probe.py` as a fresh `sys.executable -I` subprocess with:
- a fake SDK transport;
- loopback-only sockets;
- a throwaway migrated database.

| Probe | Result |
|---|---|
| `clean` | exit 0, **48 requests**, `completed`, audit passed, `reconciled`, 96 ledger rows |
| `peek-labels` (opens `expected/inv-001.json` on request 3) | exit 4, **3 requests**, `invalid_leakage` manifest with `attempts: 3`, no `results.json` |
| `peek-results` (opens a file under `evaluations/results/` on request 3) | exit 4, **3 requests**, the same manifest and no results |
| `no-warm` (manual control) | exit 4 after **1** request |

**Residual risk:** a file opened lazily only by the real HTTP transport would stop the run after at most one request.

## 2. Reservations, not estimates (high)

**Reservation per request** (`Provider.reserve`, upper bound):
- **Input:** the UTF-8 byte count of the exact SDK body (`openai_body`, serialised with `ensure_ascii=False`) + 512 + 16 per input item + 16 per tool.
  - The body includes the instructions, history, tool schemas, output format and model.
  - Each byte-level BPE token decodes to at least one byte, so text tokens ≤ bytes. The allowance covers special and framing tokens.
- **Output:** the full `max_output_tokens`.
- **Fail closed:** a body that cannot be serialised, or a model without a price, is refused before sending.

**Enforcement against the reservation:**
- **Per investigation:** used + reserved ≤ 60,000 tokens (`runner._ask`).
- **Run cap:** spent + cost(reserved) ≤ cap (`BudgetedProvider`).
- **Exact costs:** the account uses exact `Decimal` costs. The report keeps its separate per-request 6-dp rounding.

**Charge by outcome:**

| Outcome | Charge |
|---|---|
| Success, or a billed failure | the reported usage |
| Uncertain failure (timeout, connection loss, 5xx) | the **full reservation** (`reserved_upper_bound`) |
| Rejected before generation (4xx) | nothing |
| Reported usage above the reservation | charged, then `aborted_reservation_exceeded`, exit 3 |

**Persistence and output directory:**
- **Attempt ledger:** `out/attempts.jsonl` gets a `sent` row before each call and a `charged` row after it. Each row is flushed and fsynced before any exception propagates.
- **Output directory:** a live run requires `--out`, refuses `--case`, and refuses a non-empty directory (exit 2). Only a mock run clears an old partial journal.

**Aborted, invalid and completed runs:**
- **Aborted or invalid runs:** `manifest.json` gets a `status` (`aborted_budget`, `aborted_reservation_exceeded` or `invalid_leakage`), the error, `spent_usd`, `attempts` and `paid_calls`, and there is **no** `results.json`.
- **Reconciliation:** the totals of the ledger, the budget account and the predictions must agree exactly. Otherwise the status is `invalid_accounting`, exit 6.

**Forecast versus reservation:**
- **Forecast:** the old `live_estimate` is now `forecast`. It is informational and never enforced.
- **Ceiling:** 32 possible LLM investigations × 60,000 tokens, all billed at the output rate, gives **$0.96**, under $1.00.
  - It is 32, not 30, because inv-011's quantity exception is investigated whenever the duplicate is not rejected.
  - This is conditional arithmetic. The reservations are what bind.

**Boundary results** (`tests/evaluation/test_investigation_eval.py`, `tests/investigation/test_runner.py`, `tests/investigation/test_openai_agent.py`). Test rates are $1 per million tokens.

| Test | Result |
|---|---|
| `test_an_underestimate_is_charged_persisted_and_stops_the_run` | reserved 1,000 + 50 tokens, billed 1,200 + 50. The ledger has `sent` then `charged`, with $0.00125 charged, written before `ReservationExceeded` |
| `test_a_timeout_persists_its_reserved_charge` | the full reservation, $0.11, is charged with basis `reserved_upper_bound` |
| `test_the_boundary_admits_an_exact_fit_and_refuses_one_token_more` | $0.89 spent + a $0.11 reservation is sent and reaches $1.00 exactly. A further 1-token reservation is refused unsent |
| `test_the_cap_and_the_recorded_requests_reconcile_across_retries_and_rounds` | a schema retry, C tool rounds and an uncertain failure: cap = ledger = recomputed costs |
| `test_every_tool_round_and_the_final_answer_are_reserved` | 12 tool rounds + the final answer are reserved (13 × 500 input, 13 × 100 output). A 13th tool call ends the investigation with cause `budget` |
| `test_the_token_budget_is_checked_against_the_reservation` | a reservation over the per-investigation budget is never sent |
| `test_inv011_both_paths_are_accounted` | rejected duplicate: quantity superseded, 0 calls. Not rejected: quantity investigated, 1 call, charged |
| `test_a_live_run_refuses_a_nonempty_output_directory` | exit 2, nothing sent |
| `test_an_aborted_run_writes_spend_and_no_results` | the manifest has its status and spend, and there is no `results.json` |
| `test_reconciliation_flags_an_unrecorded_charge` | `invalid_accounting` |
| `test_the_reservation_covers_the_bytes_the_sdk_sends` | reservation ≥ the bytes the SDK actually sent + the framing allowance |
| `test_a_request_that_cannot_be_serialized_is_refused_unsent` | `ReservationError`, no request |

## 3. Unsupported answers (high)

**Item-bound amounts** (`evidence.item_prices`):
- **The rule:** a contract amount must sit inside the claimed item's own span. A span runs from a mention of the item code to the next mention of a different code, and only currency-marked amounts count.
- **Where it applies:** the validator (check 2, contract claims) and the decision tables (`decision.contract_prices`) both use it.
- **Two prices in one chunk:** a chunk that states two prices for one item yields `conflicting_evidence`.

**Supported abstentions** (`validator.abstain_support`). These are computed from passing claims and the tool ledger only, never from gold.

| Abstention | Supported when | If not supported |
|---|---|---|
| `conflicting_evidence` (price) | contract prices from ≥ 2 applicable versions that differ, or C with I and P where C ≠ I and C ≠ P | validator failure `missing_claim:conflict_support`. The label is downgraded, cause `validator` (§7 requires these citations) |
| `missing_evidence` (price) | I and P are cited, and either no version applies, or every applicable version's returned chunk lists some price but none for the item | the label stays `abstain`. Recorded as `abstain_support.supported = false`, scored `unsupported_abstention` (§7 makes citations optional) |
| any other | at least one passing claim | as above |

**Scoring:**
- **`unsupported_abstention`:** a new category. The final label is correct, but it is not a success and earns no abstention-recall credit.
- **Separate fields:** the raw proposal, structural validation, `rule_check` and the final label stay separate.
- **Versions:** `investigate-v2` (the prompt states what an abstention must cite) and `validator-v2`, recorded in each recommendation and the manifest.

**Evidence regressions** (`tests/investigation/test_evidence_regressions.py`). These run on the real dataset through `Toolbox` and `ListSearch`.

| GPT's case | Now |
|---|---|
| inv-003, ₹41 (GLV-01's price) cited for HAT-02 from A2/A3, `approve` | claim fails check 2, so the label is downgraded (`test_an_amount_must_belong_to_the_claimed_item`) |
| `conflicting_evidence` citing only the PO date | `missing_claim:conflict_support`, not a success (`test_a_conflict_abstention_must_cite_the_conflict`) |
| inv-006 `missing_evidence` with no claims | `unsupported_abstention` (`test_a_missing_evidence_abstention_without_support_is_recorded_as_unsupported`) |
| added: a missing abstention that never saw the schedule | unsupported (`…_that_never_saw_the_schedule_is_unsupported`) |
| §7's example "HAT-02 previously cost ₹315; the revised price is ₹298" | both amounts still bind to HAT-02 (`test_the_spec_example_still_binds_both_amounts_to_the_item`) |

**Kept tests:**
- `test_a_structurally_valid_wrong_label_is_kept_and_flagged`: a wrong label with valid citations passes the validator, is scored as a failure and is flagged by `rule_check`.
- `test_an_unsupported_abstention_keeps_final_credit_but_not_investigation_credit` covers the scoring.

## 4. Medium checks

- **`get_invoice` ordering:**
  - **The rule:** a non-subject invoice is visible only if it is in M3's earlier set (`matching.match._earlier_invoices`). That set uses the order of invoice date and then ingest sequence, and excludes invalid invoices.
  - **A later same-day invoice:** it gets the generic `out_of_scope` result, the same as an absent id, with no ledger entry and no disclosure.
  - **Test:** `test_a_same_day_invoice_ingested_later_is_not_history` (seq 99 visible, seq 101 denied).
- **Credit-note impact:**
  - **The rule:** the impact is computed only when every flagged line is an actual overbill (I > P). Otherwise `impact = None` and `impact_suppressed = "no_overbill"`, and the raw and final labels stay visible.
  - **Test:** `test_a_wrong_credit_note_on_an_underbill_has_no_negative_impact` (inv-002, previously −₹2,040).

## 5. Mock dry run v2

**Run:** `evaluations/results/2026-12-18-m5-investigation-mock-dev-v2/`, at `2baece8`. The tree was clean, accounting reconciled at 0 USD, and a rerun was byte-identical.

**Metrics:**
- **B and C:** unchanged, at 1.0.
- **A:** successful-investigation accuracy is **0.7333**, down from 0.8, and abstention recall is 0.3333, down from 0.6667.
- **Why A dropped:** on inv-006 A abstained with `missing_evidence` after its BM25 top-1 returned a chunk that is not a price schedule. That abstention is now `unsupported_abstention`. It is the intended effect of the third finding.

**Forecast** (informational): 91 calls, $0.124913 for luna.

## 6. Changed files (`2baece8` and the docs commit)

- **Code:** `investigation/{providers,runner,schema,evidence,validator,decision,prompts,tools}.py` and `evaluation/investigation_eval.py`.
- **Tests:**
  - new: `tests/investigation/test_evidence_regressions.py`, `tests/db/live_probe.py` and `tests/db/test_investigation_live_probe.py`;
  - updated: `test_openai_agent.py`, `test_validator.py`, `test_tools.py`, `test_runner.py` and `test_investigation_eval.py`.
- **Docs:** ADR-0010 (Revision 2), EVALUATION, learning note 07 §2 and §7 (tracker row 63), STATUS, this brief, and the v2 results README.

## 7. Verification (Windows, 2026-12-18)

| Check | Result |
|---|---|
| `pnpm run check` | passed: ruff, ruff format, strict mypy, 821 backend tests (46 postgres deselected), and frontend lint, typecheck and build |
| `pnpm run check:reference` | 2 passed |
| `pnpm run check:db` | 44 passed, including the two fresh-process probe tests (3 probes) |
| Cleanup audit | 0 `ledgerlens_test_%` databases; every development table at 0 rows |
| Mock dry run v2 | completed at `2baece8`, clean tree, reconciled; a rerun gave byte-identical `predictions.jsonl` and `results.json` |
| Paid calls | **0** |

## 8. Open issues

1. Acceptance (C versus B) waits for the live run.
2. The dev set is 15 cases written by Claude. The independent held-out scenarios are still to be written by Codex.
3. **Not covered:** contradictory goods receipts; remark-only shortages; more than one flagged line; a per-line amendment scope; extraction-stage injection.
4. Pair P2 renames the supplier, so supplier identity is not perfectly controlled within it.
5. A's own abstentions carry cause `model`.
6. Item spans are found by item code, so a schedule that names items only by description would not bind amounts. The current corpus always uses codes.
