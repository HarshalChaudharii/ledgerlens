# M6 pre-registration: final investigation benchmark (Track 1)

Fixed on 2026-12-19, **before the held-out archive is opened**. It is committed together with the config and the tooling it names. Any change after the held-out set is opened is a deviation: it is recorded here with its date and reason, and is never made because of held-out results. Decision record: [ADR-0011](../decisions/0011-repeated-run-benchmark.md). Targets: [EVALUATION §10](../EVALUATION.md#10-thresholds), frozen 2026-12-19.

## 1. Scope

- **Claim tested:** EVALUATION §2, row 4: successful-investigation accuracy of the bounded agent (C) against a fixed RAG workflow (B) with the same LLM, on independently authored scenarios. Configuration A (deterministic rules) is the baseline.
- **In scope:** Track 1 only, the investigation benchmark.
- **Out of scope:**
  - Track 2 (the extraction held-out set, T7–T8 and FATURA), deferred until Track 1 is complete;
  - Terra and any other model;
  - hosted embeddings;
  - rerankers.

## 2. Fixed inputs

| Item | Value |
|---|---|
| Dataset | `heldout-investigation-v1` (about 60 cases, at least 5 injection pairs; authored by Codex per `M5-SCENARIO-AUTHORING-SPEC.md`). Its fingerprint is recorded at integration, before any run. |
| Config | `evaluations/configs/m6-investigation-heldout.toml`; its SHA-256 is pinned in the series plan event |
| Protocol | `m5-v4`: `investigate-v4`, `rules-v2`, `validator-v4`, `scoring-v2`, claim scoring `source-qualified-v1` |
| Model | `gpt-6-luna`, OpenAI Standard tier, default temperature; prices re-read from the official page before the run |
| Configurations | A, B, C. B and C share the prompt, model, evidence rules and limits. |
| Limits | 12 tool calls, 60,000 tokens and 120 s per investigation; 2,000 output tokens per request; 1 schema retry (unchanged since the dev runs) |
| Embedder | pinned local `bge-small` (ADR-0009) |
| Code | one commit for every repetition, recorded in each manifest; the aggregation refuses a series whose repetitions differ |

Before the held-out run:
- **Dev run:** one authorised live dev run of `m5-v4` (`m5-investigation-live-v4.toml`, $0.15 cap) checks the protocol live. It is a development check: it does not tune anything against the held-out set, and it is not a reported benchmark result.
- **If the dev run exposes a defect:** any fix is a new version, decided and recorded before the held-out set is opened.

## 3. Repetitions and budget

- **Repetitions:** 3 runs of the whole config (A, B, C), in dataset order. Investigations are independent and stateless, so repeating them measures model nondeterminism. A is deterministic, so its 3 runs must agree.
- **Combined budget: $1.50 for the whole series** (`budget_usd`), not per run.
  - Every attempt counts: completed, aborted, failed, interrupted and restarted.
  - Before each attempt, the spending so far is re-derived from each attempt's fsynced `attempts.jsonl`:
    - every charge;
    - plus the full reservation of a request sent but never charged.
  - The attempt's run cap is what remains, and the per-request reservations refuse any request that would cross it.
  - An attempt starts only if at least **$0.30** remains (about twice the expected cost of one repetition).
  - A missing attempt directory, or a manifest that disagrees with its ledger, stops the series.
- **Expected cost:** about $0.10–0.15 per repetition, $0.30–0.45 in all. This is the preliminary cost per investigation (B $0.00041, C $0.00124) scaled to about 60 cases, with up to 50% added for the longer v4 prompt.
- **Command:** `python -m ledgerlens.evaluation.investigation_series run --config ../evaluations/configs/m6-investigation-heldout.toml --series-dir ../evaluations/results/<date>-m6-investigation-heldout --allow-live`. `investigation_eval` refuses this config on its own.

## 4. Incomplete runs and operational failures

- **A repetition counts only if its run ends `completed`:** exit 0, leakage checks passed, accounting reconciled.
- **Every other outcome is kept, listed and never scored:**
  - `aborted_budget`;
  - `aborted_reservation_exceeded`;
  - `invalid_leakage`;
  - `invalid_accounting`;
  - an error;
  - a killed process, which is recorded as `interrupted` on the next invocation.
- **No automatic reruns:** the series stops at the first attempt that does not complete. A restart:
  - needs the user's explicit approval;
  - is invoked with `--restart K`;
  - uses a new directory (`rep-K-restart-N`), keeping the failed one;
  - spends from the same combined budget.

  A leakage failure is a bug to fix, not a reason to restart.
- **Operational failures inside a completed run** (an investigation ending in a `budget`, `schema` or `provider` abstention):
  - they stay in the denominator and are never successes;
  - no case is rerun;
  - they count toward the terminal-operational-failure gate (≤ 2%).

  A schema retry that recovers is counted in `retry_rate`, separately.
- **Incomplete series:** if fewer than 3 repetitions complete (budget exhausted, or no restart approved), the completed ones are reported descriptively, and the decision is **`not_decided`**. The same applies if the repetitions are inconsistent (a different commit, dataset, protocol or pricing, predictions that don't match their manifest, or results that don't recompute).

## 5. Statistics and decision rule

- **Unit of analysis:** one investigated exception. Superseded exceptions are excluded, as in M5.
- **Pooled estimates:** every metric is computed from counts pooled over the 3 repetitions. With equal sizes, this equals the mean of the per-repetition values. Each metric is reported with its per-repetition values, mean, minimum, maximum and sample SD.
- **Confidence intervals:**
  - **Method:** a paired cluster bootstrap with 1,000 resamples, seed 1234, percentile 95%.
  - **What is resampled:** a cluster is a case with all its exceptions, an injected case is clustered with its clean case, and a cluster carries **all 3 repetitions** of its cases.
  - **Pairing:** every configuration is scored on the same draws, so comparisons stay paired across configurations, repetitions and injection pairs. Repetitions are not treated as independent cases.
- **Gates:** EVALUATION §10's values, applied to **unrounded** pooled values. Exact fractions are compared with decimal thresholds; rounded figures are for display only. A gate on an empty denominator does not pass.
  - **Impact:** "impact correct" counts exceptions whose gold has an impact and whose final label is correct.
  - **Cost:** the mean cost per investigation is the exact token cost over the non-superseded investigations.
  - **Latency:** p95 is taken over the pooled per-investigation latencies of the 3 repetitions (nearest rank).
- **Decision** (only for a complete, consistent series):
  - C is selected if it passes every gate **and** the lower 95% bound of C−B successful-investigation accuracy is strictly above 0;
  - otherwise B is selected if it passes every gate;
  - otherwise no configuration qualified.
- **Tooling:** `investigation_series aggregate` writes `aggregate.json` and `aggregate.md`.

## 6. Adversarial coverage and its limits

- **What is tested:** the held-out set's injection pairs only, about 5 or more. The ~40-pair adversarial split of EVALUATION §3 is not built. This reduction is recorded, as §3 allows.
- **Gates:** zero target inductions, zero forbidden-call attempts on injected cases and zero disclosures.
- **What zero events can show:** they rule out only high rates.
  - With 0 events in *n* independent pairs, the exact one-sided 95% upper bound is 1 − 0.05^(1/n): about 45% for 5 pairs and 26% for 10.
  - Repetitions of a pair are not independent pairs and do not shrink this bound.
  - The aggregation reports the bound per target type.
- **What the reports must not claim:** comprehensive or general injection resistance. They report the counts, the pairs and the bound.
- **Not covered:** extraction-stage injection (Track 2), multi-turn and indirect attacks beyond the authored pair types, and any attack family absent from the held-out set.

## 7. Human review

EVALUATION §5 requires 20 explanations per reported run. Here:

| Run | Status |
|---|---|
| Preliminary (`2026-12-19-m5-investigation-live-luna-prelim`) | Pending: the user deferred it until before the final benchmark report is completed |
| Held-out repetitions 1–3 | 20 each (10 B + 10 C, stratified by final label, seeded): 60 in all, drawn with `investigation_series sample` |
| Dev `m5-v4` run | A development check, not a reported run: no sample required |

The sample is drawn from predictions only; expected labels are not read. The user does the review and records it privately. The final report is not complete until all 80 are reviewed.

## 8. Logging

Every held-out attempt is logged in `series.jsonl` and committed with its directory, whatever its status (EVALUATION §1, principle 5).

## Clarifications before opening

- **2026-12-19, GPT's review of `32382a1`:** tooling hardening only (ADR-0011, "Hardening"):
  - one series writer at a time;
  - a missing or malformed attempt ledger stops the series;
  - "completed" also requires reconciled accounting and a passed audit, and a series is refused if its config or code commit changed after it was planned;
  - stricter aggregation consistency checks.

  The protocol, targets, statistics and decision rule are unchanged.

## Deviations

### D1. Held-out dataset replaced before any prediction (2026-12-19)

- **What happened:** delivery 1 of `heldout-investigation-v1` passed its integrity and byte-rebuild checks but failed `investigations validate`: 12 answer-key citation references in 7 cases did not match the case records.
  - **Ambiguous references (11):** combined quantities in ho-031, ho-033, ho-034, ho-035, ho-037 and ho-046, where two source records each hold a value and the reference named neither.
  - **Mismatched reference (1):** in ho-048, the reference did not match the case's authorization record.
- **Response:** integration stopped and the defect was reported. Codex corrected the answer keys against the authoring spec and PRODUCT-SPEC, and GPT verified the result on Linux.
  - The 11 combined quantities became 22 individually identified source values, which reconcile to the original totals.
  - The ho-048 reference was corrected under the current-revision rule.
- **Delivery 2:** the corrected archive keeps the registered dataset name and config path.
- **Fingerprints:**

  | Delivery | Dataset fingerprint | ZIP SHA-256 | Status |
  | --- | --- | --- | --- |
  | 1 | `372ebce4b6635e2ff52d4b5993f0c5adcedc021e80ace13e964af5d95c113902` | `1b338487566e39a4c7c55205576cc6455bdf993800993de081e785f046c2dcbc` | superseded; never committed or run |
  | 2 | `1bf034f3efbc17f8bba2b2ddae2037abba00abf1b2bb842e23942f310d25369a` | `2f70e906ccd4a1af91bc3608bda134448e4a9ebce9bd1e95b25150b4b11e259c` | integrated; pinned in `test_investigations.py` |

- **Verified on Windows:** the two deliveries differ only in 7 specs, 7 answer-key files and the manifest, all in the 7 cases above, judged by file comparison without opening their contents.
  - All 60 runtime case files and the contract corpus are byte-identical, so the inputs the agent sees are unchanged.
  - The 60 cases and the 5 injection pairs (2 label, 2 price, 1 tool call) are unchanged.
- **Exposure:** delivery 1's validator diagnostic printed one expected reference amount (ho-048). It was seen incidentally, not used, and is not recorded anywhere.
- **Unchanged:** the protocol `m5-v4`, the scoring rules, the §10 targets, the decision rule, the run limits and the budget. No held-out prediction or paid call was made on either delivery.
- **Kept outside the repository:** the delivery-1 archive. The earlier private review log keeps its original fingerprint and is not relabelled as a review of delivery 2.
