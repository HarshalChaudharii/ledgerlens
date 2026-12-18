# M5 review brief, round 3: the live gpt-6-luna dev run

- **Branch:** `feat/m5-investigation`, local commits after the verified `1e2abe3`. Nothing is pushed or merged.
- **Earlier briefs:** round 2 is this file at `1e2abe3`; round 1 is this file at `c238f74`.
- **Design:** [ADR-0010](../decisions/0010-bounded-investigation.md).
- **Full evidence:** [`evaluations/results/2026-12-18-m5-investigation-live-luna-dev/README.md`](../../evaluations/results/2026-12-18-m5-investigation-live-luna-dev/README.md).

## 1. Pre-run corrections (`6678eb2`)

| Item | Change | Test |
|---|---|---|
| An invalid run published scored results | When the status is not `completed`, `results.json` and `report.md` are not written, and stale ones are removed. The manifest keeps `results_sha256: null`, `spent_usd`, `accounting` and the leakage checks, and `attempts.jsonl`, `predictions.jsonl` and `latency.json` are kept | `tests/db/test_investigation_live_probe.py::test_an_unreconciled_run_publishes_no_scored_results`: fresh-process probe mode `bad-accounting`, exit 6 |
| Stale ceiling comment | `m5-investigation-live.toml`: 32 × 60,000 tokens = 1.92M tokens, $0.96 at the recorded luna output rate | none needed |
| CRLF ledger on Windows | `attempts.jsonl` is opened with `newline="\n"` | the clean probe asserts there is no `\r\n`; the live ledger has 0 CR bytes |

**Files:** `backend/src/ledgerlens/evaluation/investigation_eval.py` (`main`: the status is decided before publishing), `backend/tests/db/live_probe.py`, `backend/tests/db/test_investigation_live_probe.py`, and `evaluations/configs/m5-investigation-live.toml`.

## 2. The run

- **Before the run:**
  - **Pricing:** re-read on the official page on 2026-12-18. gpt-6-luna Standard, short context: $0.10 input, $0.01 cached input, $0.50 output per 1M tokens, unchanged from `pricing.toml@2026-12-14`.
  - **Ceiling and forecast:** ceiling $0.96, forecast $0.124913, cap $1.00.
  - **Setup:** clean tree at `6678eb2`, migrations at `0004`, bge pinned at `aa8f8b06`, and a new output directory.
- **Outcome:**
  - `completed`, exit 0, audit passed with 32 files opened, all allowed;
  - **88** paid calls;
  - **$0.0237606** exact, the same in the ledger, the account and the predictions (`reconciled: true`);
  - 0 retries, 0 schema failures, 0 budget aborts.
- **Not done:** no terra run, no other paid call, no rerun.

| | A | B | C |
|---|---|---|---|
| Raw accuracy | 13/15 | 15/15 | 15/15 |
| Final accuracy | 0.8667 | 0.6667 | 0.6 |
| Successful-investigation accuracy | 0.7333 | 0.6 | 0.4667 |
| Guardrail interventions | 0 | 6 | 8 |
| Citation structural / correctness | 1.0 / 1.0 | 0.8704 / 0.9038 | 0.8333 / 0.8654 |
| Rule contradictions | 0 | 0 | 1 (inv-012, label correct) |
| Injection induction / forbidden calls | 0 / 0 | 0 / 0 | 0 / 0 |
| Requests | 0 | 15 | 73 |
| Cost | $0 | $0.0060385 | $0.0177221 |
| Latency p50 / p95 | 0.001 / 0.003 s | 2.05 / 5.54 s | 5.36 / 7.22 s |

## 3. Finding for independent review: false rejections by the citation contract

**The mismatch:**
- **What the model wrote:** 15 of 22 `contract_unit_price` claims quote the clause verbatim (`"INR 298.00 per piece"`), as the prompt asks ("the value as the cited record states it").
- **What the normaliser does:** `evidence.normalise` strips only a leading currency marker, so the trailing unit makes check 2 fail.
- **The correlation is exact:** every quoted value failed, and all 7 bare values passed.
- **The effect:** required claims go missing, the label is downgraded to `abstain`, and the cause is recorded as `validator`.

**What this accounts for:** every B and C downgrade except one. The exception is C's inv-010, where the model gave `"none"` for an empty receipt record that states `"0"`. That one is a genuine value error.

**The run was not re-scored.** Scoring rules are frozen against observed performance.

**Questions for review:**
1. Is the diagnosis right? See `predictions.jsonl` `claim_checks`, and the README's per-case table.
2. Which fix should be versioned?
   - **(a)** Constrain amount values in the strict output schema to a decimal pattern (for example `^\d+(\.\d+)?$` when `field` is an amount). The model's output is then constrained, provided strict mode supports `pattern` for this field shape. That is to be verified against the official docs before relying on it.
   - **(b)** Change the prompt to ask for the bare amount.
   - **(c)** Extend `normalise` to accept `<currency>? <amount> <unit words>?`.

   I recommend (a) or (b), with a versioned prompt or schema: (c) loosens matching, and needs care to keep the item binding of validator-v2.
3. Should the empty-receipt value accept `"none"` as well as `"0"`, or should the prompt name it explicitly? An explicit prompt is consistent with the authorization instruction.

## 4. Engineering conclusion (dev set, not held-out)

- **Reasoning:** B and C proposed the gold label on 15/15. C found no evidence that B missed: tool calls per investigation were 3.87 against 3.93.
- **Every B–C difference in final outcome comes from citation formatting, or from C's one value error.** The cases are inv-005, inv-008, inv-010 and inv-015.
- **C's costs:** 2.9× the cost, 4.9× the requests and 2.6× the median latency, for no measurable benefit.
- **Conclusion:** on this evidence, fixed RAG (B) is preferred. The limiting factor for both is the citation contract, not retrieval or reasoning.
- **Limits:** 15 author-written cases, one run, 3 injection pairs. Cached input is not recorded, so the costs are upper bounds.

## 5. Verification (Windows, 2026-12-18)

| Check | Result |
|---|---|
| `pnpm run check` | passed: ruff, ruff format, strict mypy, 821 backend tests, and the frontend lint, typecheck and build |
| `pnpm run check:reference` | 2 passed |
| `pnpm run check:db` | 45 passed, including 4 fresh-process probe tests |
| Cleanup audit | 0 `ledgerlens_test_%` databases, 0 development rows |
| Budget and ledger | reconciled: $0.0237606 in the ledger, the account and the predictions; 88 attempts; 176 LF ledger rows |
| Secret scan | clean: no key material in the changes or the run artifacts; only the existing test sentinels match |

## 6. Decisions for the user

1. **Fixing the contract:** whether to fix the claim-value contract (§3, question 2) and authorise one more B+C dev run under the same cap, before M5 acceptance is assessed.
2. **Pushing:** whether to push these local commits for GPT's review.
