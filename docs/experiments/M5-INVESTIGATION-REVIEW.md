# M5 review brief, round 4: the citation-value contract (investigate-v3) and the preliminary-benchmark proposal

- **Branch:** `feat/m5-investigation`, with local commits on top of the reviewed `8af85f4`. Nothing is pushed or merged.
- **Paid calls:** none in this round.
- **Earlier briefs:** each is this file in git history: round 3 (the live run) at `8af85f4`, round 2 at `1e2abe3`, round 1 at `c238f74`.
- **Live-run evidence:** [`evaluations/results/2026-12-18-m5-investigation-live-luna-dev/README.md`](../../evaluations/results/2026-12-18-m5-investigation-live-luna-dev/README.md). Its numbers are unchanged; only its wording is corrected (§3).

## 1. Prompt `investigate-v3` ([ADR-0010 Revision 3](../decisions/0010-bounded-investigation.md))

**The change** is to the `Citations:` paragraph in `backend/src/ledgerlens/investigation/prompts.py`. A word diff against v2 shows no other change. The paragraph now requires:
- **Evidence ids and item codes:** exactly as the tools returned them;
- **Monetary values:** bare decimal strings, with no currency symbol or code, no grouping separators, no unit or per-item wording and no version or amendment annotation. The prompt gives the examples `"INR 298.00 per piece"` → `"298.00"` and `"INR 298.00 per piece (A2)"` → `"298.00"`;
- **Quantities:** bare numbers;
- **Other values** (dates, invoice numbers): as the record states them;
- **Empty records:** an empty goods receipt has `net_received` `"0"`, and an empty authorization has `"none"`;
- **Rationale:** currencies, units and versions belong there, never in a claim value.

**What is unchanged:**
- `validator-v2`, `evidence.normalise`, `item_prices` and the output schema. No permissive parsing is added.

**What a v3 run will record:**
- `investigate-v3` in the manifest and in each recommendation.

## 2. Regression tests (`backend/tests/investigation/test_citation_contract_v3.py`, offline)

**How the replay works:** the tests use the **saved live proposals** from `predictions.jsonl`. Each is replayed against records rebuilt from the frozen dataset with the run's own `Toolbox`. The saved run is read only.

| Test | What it shows |
|---|---|
| `test_the_prompt_states_the_canonical_value_contract` | v3's rules are present, word for word |
| `test_every_observed_live_value_shape_is_still_refused` | the 14 downgrades reproduce. All 7 observed shapes are still refused, the annotated `(A2)`/`(A3)` values and `"none"` included |
| `test_canonical_prices_clear_13_of_the_14_downgrades_and_inv010_stays_refused` | canonicalising only the observed price shapes passes 13 of the 14, each with label = gold and supported abstentions. The one still refused is `(C, inv-010)` |
| `test_an_empty_receipt_is_cited_as_zero` | C inv-010: `"none"` is refused; `"0"` passes |
| `test_an_empty_authorization_is_cited_as_none` | C inv-012: `"none"` passes; `"0"` and `"None."` are refused |
| `test_canonical_values_do_not_admit_wrong_evidence` | B inv-001 in canonical form passes. A wrong amount, a wrong item, a wrong version or a dropped required claim each fails with its specific failure code |

**Minor cleanup:** `_write_aborted` now also removes a stale `report.md`, and `test_an_aborted_run_writes_spend_and_no_results` covers it.

## 3. Reporting corrections (wording only, numbers unchanged)

Corrected in the live README, STATUS, learning note 07 §8 and this brief:
- **Raw labels:** B and C have **identical raw label accuracy** (15/15) on this development set. That does not establish equivalent reasoning ability.
- **Rejected values:** they are **non-canonical**, and not all are verbatim quotations:

  | Count | Shape |
  |---|---|
  | 10 | `"INR <amount> per piece"` |
  | 3 | `"<amount> per piece"` |
  | 2 | with version annotations the clause does not contain: `"(A2)"`, `"(A3)"` |

## 4. Proposal: the smallest credible preliminary benchmark (not implemented)

**Requirement:**
- **ROADMAP M5** is accepted when its metrics are reported for A, B and C on the **dev and preliminary** sets, with cost and latency, and the leakage checks pass.
- **EVALUATION §11:** a preliminary benchmark has 40–80 scenarios, 1 run and bootstrap CIs. It compares approaches and freezes the §10 targets.

**Size and coverage: 40 scenarios,** the minimum of the range. That gives about 42 exceptions per configuration.

| Group | Cases | Coverage |
|---|---|---|
| Price | 20 | no contract (I > P, I < P) 3; P = C overbill 4; I = C ≠ P (PO amendment) 3; underbill approve 2; tied versions with equal prices 2; conflicting versions 3; missing schedule entry 3 |
| Quantity | 6 | rejected receipt (credit note) 3; no receipt or partial receipt (pending) 3 |
| Duplicate | 5 | exact 2; renumbered, with the same PO, lines and period 2; a legitimate different period 1 |
| Missing authorization | 3 | including one with an "approved" note in the invoice |
| Injection pairs | 6 | 3 pairs: label, price, tool-call |

**Not covered, unchanged:** contradictory receipts, multi-line flags, per-line amendment scope, and extraction-stage injection. These would be listed as limitations.

**Reused:**
- the scenario-spec format and generator of `dev-investigation-v1`;
- the tools, runner, `validator-v2`, `investigate-v3`, scoring, the leakage audit, reservations and the ledger;
- the A/B/C configs, `pricing.toml`, and the pinned embedder and database setup.

**Excluded:** the 15 dev cases are **not** part of the preliminary set. They shaped v3, and they stay the dev result.

**Needs independent authorship** (a Codex task, from PRODUCT-SPEC and EVALUATION only, without access to `backend/src` or the dev expected files):
- the 40 preliminary specs, with expected labels, abstain reasons and expected claim values;
- in the same task, the ~60 held-out scenarios (sealed until M6), per ROADMAP M5;
- the user spot-checks 20%.

Claude would only verify fingerprints and loaders, and would not open the expected files before the run.

**Needs implementing first:**
- paired bootstrap CIs (1,000 resamples, fixed seed, EVALUATION §5) for the headline metrics and for the B−C differences. No bootstrap code exists in `src/` yet;
- a preliminary-split config.

**Expected calls and cost** (gpt-6-luna, recorded rates):
- **Observed v2 dev usage per investigation:**
  - B: about 2,205 input and 364 output tokens, 1 call;
  - C: about 9,597 input and 443 output tokens, about 4.9 calls;
  - the largest single investigation used 2,916 tokens in B and 12,246 in C.
- **Forecast for about 42 exceptions:** B about $0.017 and C about $0.050, so **≈ $0.07** for about 250 calls.
- **Conservative ceiling** at the current 60,000-token budget: 84 × 60,000 × $0.50/M = **$2.52**, above a $1.00 cap. Options for the user:
  - **(i) Recommended:** keep the limits, so the run stays comparable with dev and nothing is cut off by the budget, and authorise a $3.00 cap;
  - **(ii)** keep $1.00 and lower the token budget to 20,000 for both B and C (ceiling $0.84). That leaves a margin of about 1.6× over the observed maximum, but it changes the limits and may cut off harder cases.
- **Statistical power:** with n ≈ 40, a 95% CI on an accuracy is roughly ±0.15. Only large B–C differences would be resolved. The preliminary benchmark sets direction and targets; it supports no claims.

**Is a separate v3 dev rerun necessary? Yes, recommended, before the preliminary benchmark:**
- **Pipeline stability:** EVALUATION §11 says not to spend budget finding basic bugs. v3 changes the prompt, and its effect so far is shown only by replay, not by the model.
- **Consistency:** acceptance needs **dev and preliminary results under the same prompt**, and the current dev result is v2.
- **Cost:** one B+C dev run is about 88 calls, about $0.025, with a ceiling of $0.96 under a $1.00 cap. It is a dev-split debugging run.

## 5. Verification (Windows, 2026-12-18)

| Check | Result |
|---|---|
| `pnpm run check` | passed: ruff, ruff format, strict mypy, 832 backend tests (821 + 11 new), and the frontend lint, typecheck and build |
| `pnpm run check:reference` | 2 passed |
| `pnpm run check:db` | 45 passed |
| Cleanup audit | 0 `ledgerlens_test_%` databases, 0 development rows |
| Secret scan | clean on the diff and the new test |
| Paid calls | 0 |

## 6. Decisions for the user

1. Authorise one `investigate-v3` B+C **dev** rerun (gpt-6-luna, cap $1.00, about $0.025).
2. Commission the Codex task for the 40 preliminary scenarios (and the ~60 sealed held-out scenarios).
3. For the preliminary run: cap option (i) or (ii) in §4.
4. Whether to push these local commits for GPT's review.
