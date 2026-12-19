# 03 · Evaluation metrics for extraction

How LedgerLens turns "the extractor read this invoice" into numbers that hold up to scrutiny. All of this is **Implemented** in M2 step 3 ([`extraction_metrics.py`](../../backend/src/ledgerlens/evaluation/extraction_metrics.py), [`assignment.py`](../../backend/src/ledgerlens/evaluation/assignment.py)), following EVALUATION §5. The scorer takes only a gold `Invoice` and a predicted `Invoice | None`, so it is **independent of which extractor** produced the prediction.

---

## 1. TP, FP, FN, precision, recall and F1

**What.** Each extracted header field becomes a tuple `(document, field, normalised value)`.
- **TP:** the predicted tuple equals a gold tuple.
- **FP:** a predicted tuple with no equal gold tuple.
- **FN:** a gold tuple with no equal prediction.

From those counts:
- **precision** P = TP / (TP + FP): *of what I extracted, how much is right?*
- **recall** R = TP / (TP + FN): *of what's on the page, how much did I get?*
- **F1** = 2PR / (P + R), the harmonic mean.

**Why not plain accuracy?** True negatives are meaningless here: there are infinitely many values the model *didn't* output. P and R separate two failure modes that matter differently in finance:
- low precision means invented or wrong values, which can flow silently into matching;
- low recall means missing values. That isn't harmless: a missing PO reference blocks matching, and a missing invoice line understates the amount checked against the PO and receipt, so an omission can be financially significant too.

**How one field is scored** (`_score_header_field`):

| Case | TP | FP | FN |
|---|---|---|---|
| Correct value | 1 | 0 | 0 |
| Wrong value (substitution) | 0 | 1 | 1 |
| Missing value of an **optional** field (omission) | 0 | 0 | 1 |
| Value for a field gold lacks (hallucination) | 0 | 1 | 0 |
| Whole document failed the schema | 0 | 0 | 1 per gold field |

**Omission depends on the field.** Only optional fields can be missing from a parsed prediction; among the scored header fields, that's `supplier_tax_id`. A missing **required** field, such as `total` or `po_ref`, fails the schema, and then the *whole document* scores as missed: one FN per gold field and line. So omitting one required field costs far more than omitting an optional one.

A substitution costs **both** an FP (a wrong value was asserted) and an FN (the true value was missed), so wrong answers are penalised more than abstaining. That's a deliberate push towards "omit rather than guess".

**Worked example** (the EVALUATION example, which is also a test): 8 gold header fields, 7 read correctly and the total wrong. TP = 7, FP = 1, FN = 1, so P = R = 7/8 and F1 = **0.875**.

**Why the harmonic mean?** It's dominated by the smaller value. P = 1.0 with R = 0.1 gives F1 ≈ 0.18, while the arithmetic mean would flatter it at 0.55.

**Normalisation before comparison:**
- amounts compare as `Decimal` values (1250.0 == 1250.00);
- dates as dates;
- text is case-folded with whitespace collapsed (`"ACME   tools"` matches `"Acme Tools"`);
- item codes must match exactly.

Normalisation is part of the metric definition. Loosen it, and scores rise without the model improving.

**Limitations.**
- Convention: an empty denominator is reported as 0.0.
- F1 weighs every field equally, but a wrong total is far worse than a wrong supplier tax id. So per-field counts (`header_by_field`) and exact-match rates (§3) are reported alongside.

**Interview questions.**
- *Precision vs recall in extraction?* "Precision is how much of what I output is right; recall is how much of the document I captured. In accounts payable I weight precision, because a confidently wrong amount is worse than a blank field a human fills in."
- *Why does a wrong value count as both FP and FN?* "It asserts something false and misses the truth. Counting both makes guessing worse than abstaining."

**Self-check.** A document has 8 gold fields. The model gets 6 right, gives 1 wrong value, and invents 1 field gold doesn't have. Compute P, R and F1. (Answer: TP = 6, FP = 2, FN = 2, so P = R = F1 = 0.75.)

---

## 2. Micro vs macro averaging

**What.**
- **Micro:** pool the TP/FP/FN counts across all documents (or classes), then compute P/R/F1 once.
- **Macro:** compute the metric per document (or class), then take the plain average.

**Numerical example** (computed). Document A has TP = 9, FP = 1, FN = 0; document B has TP = 1, FP = 3, FN = 6.

| | Precision | Recall | F1 |
|---|---|---|---|
| **Micro** (pooled 10 / 4 / 6) | 0.714 | 0.625 | **0.667** |
| **Macro** (F1 per document: 0.947 and 0.182) | — | — | **0.565** |

Micro is dominated by documents with many fields. Macro gives every document, or class, equal weight, so it exposes the bad one.

**In LedgerLens.**
- **Implemented:** micro for header tuples and strict lines, as EVALUATION specifies (`aggregate` sums `Counts`).
- **Planned:** **macro-F1 over recommendation labels** for the agent (M5). A rare label such as `reject_duplicate` must count as much as a common `approve`. Under micro averaging, a model that ignores rare labels can still look good.

**Interview question.** *When would you use macro-F1?* "When classes are imbalanced and rare classes matter, as with exception labels. Micro reflects overall volume; macro tells you whether you're failing a minority class."

**Self-check.** Why can micro-F1 hide a model that never predicts a rare label?

---

## 3. Exact-match evaluation

**What.** Binary per-document checks:
- **total exact match:** the predicted total equals the printed total;
- **document exact match:** no header FP or FN, and every line strictly correct.

**Why.** F1 can hide how errors are spread. A high field F1 can coexist with many documents each containing one error. F1 shows *how much* is wrong; document exact match shows *how many documents* were extracted completely correctly **on the scored fields**.

**What it does not measure.** It covers only the specified scored fields: the header fields and the strict line fields. It ignores `description`, `notes` and `service_period`. It is **not** a measure of touch-free processing or business automation. Whether an invoice needs a human also depends on arithmetic validation, matching and exceptions, none of which this metric sees. Claiming an "automation rate" would need its own end-to-end measurement.

**Limitations.** It's harsh and coarse: one trivial difference fails the whole document. Its meaning depends entirely on the normalisation rules. Description isn't strict, so a description typo doesn't break document exact match.

**Code.** `score_document` (`total_match`, `exact_match`) and `aggregate` (`total_exact_match_rate`, `document_exact_match_rate`).

**Secondary diagnostics** (added 2026-12-14 after review; the primary definitions above are unchanged). The strict metrics deliberately ignore a predicted optional value that gold lacks, such as a `line_tax` the invoice doesn't print. So two diagnostics are reported *separately*:
- **Unsupported optional-field predictions:** count and rate. The denominator is stated explicitly: *opportunities*, the optional slots gold lacks (optional header fields gold lacks, plus aligned lines without a gold `line_tax`), with schema failures excluded.
- **Full transcription exact match:** every printed field matches, including `description`, `notes`, `service_period` and `line_tax`; every line is aligned; and nothing unsupported is present.

They reuse the scorer's alignment and normalisation, so they never disagree with the primary metrics about which lines pair up. Lesson: when a metric excludes something by design, report the excluded behaviour somewhere, or it becomes invisible. Code: [`diagnostics.py`](../../backend/src/ledgerlens/evaluation/diagnostics.py).

**Interview question.** *Your field F1 is 0.98. Is the system ready?* "Not necessarily. I'd check document exact match and the total exact-match rate, because errors spread across documents can leave many invoices with at least one wrong field. Even those only cover extraction; readiness also depends on validation and matching results end to end."

---

## 4. Line-item alignment

**What.** Before scoring lines, decide **which predicted line corresponds to which gold line**. Lines have no shared IDs, the order can differ, codes repeat, and an extractor can misread a code.

**Why it's hard.** Naive pairing by position or by first-matching code gives wrong scores:
- a reordered but perfect extraction looks wrong;
- two lines with the same code get cross-paired;
- a misread code turns one wrong line into one "missing" plus one "invented" line.

**How it works** (`align_lines`):

```mermaid
flowchart TB
    start["gold lines, predicted lines"] --> s1["1. group by identical item_code"]
    s1 --> a1["assignment within each code, maximising in order:<br/>1. strictly correct pairs<br/>2. equal strict values (line_tax only if gold has it)<br/>3. order of appearance"]
    a1 --> left["all still-unpaired lines"]
    left --> s2["2. assignment on description similarity<br/>(normalised; SequenceMatcher ratio)"]
    s2 --> keep{"similarity >= 0.8?"}
    keep -- yes --> pair["aligned pair"]
    keep -- no --> un["unaligned: predicted = FP, gold = FN"]
```

**Scoring after alignment** (strict line-item F1):

| Line outcome | TP | FP | FN |
|---|---|---|---|
| Aligned, all strict fields equal (`item_code`, `qty`, `unit_price`, `tax_rate`, `line_net`; `line_tax` only if gold has it) | 1 | 0 | 0 |
| Aligned, any strict field wrong | 0 | 1 | 1 |
| Predicted line unaligned | 0 | 1 | 0 |
| Gold line unaligned | 0 | 0 | 1 |

**Worked example** (a test). Gold has two lines with code `A`: (qty 10, ₹5.00, net 50.00) and (20, ₹7.00, 140.00). The prediction lists them swapped, with the second price wrong: (20, ₹7.50, 150.00), then (10, ₹5.00, 50.00).
- **Pairing by position:** both pairs are wrong, giving TP 0, FP 2, FN 2.
- **Value-based assignment:** gold 0 pairs with predicted 1 (a strictly correct pair), and gold 1 with predicted 0 (only qty and rate equal). Result: TP 1, FP 1, FN 1, which is the truth: one line right, one wrong.

**A bug found in review (fixed 2026-12-14).** The first objective counted equal values only among `qty`, `unit_price` and `line_net`. Two lines `A`, qty 1, ₹100, net ₹100 at **5%** and at **18%**, predicted exactly but in reversed order, tied on that score. Position then broke the tie, which cross-paired them: TP 0, FP 2, FN 2 for a perfect extraction. The objective now compares *every* strict field (`tax_rate` included, `line_tax` when gold prints it), and puts fully correct pairs first. Lesson: an alignment objective must see every field that decides correctness, or ties get resolved arbitrarily.

**The similarity threshold** is exact. SequenceMatcher's ratio is 2·matches / total characters, kept as a `Fraction`, so 0.8 is compared without float error:
- `"abcde"` vs `"abcdz"` = 2·4/10 = 0.80: aligned (the boundary test);
- `"hex bolt m8"` vs `"hex bolt m9"` = 0.909: aligned.

**Design subtlety.** Using the scored values to align can inflate scores, because the scorer picks pairings that *look* correct. So values are used **only among lines that share an item code**. Those lines are interchangeable identifications of "the A lines", and any one-to-one pairing between them is equally legitimate, so choosing the most consistent pairing is fair. Across different codes, and in the description fallback, values are never used.

**Limitations.**
- A threshold of 0.8 can align two genuinely different but similarly named items ("Bolt M8" vs "Bolt M10").
- Description similarity is character-based, not semantic.

**Code.** `align_lines`, `_similarity`, `_assign`, `_strictly_equal`, `_score_lines`. Tests in [`test_extraction_metrics.py`](../../backend/tests/evaluation/test_extraction_metrics.py) cover repeated codes, a misread code, duplicates, hallucinated and missing lines, and the 0.8 boundary.

**Interview questions.**
- *How do you score line items when the order and IDs aren't reliable?* "I align first: an optimal assignment within identical item codes, then a description-similarity fallback with a threshold. Then I score each aligned pair strictly. A wrong line counts as one FP and one FN, and unaligned lines count as hallucinated or missed."
- *Why not match by position?* "Extractors reorder lines and codes repeat. Positional matching turns a perfect but reordered extraction into a failure."

**Self-check.** Why does a misread item code (`AI` for `A1`) still produce an aligned pair, and what does that pair score?

---

## 5. Hungarian assignment algorithm

**What.** It solves the **assignment problem**: given an n × m cost matrix, pair rows with columns one-to-one, minimising the total cost. It runs in polynomial time (O(n²m) here).

**Why not greedy?** Greedy (take the cheapest pair first) can be badly wrong:

```
cost = [[1,   2],
        [2, 100]]
greedy:  (0,0)=1, then forced (1,1)=100  -> 101
optimal: (0,1)=2 + (1,0)=2               ->   4
```

**How it works, briefly.** It keeps a "potential" (a price) for every row and column. It repeatedly finds the cheapest way to add one more row to the matching, using costs reduced by those potentials, then updates the potentials. The details come from linear-programming duality, and you don't need them for interviews. Know what it optimises, why greedy fails, and its complexity.

**Our implementation choices.**
- **Integer costs only**, so the result is exact and deterministic.
- **Several priorities in one integer cost:**

  ```
  score = strict × (5·k + 1) + equal_values     k = min(n, m); equal_values ≤ 5 per pair
  cost  = -score × weight + |a − b|              weight = n·m + 1
  ```

  Each multiplier exceeds the largest possible total of the term below it: a strictly correct pair outweighs any total of equal values, which in turn outweighs any total displacement. That's how "strict matches, then equal values, then order of appearance" becomes a single integer minimisation.
- **Hand-written (~50 lines) instead of SciPy's `linear_sum_assignment`**, to avoid a large dependency for one function. In exchange, it must be tested. `test_assignment.py` compares it with brute force over all permutations on 40 random matrices, including rectangular ones and negative costs.

**Alternatives.** SciPy (battle-tested, but a heavy dependency). Brute force (factorial time; fine for at most about 8 lines). Greedy (fast, wrong). An integer-programming solver (overkill).

**Limitations.** It optimises only what the cost encodes, so a badly designed cost gives a "perfect" but meaningless pairing. It's O(n³) in the worst case, which is irrelevant at our limit of 200 lines.

**Code.** [`assignment.py`](../../backend/src/ledgerlens/evaluation/assignment.py) (`min_cost_assignment`), and `_assign` in [`extraction_metrics.py`](../../backend/src/ledgerlens/evaluation/extraction_metrics.py).

**Interview questions.**
- *What does the Hungarian algorithm solve, and where did you use it?* "Optimal one-to-one matching under a cost matrix. I used it to align predicted invoice lines with gold lines, so the scores don't depend on line order."
- *How did you encode a tie-break?* "Lexicographically, in one integer cost: the primary score times a weight larger than any possible tie-break total, plus the tie-break term."
- *How do you know your implementation is right?* "It's property-tested against brute force on random matrices."

**Self-check.** Build a 2 × 2 cost matrix where greedy fails, and explain why the weight must exceed the maximum total displacement.

---

## 6. Baseline comparisons

**What.** A simple, cheap reference system that every sophisticated system must beat. Our extraction baseline is the **PDF text layer + rules** (`rules_baseline.py`): pypdfium2 text, a label lexicon for templates T1 and T2, and a line-item regex. No model is involved.

**Why.** A number alone ("the LLM gets 0.95 F1") says nothing. The baseline answers whether the LLM is worth its cost and latency, and on which inputs. The plan (EVALUATION §7) compares rules against a multimodal LLM, both scored by the same provider-independent metrics.

**How our baseline behaves.**
- **Its heuristics can be wrong, not just incomplete.** Its output is untrusted and parsed by the same schema as any extractor's. A field whose label isn't found is omitted: a missing optional field is just missing, and a missing required field fails the document. But the rules can also produce *wrong* values:
  - the supplier name is "the first line that isn't a title";
  - for header fields, the first line with a known label wins;
  - one row regex reads line items, and its optional leading row number is ambiguous with a numeric item code. `1234 Steel bolt 1 100.00 18% 100.00` is read as row 1234 with item code `Steel`.

  These limits are documented and pinned by a test, not engineered away. The baseline should stay simple.
- **A real bug surfaced during testing.** When a supplier has no tax id, two columns share one baseline and the text layer merges them: `Sahyadri Packaging Works Invoice No: SPW/2026/2001`. Fix: a general rule that a label ending in ":" or "." starts a new field segment. A regression test covers it.

**Measured** (inspection only; prototype stage, not a benchmark claim):

| Data | Header tuples | Lines | Document exact match |
|---|---|---|---|
| Prototype, 8 docs (`v0-prototype`) | 61 / 61 | 26 / 26 | 1.0 |
| Stress run, 1,000 generated docs (seed 777) | 7,807 / 7,807 | 3,518 / 3,518 | 1.0 |

**Interpreting that honestly.** A perfect baseline means the **current data can't separate systems**: clean digital PDFs of the two templates the rules were written for. It is *not* evidence the problem is solved. The informative comparisons need scans (no text layer, so the baseline gets nothing without OCR) and unseen templates (where the label lexicon doesn't apply). Those are planned.

**Pitfalls to avoid** (planned controls in EVALUATION):
- **Strawman baselines.** A baseline deliberately made weak inflates the "gain".
- **Tuning on the test set.** The baseline's rules may only be adjusted on dev data.
- **Unequal budgets.** For agents, the A/B/C comparison gives the hybrid-RAG baseline the same model and budget, so the orchestration gain is isolated.

**Code.** [`rules_baseline.py`](../../backend/src/ledgerlens/extraction/rules_baseline.py) (`pdf_text`, `extract_fields`, `_segments`, `extract_invoice`), tests in [`test_rules_baseline.py`](../../backend/tests/extraction/test_rules_baseline.py).

**Interview questions.**
- *Why build a rule-based baseline in an LLM project?* "To prove the LLM adds value per rupee and per second. If rules match it on digital PDFs, the LLM's value is in scans and unseen layouts. That's a more honest and more useful claim."
- *Your baseline scored 100%. What does that tell you?* "That my development data is too easy, not that extraction is solved. It told me to add scans and unseen templates before comparing systems."

**Self-check.**
1. What would you expect the baseline's recall to be on an image-only scan, and why?
2. Name two ways a baseline comparison can be made unfair.

---

## 7. Controlled model comparison and cost–quality trade-offs

**What.** A **controlled experiment** changes exactly one variable (here, the model) and holds everything else fixed, so any difference in results can be attributed to that variable and not to something that changed alongside it. A **cost–quality trade-off** puts accuracy next to what it costs (USD per document, latency) instead of ranking models on accuracy alone.

**Why.**
- If the prompt, schema, data, code or settings also changed between runs, a metric difference could come from any of them. Then the comparison says nothing about the model.
- In accounts payable, an accurate model may still be the wrong choice if it costs 10× more per invoice, and a cheap one is worthless if its errors need human rework.
- **Cost per correctly extracted document** combines both: it is the spend divided by the documents that need no correction.

**How LedgerLens controls it** (each item is in both run manifests, so it is checked rather than assumed):

| Held constant | Evidence in the manifest |
|---|---|
| Code | the same `git_commit`, with `git_dirty: false` |
| Dataset | the same `dataset.sha256` |
| Prompt and output schema | the same `prompt_sha256` and `schema_sha256` (added for this comparison) |
| Settings | the same `provider_settings`: `max_output_tokens`, `reasoning_effort`, `detail` |
| Scoring | the same scorer and the same pricing-table version |

Only `model` differs. `served_models` records the exact snapshot the API actually used. The comparison tool (`python -m ledgerlens.evaluation.compare`) refuses runs on different datasets and runs that are not `completed`.

**Measured** (2026-12-14, prototype inspection only: 8 synthetic digital invoices, **one run per model**; details in [`evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna/`](../../evaluations/results/2026-12-14-m2-extraction-openai-mini-vs-luna/README.md)):

| | gpt-5.4-mini | gpt-6-luna |
|---|---|---|
| Header F1 | 0.852 | 1.000 |
| Strict line F1 | 0.269 | 1.000 |
| Document exact match | 1/8 | 8/8 |
| Full transcription exact match (secondary) | 1/8 | 7/8 |
| Cost per invoice | $0.001984 | $0.000240 |
| Cost per exact document | $0.015871 | $0.000240 |

On this sample the cheaper model was also the more accurate one, so there was no trade-off to make. That will not always hold: often the accurate model costs more, and the decision depends on what an error costs downstream.

**What the data showed, and what it can't show.**
- Mini differed from gold on 43 fields. 40 were wrong transcriptions of printed amounts, all of ₹1,000 or more (which are printed with thousands separators): 40 of 71 such amounts (`1,15,967.18` → `1.15`). No printed amount below ₹1,000 was wrong. The other 3 were **unsupported** `line_tax` values on an invoice that prints no line tax. One document with separated amounts was nevertheless extracted perfectly.
- Luna differed on 1 field, also an unsupported `line_tax`. The two runs differ on 44 fields: 43 mini errors and 1 luna error. An earlier summary that called all 44 "mini's" was wrong. Counting differences *between* runs is not the same as attributing errors to one of them.
- That is a **correlation in one run**. It doesn't tell us *why* the model behaved this way. Inventing a mechanism ("it can't read Indian number formats") would be an unsupported claim: one document with Western separators failed and another succeeded.
- The validator marked every one of mini's 7 inexact documents `invalid`. In 4 of them the header totals were right, so a totals-only check would have passed them. This is concrete evidence for the deterministic arithmetic check after extraction.
- **doc-0002** carries a planted one-paisa rounding difference. Luna copied the printed values faithfully, and the validator reported `rounding_warning`. That's the intended division of labour: the model transcribes, and deterministic code judges the arithmetic.

**Why one run is not enough.**
- Live models are nondeterministic, so a second run could differ.
- Eight easy documents from two templates also can't represent scans or unseen layouts.
- Before claiming one model is better: repeat runs (report the spread), a larger development set with shuffled templates, scans, FATURA v2, then the held-out split (EVALUATION §11).

**Limitations.**
- Percentiles from 8 calls are not meaningful beyond inspection.
- The pre-run token estimate was about 8× the actual input. That is safe for the budget, but it would block large runs unnecessarily, so it should be calibrated from these measurements.
- Prices are list prices recorded on a date and can change.
- A strict metric can hide behaviour. Luna put the header tax into an unprinted per-line tax field on one invoice. The strict line match ignores that by design, and only per-field `line_tax` accuracy shows it (15/16).

**Code.** [`compare.py`](../../backend/src/ledgerlens/evaluation/compare.py) (`compare`, `field_differences`, `summary`); manifest hashes in [`harness.py`](../../backend/src/ledgerlens/evaluation/harness.py) (`_provider_settings`); tests in [`test_compare.py`](../../backend/tests/evaluation/test_compare.py).

**Interview questions.**
- *How do you compare two LLMs fairly?* "Change only the model. Same commit, dataset hash, prompt and schema hashes, settings and scorer, all recorded in each run's manifest and checked, not assumed. Then compare quality and cost together, including cost per correct document, and repeat runs before claiming anything."
- *The cheaper model won. Would you switch production to it?* "Not on 8 documents and one run. It's a reason to prioritise it in the next, larger experiment with scans and unseen layouts, with repeated runs to see the variance."
- *A model's totals were right but the document was wrong. How did you catch it?* "Deterministic arithmetic validation: the line items didn't reconcile with the totals, so the document was marked invalid even though the headline numbers looked fine."

**Self-check.**
1. List four things that must be identical between two runs before a metric difference can be attributed to the model.
2. Model A costs $0.002 per invoice with 6/8 exact; model B costs $0.0005 with 2/8 exact. Which has the lower cost per exact document? (A: $0.016 / 6 ≈ $0.0027; B: $0.004 / 2 = $0.002. B is lower, but it needs 6 of 8 documents corrected by hand. Cost per exact document ignores the cost of fixing the rest.)
3. Why is "mini fails on Indian number formatting" not a supported conclusion from this run?

## 8. Paired cluster bootstrap confidence intervals

**Status:** Implemented (M5); first used on the v3.1 dev run (15 cases, descriptive only).

**What:** you resample the test cases with replacement many times (1,000, with a fixed seed), recompute the metric on each resample, and read the 2.5th and 97.5th percentiles as a 95% interval.
- **Paired:** every configuration is scored on the *same* resample, so the interval for B − A reflects only the difference between configurations, not luck in which cases were drawn.
- **Cluster:** dependent items are drawn together. Here a case carries all its exceptions, and an injected case is always drawn with its clean twin.

**Why LedgerLens uses it:**
- **Small samples:** with 15–40 cases a single accuracy figure misleads. The interval shows how much of a difference could be noise.
- **Dependent items:** the paired injection cases share their records, so resampling them independently would understate the uncertainty.

**Where:** `backend/src/ledgerlens/evaluation/investigation_eval.py` (`paired_bootstrap`); its output goes to `results.json` under `bootstrap` and to `report.md`. Tests: `tests/evaluation/test_investigation_eval.py`.

**Why this approach over alternatives:**
- **Normal-approximation intervals:** they break down near 0 or 1 and at small n.
- **McNemar's test** (used in M2) gives a p-value for one paired label metric but no interval.
- **Bootstrap:** works for any metric, macro-F1 included, and keeps pairing and clustering in one procedure.

**Example (v3.1 dev run):**
- **B − A successful-investigation accuracy:** +0.27, 95% CI [+0.06, +0.58]. The interval excludes 0.
- **C − B:** −0.07, [−0.25, 0.0], so no advantage for the agent is visible.
- **Width:** the intervals are wide because there are only 12 clusters.

**Self-check:** why would resampling injected and clean cases independently make the C − B interval too narrow?

