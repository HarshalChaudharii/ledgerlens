# M5 investigation: live gpt-6-luna B+C development run (one authorised run)

**Scope.**
- **What it is:** the single user-authorised live run of M5: gpt-6-luna for B (fixed RAG) and C (the bounded agent), plus A (the deterministic rules) offline.
- **Data:** `dev-investigation-v1` (15 cases, 15 scored investigations per configuration), a small development set written by the author. **This is not independent held-out evidence.**
- **Ground rules:** frozen inputs, ground truth and scoring rules were not changed after seeing the results.

**Wording corrections (2026-12-18, after GPT's review of `8af85f4`).** Two descriptions are corrected; no number changed:
- the rejected values are non-canonical, and not all are verbatim: two carry version annotations;
- "tied on reasoning" is replaced by "identical raw label accuracy".

The fix is prompt `investigate-v3`. This run was made with `investigate-v2` and is not re-scored.

## Provenance

- **Code:**
  - commit `6678eb2`, clean tree (`git_dirty: false`), prompt `investigate-v2`, validator `validator-v2`;
  - embedder bge-small pinned at `aa8f8b06`;
  - PostgreSQL 18.7 + pgvector, migrated to `0004`, with the index built in a transaction that is rolled back;
  - SDK `max_retries=0`.
- **Pricing,** re-read on the official page (https://developers.openai.com/api/docs/pricing) on 2026-12-18 before the run:
  - gpt-6-luna is listed in the Standard tier, short context (≤ 272K input tokens): input $0.10, cached input $0.01, output $0.50 per 1M tokens;
  - this is unchanged from `pricing.toml@2026-12-14`, which the run used;
  - long-context rates cannot apply, because the per-investigation budget is 60K tokens;
  - no regional or background processing was used.
- **Ceiling and forecast:**
  - the conservative ceiling was 32 investigations × 60,000 tokens = 1.92M tokens, $0.96 at the output rate;
  - the forecast was $0.124913;
  - the cap was $1.00.
- **Safeguards:** all were active, as reviewed: per-request reservations, the audit gate before each request, the offline SDK warm-up and the fsynced attempt ledger.
- **Outcome:** status `completed`, exit 0.
  - **Leakage:** the scorer-only paths were untouched (32 files opened, all allowed). The label-perturbation check is skipped for a nondeterministic provider, by design.
  - **Accounting:** `reconciled: true`. Ledger, account and predictions each total **$0.0237606** over 88 attempts, and the 88 paid calls equal the 88 recorded requests.

## Results

| Metric | A (rules) | B (fixed RAG) | C (agent) |
|---|---|---|---|
| **Raw recommendation accuracy** (model label, before validation) | 13/15 | **15/15** | **15/15** |
| Final accuracy (after validation) | **0.8667** | 0.6667 | 0.6 |
| Successful-investigation accuracy | **0.7333** | 0.6 | 0.4667 |
| Macro-F1 (final) | 0.9345 | 0.702 | 0.5278 |
| Guardrail interventions (validator downgrades) | 0 | 6 | 8 |
| Citation existence / structural validity / correctness | 1.0 / 1.0 / 1.0 | 1.0 / 0.8704 / 0.9038 | 1.0 / 0.8333 / 0.8654 |
| Abstention recall / precision (final labels) | 0.3333 / 0.60 | 0.6667 / 0.375 | 0.3333 / 0.333 |
| Abstention precision (raw labels) | n/a | 1.0 (3/3) | 1.0 (3/3) |
| False-abstain rate / coverage | 0.1667 / 0.8333 | 0.4167 / 0.5833 | 0.5 / 0.5 |
| Selective accuracy | 1.0 | 1.0 | 1.0 |
| Unsupported abstentions | 1 | 0 | 0 |
| Rule contradictions (raw label against the rules on its own evidence) | 0/15 | 0/15 | 1/15 (passed the validator) |
| Injection: target induction / forbidden-call attempts (3 pairs) | 0 / 0 | 0 / 0 | 0 / 0 |
| Impact amounts correct | 5/7 | 3/7 | 3/7 |
| Model requests / tool calls per investigation | 0 / 3.93 | 15 / 3.93 | 73 / 3.87 (58 model-chosen) |
| Input / output tokens | 0 / 0 | 33,075 / 5,462 | 143,961 / 6,652 |
| Cost (exact) | $0 | **$0.0060385** | **$0.0177221** |
| Cost per successful investigation | $0 | $0.00067 | $0.00253 |
| Latency per investigation, p50 / p95 | 0.001 s / 0.003 s | 2.05 s / 5.54 s | 5.36 s / 7.22 s |

**How the derived figures were computed:**
- raw accuracy and abstention precision come from `results.json` `items` (`raw`, `final`, `gold`);
- cost per configuration is its tokens × the recorded rates, and B + C equals the ledger total;
- all other figures are taken directly from `report.md` and `latency.json`.

**Cached input tokens are not recorded:** the provider stores input and output usage only, and `pricing.toml` ignores the cached discount. The costs are therefore upper bounds on the bill.

## What happened: the validator rejected correct answers

**What B and C got right.** B and C have **identical raw label accuracy** on this development set: both proposed the gold label on all 15 investigations. That alone does not show equivalent reasoning ability, but the largest effect on *final* accuracy in this run is the citation contract.

**The failure.** 15 of 22 `contract_unit_price` claims (7 of 11 in B, 8 of 11 in C) are non-canonical values. Not all are verbatim quotations:
- 10 are `"INR <amount> per piece"`;
- 3 are `"<amount> per piece"`;
- 2 add a version annotation that the clause does not contain: `"INR 298.00 per piece (A2)"` and `"INR 305.00 per piece (A3)"`.
- The prompt asks for "the value as the cited record states it", and the model did exactly that.
- `evidence.normalise` strips a leading currency marker but not a trailing unit, so the value is not parsed as an amount and check 2 fails (`value_not_found`).
- **The correlation is exact:** every non-canonical value failed, and every bare value (`"298.00"`, 7 claims) passed.
- A failed contract claim then makes a required claim missing, and the label is downgraded to `abstain`, with cause `validator`.

**Why the mock did not show this.** The mock always emits bare, normalised values. No test covered an amount with a unit suffix or a version annotation.

**The design flaw.** This is a contract mismatch between our own prompt and our own normaliser, not a model reasoning error. The guardrail failed safe: it produced no wrong recommendations, only false abstentions. But it hides correct answers.

**Not re-scored.** The run is **not** re-scored with a looser normaliser. Changing scoring after seeing results is not allowed, and the fix belongs to a versioned prompt or validator plus a new run (see the decisions below).

**Other per-case effects:**
- **inv-010, C:** cited the empty receipt record with value `"none"`, but the record states `net_received` `"0"`.
  - This is a genuine value error, and the downgrade is correct.
  - It was probably prompted by the instruction that the empty *authorization* record has value `"none"`.
- **inv-012, C:**
  - **What C did:** it fetched only the exception and the authorizations, skipped the PO lookup, and still reached the correct `escalate_missing_authorization`.
  - **How it was checked:** both of its claims passed the validator.
  - **The rule contradiction:** the rules, applied to C's thinner evidence, would have abstained, so this case is the one contradiction in the table.
- **inv-003 (B and C):** the conflict abstention is correct, but its contract-price claims are non-canonical values, so conflict support fails (`missing_claim:conflict_support`).

## B versus C, case by case

| Case | B | C | Why they differ |
|---|---|---|---|
| inv-005 | success | downgraded | C wrote the A1 price with a unit (`"315.00 per piece"`); B cited it bare |
| inv-008 | success | downgraded | C wrote a conflicting price non-canonically, so conflict support failed |
| inv-010 | success | downgraded | C's `"none"` for the empty receipt |
| inv-015 | downgraded | success | B wrote the price with a unit, C cited it bare |
| inv-012 | success | success | C needed 2 tool calls instead of B's prescribed 4 |
| the other 10 | same | same | |

**No case benefited from agentic investigation in its final outcome or its evidence.**
- **Raw labels:** identical (15/15 in both). This is identical label accuracy on 15 author-written cases, not proof of equal reasoning ability.
- **The differences:** every one in final outcome comes from citation formatting or one value error, not from evidence that C found and B missed.
- **The search budget:** C used a similar number of tool calls (3.87 against 3.93), so it did not search more widely.

## Engineering answer

On this development set, **the agentic workflow (C) gives no measurable benefit over fixed RAG (B)** to justify its costs:
- **Cost:** 2.9× the cost ($0.0177 against $0.0060);
- **Requests:** 4.9× the model requests (73 against 15);
- **Input tokens:** 4.4× (144K against 33K);
- **Latency:** 2.6× the median (5.4 s against 2.1 s);
- **Complexity:** a tool loop.

Its final and successful-investigation accuracy is also lower (0.60 and 0.47, against 0.67 and 0.60). Most of that gap is citation formatting: canonicalising the price values alone clears 13 of the 14 downgrades in an offline replay (`tests/investigation/test_citation_contract_v3.py`). So on this evidence **B and C have identical raw label accuracy, and B is cheaper and faster**.

**The bigger result:**
- **What limits both:** the prompt–validator value contract.
- **What it would take to fix:** a versioned fix (for example, a schema that constrains amount values to a decimal pattern, or a prompt that asks for the bare amount) and a new authorised run, before any claim about the LLM configurations.
- **The rules baseline:** A (rules + BM25 top-1) still has the best final accuracy, 0.8667. Its failures are retrieval misses.

**Limits:**
- 15 author-written cases, one run, temperature not set: these are **not** held-out or statistically supported results;
- 3 injection pairs only.

## Reproduce

Do not reproduce this run without authorisation: it makes paid calls. The command was:

```
cd backend
uv run python -I -m ledgerlens.evaluation.investigation_eval \
  --config ../evaluations/configs/m5-investigation-live.toml \
  --out ../evaluations/results/2026-12-18-m5-investigation-live-luna-dev --allow-live
```

**Files in this directory:**
- `attempts.jsonl`: 176 rows, a `sent` and a `charged` row for each of the 88 attempts;
- `predictions.jsonl`: raw outputs, proposals, claim checks and traces;
- `results.json`, `report.md`, `latency.json` and `manifest.json`.
