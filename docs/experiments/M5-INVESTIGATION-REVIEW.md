# M5 review brief, round 5: the v3.1 live dev run and the preliminary infrastructure

- **Branch:** `feat/m5-investigation`, on top of the accepted `914ad3f`.
- **Earlier briefs:** each is this file in git history, round 4 at `914ad3f` and round 3 at `8af85f4`.
- **Not done:** no merge, and M6 has not started.

## 1. Commits

| Commit | Content |
|---|---|
| `06241c6` | **The evaluated code.** Prompt `investigate-v3.1`, dataset naming and `validate`, the manifest split, the paired bootstrap, the preliminary config and the authoring spec |
| next commit | The v3.1 run artifacts and README, the docs, and learning note 03 §8 |

**Changed code:**
- `backend/src/ledgerlens/investigation/prompts.py`;
- `backend/src/ledgerlens/synthetic/investigations.py`;
- `backend/src/ledgerlens/evaluation/investigation_eval.py`.

**Tests:**
- `tests/synthetic/test_investigations.py`: naming, split, validate;
- `tests/evaluation/test_investigation_eval.py`: bootstrap and the preliminary config;
- `tests/investigation/test_citation_contract_v3.py`: the v3.1 prompt.

## 2. Prompt `investigate-v3.1` (ADR-0010, v3.1 note)

These are clarifications only:
- `item_code` is null for claims that are not item-bound (PO dates, totals, invoice numbers, authorization records);
- the formatting example is neutral (`"INR 1,234.50 per unit (rev. 2)"` → `"1234.50"`, and the quantity `"12"`). A test asserts that `298.00` and `"400"` no longer appear.

**Unchanged:** validator-v2 and all evidence protections.

## 3. The v3.1 live dev run (`evaluations/results/2026-12-19-m5-investigation-live-luna-dev-v3/`)

- **Before the run:** pricing re-read on 2026-12-19, unchanged. Ceiling $0.96, cap $1.00.
- **Outcome:**
  - `completed` at a clean `06241c6`, audit passed;
  - **95** calls and **$0.0269752**, with the ledger, account and predictions reconciled;
  - 190 LF ledger rows.

| | B v2 → v3.1 | C v2 → v3.1 |
|---|---|---|
| Final accuracy | 0.6667 → **1.0** | 0.6 → **0.9333** |
| Successful-investigation accuracy | 0.6 → 1.0 | 0.4667 → 0.9333 |
| Citation structural validity / correctness | 0.87 / 0.90 → 1.0 / 1.0 | 0.83 / 0.87 → 1.0 / 1.0 |
| Validator downgrades (failure codes) | 6 (18) → 0 (0) | 8 (22) → 1 (7) |
| Operational failures | 0 → 0 | 0 → 0 |
| Latency p50 / p95 | 2.05 / 5.54 → 2.14 / 4.72 s | 5.36 / 7.22 → 5.36 / 8.72 s |
| Cost | $0.0060 → $0.0061 | $0.0177 → $0.0209 |

- **Raw label accuracy:** 15/15 in all four runs.
- **Spend over both runs:** $0.0507358.
- **Paired bootstrap:** B−A +0.27 [+0.06, +0.58] and C−B −0.07 [−0.25, 0.0], for successful-investigation accuracy, over 12 clusters.

**For review: C inv-011, the one remaining downgrade.**
- **What C did:** it proposed the correct `reject_duplicate`, but cited the prior invoice's own record (`invoice:inv-011-a`, fetched with `get_invoice`) instead of the `similar:` comparison record.
- **Why it failed:** validator-v2 requires the candidate's `invoice_number` from a `similar:` record (`missing_claim:invoice_number:candidate`), and the prompt never says so.
- **The cascade:** the duplicate was not rejected, so the superseded quantity exception was investigated, giving `label_not_applicable`. That item is not scored.
- **Who it affects:** only C, which chooses its tools; B's prescribed lookups never take this path.
- **Not re-scored.**
- **Options:**
  - (a) state the requirement in the prompt;
  - (b) accept the prior invoice's own record as the candidate, which is a validator change (a new version) and needs the same care as validator-v2.

  I recommend (a), versioned, before the preliminary run.

**Conclusion (dev set, not held-out):**
- **No benefit from C:** fixed RAG matches or beats the agent on every case. C costs 3.4× as much and has 2.5× the median latency, with no measurable benefit.
- **Limits:** the 15 cases were used to design v3, so they are biased in its favour.

## 4. Preliminary infrastructure (not run)

- **Dataset naming:**
  - An optional `dataset.yaml` sets `{name, split ∈ dev | preliminary | held_out | adversarial}`, which goes into the manifest and the scorer-only list.
  - Without it, the dataset is the frozen dev set. Its manifest is unchanged byte for byte, which `check` confirms.
  - The run manifest's `dataset.split` comes from `dataset_split(manifest)`.
- **`investigations validate <dir>`:** a byte-exact rebuild, plus a check that, for every case, the deterministic core reaches the expected route and raises exactly the expected exceptions. The dev set passes. A test shows a wrong route being reported.
- **`paired_bootstrap`:**
  - **Scope:** 95% percentile CIs, with 1,000 resamples and seed 1234. They cover final accuracy, successful-investigation accuracy and macro-F1, per configuration and for B−A, C−A and C−B.
  - **Clustering:** the resampled unit is a case with all its exceptions, and an injected case is drawn with its clean case. All configurations share each draw, and superseded items are excluded.
  - **Where it appears:** `results.json` → `bootstrap`, and `report.md`.
  - **Tests:** a fixed seed reproduces exactly; identical configurations differ by exactly 0; the pair is never split; superseded items are excluded.
- **`evaluations/configs/m5-investigation-preliminary.toml`:**
  - dataset `prelim-investigation-v1`, cap $1.00, limits unchanged (60,000 tokens);
  - **the ceiling, documented:** the conservative ceiling (about $2.52) is above the cap, so the cap binds, and a run that reached it would abort with its spend recorded and no results;
  - **forecast:** about $0.07.
- **[Authoring spec](M5-SCENARIO-AUTHORING-SPEC.md)** for Codex. It covers:
  - the independence rules and permitted inputs;
  - file conventions (`pre-NNN` and `C-2xx`; `ho-NNN` and `C-3xx`);
  - the strict input formats, the item catalogue and the expectation format with canonical values;
  - coverage: 40 preliminary (20 price, 6 quantity, 5 duplicate, 3 authorization, 3 injection pairs) and about 60 held-out;
  - the `build` / `validate` requirements.

  It uses neutral examples only and exposes no development answers.

## 5. Verification (Windows, 2026-12-19)

| Check | Result |
|---|---|
| `pnpm run check` | passed: ruff, ruff format, strict mypy, 842 backend tests, and the frontend lint, typecheck and build |
| `pnpm run check:reference` | 2 passed |
| `pnpm run check:db` | 45 passed, including the 4 fresh-process probes |
| `investigations validate` on the dev set | exit 0 |
| Cleanup audit | 0 `ledgerlens_test_%` databases, 0 development rows |
| Budget and ledger | v3.1: $0.0269752, reconciled across ledger, account and predictions; 95 attempts |
| Secret scan | clean on the changes and the run artifacts |

## 6. Decisions for the user

1. The inv-011 candidate contract (§3): option (a) or (b), before the preliminary run.
2. Commissioning the Codex authoring task.
3. Authorising the preliminary run once the datasets exist and are validated.
