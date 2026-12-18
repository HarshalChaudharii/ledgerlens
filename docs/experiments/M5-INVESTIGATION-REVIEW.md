# M5 review brief: bounded agent investigation (before the live run)

The branch is `feat/m5-investigation`, on top of `main` `a43fc24`. Design: [ADR-0010](../decisions/0010-bounded-investigation.md).

**Approved by the user:**
- one live **gpt-6-luna** B+C development run, with a **combined maximum of $1.00**;
- **conditional** on this review confirming that the budget is enforced.

**Not approved:** a terra run, any other paid experiment, and a merge. M5 acceptance stays open until the live run is reported.

## 1. The hard-hat case (PRODUCT-SPEC §6.5), reconciled

- **The dates in the spec:** C-77 has base, effective 2025-04-01, at ₹300.00; A1, effective 2025-10-01, at ₹315.00; and A2, effective 2026-02-01, at ₹298.00. PO-1042 is dated 2026-03-10, for 200 hats.
- **The code and data match the spec:**
  - `contracts.yaml` and `corpus/contracts.json` give the same dates, as do the test fixture `tests/investigation/helpers.py::C77` and the spec `inv-001.yaml`.
  - The new test `test_the_hard_hat_contract_matches_product_spec_6_5` pins them.
- **What was wrong:** learning note 07 and my first review brief said "A2 effective 2026-03-01". That was a prose error only; no code or data used that date. Both are corrected.
- **The result:** A2 is the latest version effective on or before 2026-03-10, so C = 298 = P while I = 315. The §6.1 row "P = C, I > C" gives `hold_for_credit_note`. The impact is 200 × 17.00 = net ₹3,400.00, tax ₹612.00, gross ₹4,012.00, computed in `Decimal` by `decision.price_impact`.
- **Demo:**

  ```
  uv --directory backend run python -m ledgerlens.evaluation.investigation_eval --config ../evaluations/configs/m5-investigation-mock.toml --case inv-001
  ```

- **Where it lives:** the decision tables and impact are in `backend/src/ledgerlens/investigation/decision.py`, the version rule in `versions.py`, and the citation checks in `validator.py`.

## 2. Budget enforcement (please confirm)

- **One cap per run:** `evaluation/investigation_eval.py::BudgetedProvider` is created once, in `main`, around the provider. Every configuration and investigation in the run shares it, so $1.00 is the **combined** B+C maximum. Configuration A makes no model call.
- **Every model request goes through `BudgetedProvider.respond`:**
  - B's call and its one schema retry;
  - every C tool-call round: each round is a new request, and there are at most 12 tool calls, plus the final answer, plus one retry;
  - nothing bypasses it. `runner.Investigation._ask` is the only caller, and SDK retries are off (`make_client(max_retries=0)`), so there are no hidden attempts.
- **Before each request:** `Budget.check` refuses the call if `spent + cost(estimate) > cap`. The estimate is an upper bound: request bytes ÷ 3 × 1.25 for input, plus the full 2,000-token output cap.
- **After each request, the charge depends on the outcome:**

  | Outcome | Charge |
  |---|---|
  | Success | the reported usage |
  | Failure, billed (e.g. a truncated response) | the reported usage |
  | Failure, **uncertain** (timeout, connection loss, 5xx) | the **full estimate** |
  | Rejected before generation (4xx) | nothing |

  After any charge, `spent > cap` aborts the run (exit 3, `aborted_budget`).

  **Fixed in this round:** before, the cap charged nothing for failed calls. The runner's token accounting already counted them, but the USD cap did not.
- **Per investigation:** a 60,000-token budget, checked against the estimate before each call and against actual usage after it, ends that investigation with cause `budget`.
- **Reconciliation:** each request's charge and basis (`reported`, `billed`, `estimated_upper_bound`, `not_billed`) is recorded in `predictions.jsonl`. `request_costs` recomputes the cost per request (6 dp, ROUND_HALF_UP), and the manifest records the rates and the SHA-256 of `pricing.toml`.
- **Tests,** in `tests/evaluation/test_investigation_eval.py`:
  - failed calls charged by billing class;
  - an uncertain failure that would cross the cap stops the next call;
  - the cap equals the recomputed per-request cost across a mid-run uncertain failure, B calls and several C tool rounds;
  - the cap is checked before a call that would exceed it.
- **Residual risk:** one call's actual cost can exceed its estimate (only if a token covered fewer than 2.4 bytes). The run then stops immediately, so the overshoot is bounded by one call's error in the estimate.

## 3. The budget calculation for the approved run

- **Rates:** gpt-6-luna at $0.10 per million input tokens and $0.50 per million output tokens (`pricing.toml`, read 2026-12-14; GPT has re-verified them).
- **Calls:** the mock dry run needed 91 model calls, 15 for B and 76 for C.
- **Estimate, from the mock's own request sizes:** 326,148 input tokens (bound) + 91 × 2,000 output tokens = **$0.124**.
- **Hard ceiling, independent of model behaviour:** 30 LLM investigations (15 B + 15 C) × 60,000 tokens = 1.8M tokens. Even if every token were billed at the output rate, that is **$0.90**, under the $1.00 cap, so the cap cannot cut the run off part-way in any case the budgets allow.
- **Not run:** terra, and any further paid experiments.

## 4. Raw recommendations, validation and the rule diagnostic, kept separate

- **Stored separately, never overwritten:**
  - `raw_output` and `raw_proposal` (the model's own text and parsed proposal; journaled before validation);
  - `validator_failures` and `claim_checks` (§7, structural);
  - `final_label`, with `cause` and `override`;
  - and, new, `rule_check`.
- **`rule_check`** (`runner.Investigation._rule_check`): the decision tables are re-applied to exactly the evidence this investigation's tools returned, giving `{rule_label, rule_abstain_reason, agrees}`. It is a diagnostic only: it **never changes the final label**.
- **Test `test_a_structurally_valid_wrong_label_is_kept_and_flagged`:** a B model answers `request_po_amendment` on the hard hat, with valid citations.
  - The validator passes it, and the final label stays wrong.
  - It is scored as an `investigation_failure`.
  - `rule_check.agrees` is false, with `rule_label = hold_for_credit_note`.
- **The report** adds two rows: raw labels contradicting the rules on their own evidence, and how many of those passed the validator. `results.json` also gives a breakdown by outcome category and how often the rules matched gold.
- **What the diagnostic separates:** a reasoning error (the evidence supported another label) from an evidence gap (the rules would also have abstained on what was fetched).

## 5. Verification (Windows, 2026-12-18)

| Check | Result |
|---|---|
| ruff, ruff format, strict mypy | clean on 127 files |
| `pnpm run check` | passed: 802 backend tests, plus frontend lint, typecheck and build |
| `pnpm run check:reference` | 2 passed |
| `pnpm run check:db` | 41 passed |
| Cleanup audit | 0 test databases, every development table at 0 rows |
| Mock dry run | `evaluations/results/2026-12-18-m5-investigation-mock-dev/`, regenerated at `c238f74`, byte-identical on a rerun: a behaviour check, not a model comparison. Rule contradictions are 0/15 for A, B and C by construction |

## 6. Open issues

1. Acceptance (C vs B) waits for the live run.
2. The dev set is 15 cases written by Claude. The independent held-out scenarios are still to be authored by Codex.
3. **Not covered:** contradictory goods receipts; remark-only shortages; more than one flagged line; a per-line amendment scope; extraction-stage injection.
4. Pair P2 renames the supplier, so supplier identity is not perfectly controlled within it.
5. A's own abstentions carry cause `model`. A `deterministic` cause might read better.
6. Recommendations are journaled to files only. A table is deferred to M7.
