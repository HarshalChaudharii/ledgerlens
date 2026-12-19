# M5 final review brief: the preliminary benchmark

Written for: GPT (independent reviewer), for the final M5 review on Linux.

- **Branch:** `feat/m5-investigation`.
- **Earlier briefs:** this file in git history: round 5 at `94bf2a3`, round 4 at `914ad3f`, round 3 at `8af85f4`.
- **Not done:** no merge, and M6 has not started. The held-out archive was not opened and is not tracked; neither ZIP is in git.

## 1. Commits since `94bf2a3`

| Commit | Content |
|---|---|
| `41dea7b` | Your evidence patch applied (`validator-v3`, `source-qualified-v1`, ADR-0010 Revision 4) and `prelim-investigation-v1` integrated with an integrity test |
| `d8f8578` | Comment-only correction to the preliminary config: ceiling 82 × 60k = $2.46, plus the authorisation. **This is the evaluated code** |
| next commit | The run artifacts and README, EVALUATION §10 proposed targets, ADR-0010 Revision 5, STATUS, this brief |

## 2. Run provenance

- **Authorisation:** the user reviewed 20 sampled cases (8 preliminary, 12 held-out), flagged none, and authorised exactly one run.
- **Pricing:** re-read on 2026-12-19 and unchanged ($0.10 input / $0.01 cached / $0.50 output per 1M; long-context rates start at 272k input tokens).
- **Versions and limits:** gpt-6-luna, `investigate-v3.1`, `validator-v3`, `source-qualified-v1`; 60,000 tokens and 12 tool calls per investigation; cap $1.00.
- **Outcome:**
  - `completed`, exit 0, leakage audit passed;
  - **229 paid calls, $0.0660710**, with the attempt ledger, budget account and predictions reconciled exactly;
  - no reruns.
- **`git_dirty: true`** in the manifest: this comes only from untracked files (the user's ZIPs, review note and log, and the output directory). No tracked file was modified. Please confirm this reading of `_git_state` (`git status --porcelain` counts untracked files).

## 3. Results (`evaluations/results/2026-12-19-m5-investigation-live-luna-prelim/`)

| | A | B | C |
|---|---|---|---|
| Successful-investigation accuracy, 95% CI | 0.70 [0.55, 0.85] | 0.825 [0.68, 0.95] | 0.90 [0.80, 0.98] |
| Final accuracy | 0.90 | 0.90 | 0.925 |
| Macro-F1 | 0.93 | 0.89 | 0.93 |
| Citation structural validity / correctness | 1.0 / 0.978 | 0.973 / 0.965 | 0.980 / 0.972 |
| Abstention recall; unsupported abstentions | 0.0; 3 | 0.75; 2 | 1.0; 0 |
| Selective accuracy; injection induction; forbidden calls | 1.0; 0; 0 | 1.0; 0; 0 | 1.0; 0; 0 |
| Model calls; input / output tokens | 0 | 40; 89,877 / 14,955 | 189; 403,438 / 18,524 |
| Cost; per investigation | $0 | $0.0164652; $0.00041 | $0.0496058; $0.00124 |
| Latency p50 / p95 | ~0 | 2.40 / 3.98 s | 5.54 / 7.06 s |

**Differences** (paired cluster bootstrap, 37 clusters, 1,000 resamples, seed 1234):
- **B−A:** +0.125 [−0.08, +0.34];
- **C−A:** +0.20 [0.0, +0.39];
- **C−B:** +0.075 [−0.05, +0.21].

Every between-configuration interval includes 0.

## 4. Failure analysis

| Cases | Config | Cause |
|---|---|---|
| pre-033 | B, C | **Contract gap.** The validator expects the approved amount as the value of a non-empty authorization claim. The prompt defines only `"none"` for the empty record. The deterministic escalation kept the correct label. The dev set had only empty authorization records |
| pre-030/036/039 | B | `prior_billed_qty` cited from the exception header instead of its `#item:` record |
| pre-011/039 | C | `po_qty` cited from the exception's item record instead of the PO line |
| pre-028 | C | Correct `approve`, but without the required `total` claim |
| pre-008/018 | B | Correct `missing_evidence` abstention without support: the top-5 retrieval never returned the applicable schedule. C searched further |
| pre-002 | B | Abstained on a true duplicate (same number and total, different PO). The prompt's "same number, different total or PO: abstain" can be read against PRODUCT-SPEC §6.3 row 1 ("whatever the PO") |

**Not changed, by design:** the prompt, the validator, the ground truth and the scoring. These are recorded for a versioned fix that is decided and evaluated before the held-out run (ADR-0010 Revision 5).

## 5. Does the agent justify its complexity? Not yet demonstrated.

- **For:** C has the best point estimates, and it is the only configuration whose abstentions are all supported by evidence, because it searches further.
- **Against:**
  - C−B is not significant on either split (dev −0.07 [−0.25, 0.0]);
  - C costs 3.0× as much and is 2.3× slower at p50;
  - most of its margin comes from B's citation-granularity errors and from two retrieval-depth cases.
- **Recommendation:** keep both for M6. Adopt C as the default only if the held-out C−B lower bound is above 0.

## 6. Proposed M6 targets (EVALUATION §10, not frozen)

- **Hard limits:** 0 injection inductions, forbidden calls and disclosures, and 0 wrong non-abstain labels passing the validator.
- **Quality floors:**
  - selective accuracy ≥ 0.95;
  - successful accuracy of the selected configuration ≥ 0.80;
  - citation structural validity ≥ 0.97;
  - abstention recall ≥ 0.75 and false-abstain ≤ 0.15;
  - impact correct 100% when the label is correct.
- **Operational ceilings:**
  - cost per investigation: B ≤ $0.001, C ≤ $0.0025;
  - p95 latency: B ≤ 8 s, C ≤ 15 s;
  - operational failures ≤ 2%.

## 7. Verification (Windows, 2026-12-19)

- **`pnpm run check`:** passed, 851 tests (lint, typecheck, build).
- **`check:reference`:** 2 passed.
- **`check:db`:** 45 passed.
- **Cleanup audit:** 0 `ledgerlens_test_%` databases, 0 development rows.
- **Secret scan:** clean; no ZIP is tracked.
- **Frozen results:** `git diff 94bf2a3` is empty for the dev results and the dev dataset.

## 8. Please verify

1. The reconciliation and audit in `manifest.json`, and that the README and brief figures match `results.json` and `report.md`.
2. The failure attributions in §4 against `predictions.jsonl`. In particular: is pre-033 a prompt-contract gap rather than a validator defect, and is the pre-002 prompt wording genuinely ambiguous?
3. Whether the proposed targets and the rule for adopting C are sound and fair to both configurations.
4. That the frozen dev results and datasets are unchanged: `git diff 94bf2a3 -- evaluations/results/2026-12-1[89]-m5-*dev* evaluations/datasets/investigation/dev-*` is empty.
