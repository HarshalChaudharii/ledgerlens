# 04 · Controlled experiments on LLM extraction

These notes cover M2 step 7, the amount-formatting experiment (`docs/experiments/M2-07-AMOUNT-FORMATTING.md`).

**Status:** the design and code are **Implemented**. The **pilot** (Phase 2, one round per condition, 2026-12-14) is **Measured**: `evaluations/results/2026-12-14-m2-07-amount-format-pilot/`. Its results are exploratory development-data observations, not benchmark claims. The repeats phase has not run, so consistency (§9–10) is not yet measured.

The compact outline per concept is: what it is → why → LedgerLens example → where it is implemented → limitations → interview question → self-check.

---

## 1. Controlled experiments

**Status:** Implemented (design + runner); not yet measured.

- **What:** you change one thing on purpose, hold everything else fixed, and measure the effect. Any difference is then attributable to the change, not to something that varied along with it.
- **Why:** in the prototype, mini's amount errors could be due to the number format, the template, the layout, or the model rewriting amounts. All of these changed together, so the prototype cannot tell which one mattered.
- **LedgerLens example:** the same 12 invoices are rendered three times, and only the money strings differ. A check proves it: the PDF text, with the known amounts masked, is identical across variants.
- **Where:**
  - `synthetic/amount_variants.py` (`verify_variants`);
  - `evaluation/series.py`.
- **Limitations:**
  - Control is only as good as the list of what you held fixed: for example, the models also receive the PDF's extracted text, and that cannot be removed.
  - Synthetic control is cleaner than reality.
- **Interview question:** *"How do you know a prompt change, and not something else, improved accuracy?"*
- **Self-check:** name three things held fixed across the variants and how each is verified.

## 2. Independent, dependent and controlled variables

**Status:** Implemented.

| Kind | Meaning | In this experiment |
|---|---|---|
| **Independent** | what you vary | amount format (Indian, Western, ungrouped), pipeline (A, B) and model |
| **Dependent** | what you measure | monetary accuracy, raw transcription match, consistency, cost |
| **Controlled** | what you hold fixed | invoice content, template, layout, fonts, model settings, code commit |

- **Why:** writing all three down forces you to notice uncontrolled ones, such as the difference in prompt length between A and B. That is recorded as an unavoidable difference.
- **Where:** design doc §5–6; the manifest records every configuration value.
- **Interview question:** *"In your extraction experiment, what were the independent and dependent variables?"*
- **Self-check:** which controlled variable differs between pipelines, and why is it acceptable?

## 3. Hypothesis-driven error analysis

**Status:** Implemented (hypotheses fixed before data).

- **What:** you state what you expect, and how you will measure it, **before** seeing results.
- **Why:** after the fact, any pattern can be "explained". Fixing H1–H5 in advance, with a descriptive criterion (direction of the pp difference plus the per-invoice majority), keeps the analysis honest.
- **LedgerLens example:** H1 says grouped amounts produce more errors than ungrouped ones. It is measured by the paired *Indian vs ungrouped* and *Western vs ungrouped* comparisons.
- **Where:** design doc §3, committed before any live call.
- **Limitations:** pre-registration constrains the interpretation, not the truth. The predictions can simply turn out wrong, and that is a valid result.
- **Interview question:** *"How did you avoid p-hacking or story-telling in your error analysis?"*

## 4. Factorial design

**Status:** Implemented.

- **What:** every level of one factor is crossed with every level of another. Here 2 pipelines × 3 formats give 6 conditions.
- **Why:** it shows whether the factors interact. For example, Pipeline B might help only for Indian grouping. One-factor-at-a-time designs miss that.
- **Where:** `evaluation/series.py` (`plan`: every round contains all six conditions).
- **Limitations:** the number of conditions multiplies with each factor, and so does the cost. That is why only one Luna repeat was planned.
- **Self-check:** why is "A vs B within each format" more informative than one A-vs-B comparison pooled over formats?

## 5. Paired evaluation

**Status:** Implemented.

- **What:** each condition is compared on the **same items**, value by value: the same invoice and field in Indian and in ungrouped form.
- **Why:** invoice difficulty varies a lot. Pairing removes that variation from the comparison, so a small dataset says more.
- **LedgerLens example:**
  - Each comparison reports these categories: both correct, both wrong, first wrong / second right, first right / second wrong, and missing.
  - It also reports the pp difference and the per-invoice signs.
  - Fields are identified by a gold-anchored id (`lines[2:WIRE-11].unit_price`), never by the position a model returned them in.
- **Where:** `evaluation/amount_analysis.py` (`paired_rows`, `summarise_pairs`).
- **Interview question:** *"Why report discordant pairs, not just two accuracies?"* The two accuracies can be equal while different items fail.

## 6. Deterministic post-processing

**Status:** Implemented.

- **What:** the model only copies; code does the transformation.
- **Why:**
  - Rewriting `1,15,967.18` to `115967.18` is a string operation with one right answer. Code does it identically every time, can be tested exhaustively, and never invents digits.
  - It is the project rule: money is deterministic code.
- **LedgerLens example:**
  - `normalise_amount` validates the grouping *before* removing commas, so `1,2345.00` is rejected rather than "repaired".
  - It accepts only ASCII digits, and it is independent of the caller's Decimal context.
- **Where:** `extraction/amounts.py`; `tests/extraction/test_amounts.py`.
- **Limitations:** a strict normaliser rejects some valid-but-unusual forms. Rejections count as failures end to end, so strictness has a measurable cost.
- **Self-check:** why must `1.15` stay `1.15`?

## 7. Limits of LLM numerical extraction

**Status:** Measured over 3 rounds (exploratory).

- **Pilot observation:**
  - Asked to *normalise* amounts itself, gpt-5.4-mini got 28.5% of Indian-grouped and 70.9% of Western-grouped values right, but 100% of ungrouped values.
  - Asked to *copy* them as printed, it copied 906/906 exactly.
  - **Prefix preservation:** in 137 errors, the returned integer part equals the digits before the first comma (`1,969.62` → `1.97`). Only 104 of those 137 are a plain truncation or rounding of the rest. In the other 33, the decimals came from somewhere unknown (`3,328.62` → `3.25`).
    - The lesson is to describe the observed pattern and not claim a mechanism the data cannot show.
  - **Document context:** 103 values print identically in the Indian and Western variants. Mini got 36 of them right inside Indian invoices and 66 inside Western ones, and 30 values were right only in the Western invoice. The rest of the page may influence each value. That is a hypothesis.
  - **A suggestive clue that does not hold up:** on doc-0006, every line price and net came back as `1.5`, and its first line is `Copper wire, 1.5 sq mm`. But four other invoices carry the same description without that failure, so the mechanism is unknown.
  - gpt-6-luna was 100% everywhere.
- **Over three rounds:**
  - Mini A averaged 34.0% (Indian) and 68.7% (Western), while copying stayed at 100%.
  - The identical-string gap kept its direction but shrank, from 29.1 to 19.4 to 7.8 pp.
  - Luna's only error, in 2,718 values, had the same prefix-preserving shape.
- **The lesson:** the hard step was the conversion, not the reading. That is a case for doing deterministic transformations in code. *(Interpretation: the experiment cannot split B's gain between its prompt, schema and post-processing.)*

- **What:** an LLM handles numbers as tokens, not as quantities. Long digit strings and separators are split into tokens in irregular ways. A model can therefore drop or move a digit group, swap grouping conventions, or "fix" an amount.
- **LedgerLens evidence so far:** the prototype run had 40 wrong amounts from mini. Their cause is exactly what this experiment tests; it has not been established yet.
- **Interview question:** *"Why might a model that reads text perfectly still get amounts wrong?"*
- **Also worth knowing:** a perfect score in one round is not evidence that it stays perfect. Only repeated runs measure that (concepts 9 and 10).

## 8. Raw vs semantic correctness

**Status:** Implemented; measured on the pilot. Both models in Pipeline B scored 100% raw-exact (906/906), including the `Rs. ` prefixes.

- **What:**
  - *Raw* correctness: the exact printed string was copied.
  - *Semantic* correctness: the value is right.
- **Why:** they fail differently. A model may copy `Rs. 1,000.00` as `1,000.00`. That is raw-different, semantically right, and harmless after normalisation.
- **LedgerLens example:**
  - `raw_status` takes the values `exact`, `number_exact` (equal once an INR prefix is ignored), `mismatch`, `missing` or `unavailable`.
  - Pipeline A is never scored on raw transcription.
- **Where:** `amount_analysis._raw_status`.

## 9. Inference variability

**Status:** Implemented; measured (3 rounds per condition, both models).

- **What:** the same request can give different outputs. Sampling, server-side batching and model updates behind an alias all contribute, even with reasoning effort "none".
- **Why it matters:** one run is one sample. A difference between conditions smaller than the run-to-run variation is not a finding.
- **Where:** 3 rounds per condition for both models (Luna's were raised from 1 to 3 before Phase 3); `amount_analysis.consistency`. The manifest records the served model, to detect alias changes.
- **Measured:**
  - Mini A's accuracy moved between rounds: Indian 28.5%, 35.8% and 37.7%; Western 70.9%, 70.9% and 64.2%.
  - Every condition that was perfect in round 1 for Mini (B and ungrouped) stayed perfect.
  - Luna made its first and only error in round 3 (Pipeline A, Indian). One round would have called Luna "error-free".
- **A practical lesson:** a long paid run can be interrupted, here by the agent session ending.
  - **What was lost:** the harness then wrote predictions only at run end, so the interrupted run's 5 completed answers were lost.
  - **What was kept:** its spending. The ledger recorded it, and the call that was in flight stayed charged at its estimate.
  - **The fix:** every finished call is now journaled to disk before its cost is settled (concept 16).

## 10. Consistency vs accuracy

**Status:** Implemented; measured.

- **What:**
  - *Consistency:* the same answer each time.
  - *Accuracy:* the right answer.
- **Why it matters:** a model can be consistently wrong, which is the same wrong value every round. That calls for a different fix than one that is inconsistent.
- **LedgerLens example:** each value is categorised as identical and correct, identical and wrong, varies, or missing. Per-round accuracy is reported with its mean, minimum and maximum.
- **Measured (Mini A, Indian):**
  - 77 of 151 values were wrong in all three rounds, but only 17 came back with the same wrong *amount* each time. Comparing exact strings gives 12 (concept 15).
  - So the model was consistently *wrong* but not consistently wrong *in the same way*.
  - Where Mini was accurate, it was also perfectly consistent.
- **Self-check:** which category suggests a systematic input problem rather than randomness?

## 11. Development vs held-out data

**Status:** Implemented for this experiment (development only); the held-out split is planned.

- **What:**
  - *Development data* is for investigating and choosing designs.
  - *Held-out data* is touched only to report final numbers.
- **Why:** choosing a pipeline on the same data you report on overstates the result.
- **LedgerLens example:** this experiment uses `dev-amount-format-v1`, which has a new seed and is labelled `development`. If Pipeline B is adopted, its benefit must be confirmed later on held-out data (EVALUATION §3).

## 12. Confounding

**Status:** Implemented (the design removes the prototype's confound).

- **What:** a confound is a third variable that changes along with the one you study, so its effect is mistaken for the effect you are studying.
- **LedgerLens example:**
  - In the prototype, the number format was tied to the template (T1 Indian, T2 Western). Any format effect was therefore also a template, layout and label effect.
  - Now every format is printed on both templates, and templates are shuffled so that ids reveal nothing.
- **Remaining confound, recorded:** B's effect combines its prompt, its schema and Python post-processing. It cannot be split further without more conditions.

## 13. Cost–quality trade-offs

**Status:** Implemented; measured over 3 rounds.

| | Cost per invoice | Spent (216 scored calls) | Accuracy |
|---|---|---|---|
| gpt-5.4-mini | about $0.0022 | $0.477 | 100% in Pipeline B; 34.0% (Indian) and 68.7% (Western) in A |
| gpt-6-luna | about $0.00027 | $0.058 | 100% in B; 1 error in 1,359 A values |

The cheaper model was also the more accurate one here. With Pipeline B, both were perfect, so on this data the price difference (about 8×) decides.

For Mini A Indian, the cost per primary-exact document is *undefined* (0 exact documents).

- **What:** report what quality costs: cost per invoice, per primary-exact document and per fully transcribed document. The last two are undefined when there are zero such documents, rather than infinite or zero.
- **Budget engineering:**
  - Upper-bound estimates gate each run.
  - A series ledger checks *confirmed + unconfirmed + next estimate ≤ limit* before every call, survives restarts and never repeats a call.
  - It is not a provider-side ceiling.
- **Where:** `evaluation/series_budget.py`; `amount_analysis.cost_quality`.

## 14. Sample size and pseudoreplication

**Status:** Implemented (the analysis rules); applies to every result.

- **What:** *pseudoreplication* is treating non-independent measurements as independent.
- **LedgerLens example:**
  - There are 151 money values, but they come from **12 invoices**. Values of one invoice share a layout and difficulty.
  - The three rounds repeat the same 12 invoices.
  - Pooled counts are therefore shown together with per-invoice signs, and no p-values or confidence intervals are claimed.
- **Interview question:** *"You had 151 values per condition; why not run a significance test?"* Because the independent units number 12. A test on 151 would greatly overstate certainty.
- **Self-check:** what is the unit of independence in this experiment, and what would make a later study confirmatory?

## 15. Numerical vs lexical equality

**Status:** Implemented (after GPT's review of the final results).

- **What:**
  - *Numerical* equality asks whether two values are the same number. `Decimal("7.0") == Decimal("7.00")` is true.
  - *Lexical* equality asks whether two strings are the same: `"7.0" != "7.00"`.
- **Why it matters:** a measurement must use the equality that matches its question.
  - "Did the model return the same *amount*?" is numerical. That is the financially meaningful question.
  - "Did it return the same *output*?" is lexical. That is what matters for reproducing an output exactly.
- **What happened:**
  - The first consistency analysis compared strings.
  - On one value, Mini A returned `7.00`, `7.0` and `7.00`. That was counted as *varying*, though it was the same wrong amount three times.
  - Numerically, Mini A Indian has 17 values *identical and wrong*, not 12, and Western has 1, not 0. The conclusion (Mini A is inconsistent) held, but a specific claim ("no Western wrong value repeated") was wrong.
- **Where:** `amount_analysis.amount` and `consistency`, which reports both, and `repeated_values`, which groups numerically and lists the strings seen.
- **Self-check:** accuracy scoring already compared amounts as `Decimal`. Why did that not protect the consistency analysis?

## 16. Experimental artefact integrity

**Status:** Implemented.

- **What:** an analysis should refuse records that contradict each other rather than silently pick one.
- **What happened:**
  - Predictions were loaded into a dictionary keyed by invoice id, so a duplicate record silently replaced the first.
  - GPT showed that one inserted duplicate turned Luna's 150/151 into 151/151, while the stored document metrics still said 11/12.
- **The checks now made before analysis** (`amount_analysis.check_run`):
  - every planned invoice appears exactly once;
  - the count matches the manifest;
  - the order matches the recorded order;
  - the run's identity (condition, model, round, prompt) matches the plan;
  - the primary metrics are recomputed from the predictions and must equal `metrics.json`.
- **Crash persistence** (`predictions.partial.jsonl`):
  - Each finished paid call is written to disk before its cost is settled.
  - An interrupted run keeps its responses for inspection, and the series ledger is reconciled against them in both directions.
  - It is never scored and never retried automatically.
- **Extended after GPT's PR #1 review:** consistency must hold *between* records, not only within each file.
  - A dataset fingerprint over (path, hash) pairs did not bind a file to its **id**. Swapping two PDFs *together with their hashes* kept every pair valid, yet scored each prediction against the wrong invoice's answers. A repeated entry collapsed silently when the hashes were put in a dictionary.
  - The comparison accepted a request hash, a token count or a manifest cost that no longer agreed with the rest of the run.
  - **The checks now made:**
    - `load_dataset` checks that the ids are unique, that each id has its own canonical file paths, and that the entries reproduce the fingerprint.
    - `compare` recomputes request hashes and reconciles the order, counts, tokens and cost.
  - **The limit to state honestly:** these checks detect *inconsistency*. They cannot detect a coordinated rewrite of every record, or prove what a provider billed.
- **Self-check:** why write the journal *before* settling the ledger, and not after?

## 17. Provenance and what it can prove

**Status:** Recorded for the M2 step 7 runs.

- **What:** provenance (commit, dirty flag, request hashes, served model) supports a claim about what ran. It proves only as much as it records.
- **LedgerLens example:**
  - 21 runs record `git_dirty: true`, because analysis code was edited while they ran.
  - **What the evidence supports:**
    - the 432 saved request hashes match the committed request code;
    - the metrics reproduce exactly;
    - the series process does not import the edited file.
  - **What it cannot prove:** that every executed source file matched the commit. A dirty flag says *something* differed, not what or when.
- **The rule that follows:** never edit the working tree while paid runs execute. Commit first, so the flag stays clean and the claim stays simple.
- **Interview question:** *"How do you know your results came from the code you say they did?"*

## 18. Tuning, freezing and adaptive overfitting

**Status:** Implemented and applied for M2 step 8. Rules-v2 was frozen at `df0e9a3` and evaluated once on development (2026-12-15). Its failures are reported, not fixed.

- **What:** every time you look at results and change the system, you fit it a little to that data. A separate **tuning** set absorbs that fitting. The system is then **frozen** and evaluated once on development data it was not adjusted on.
- **Why:**
  - A rules baseline tuned on the evaluation documents would look better than it is.
  - An LLM prompt tuned the same way would too.
  - Either way, the comparison would measure the tuning, not the approach.
- **LedgerLens example:**
  - `tuning-extraction-v1` (16 invoices, its own seed) is where the rules-v2 lexicon and OCR settings may change.
  - `dev-extraction-v1` (50) is evaluated only after the freeze.
  - The freeze is evidenced by a commit and by `rules_sha256`, a hash of the rules and OCR source that every run manifest records.
  - Luna Pipeline B was already fixed by step 7, so it is not tuned again.
- **Limit:** the freeze is process discipline, not enforcement. Its record makes a later change visible; it does not prevent one.
- **Self-check:** why does a frozen *development* result still not replace a held-out result?

## 19. Paired binary outcomes and the exact McNemar test

**Status:** Implemented (`compare.mcnemar_p`).

- **What:** when two systems are scored on the same documents, the informative cases are the **discordant** ones: A right and B wrong, or B right and A wrong. McNemar's test asks whether those two counts differ more than chance would allow. The exact version treats the discordant pairs as fair coin flips: a binomial with p = 0.5.
- **Why:** comparing two overall rates ignores the pairing. Two systems that are both right on the same 40 documents carry no evidence of a difference, however large the sample.
- **LedgerLens example:** `compare --extraction` reports both, only A, only B and neither, for document exact match, total match and money values. The exact two-sided p-value is given for the two document-level outcomes only. It is computed with `math.comb`, so no statistics library is needed.
- **Limits:**
  - Money values within one invoice are not independent (pseudoreplication, §14): one failed OCR page makes all 15 of an invoice's values wrong together. So they get counts only, and no p-value. A first version pooled them into one test; GPT's review removed it.
  - Many breakdowns mean many tests, and no multiplicity correction is applied at development stage.
- **Self-check:** with 0 vs 5 discordant documents, the exact p is 2 × (1/2)⁵ = 0.0625. Why is that not significant at 0.05, even though one system never loses?

## 20. Descriptive breakdowns vs causal effects

**Status:** Implemented (breakdowns by template, quality and amount format).

- **What:** a breakdown shows how results differ **between groups**. It shows a causal effect only if the groups differ in nothing else.
- **LedgerLens example:**
  - The 10 degraded scans and the 30 digital PDFs are **different invoices**, with different line counts, amounts and templates in different proportions.
  - A lower score on scans is consistent with degradation hurting, but it does not isolate it.
  - Isolating it needs the same invoices in every quality, as step 7 did for amount formats.
- **The rule that follows:** report every group with its denominator, call it descriptive, and make no causal claim.
- **Interview question:** *"Your OCR baseline scores 30 points lower on scans. Is that the effect of scanning?"*

## 21. Heuristics that the development set cannot validate

**Status:** Recorded (M2 step 8). It will be measured on the held-out split.

- **What:** a repair rule learnt from examples (for instance, "an `O` in a code's digits is a misread `0`") encodes an assumption about the documents. A test set drawn from the same distribution as the examples **cannot falsify** that assumption. It only shows that the assumption holds where it was already true.
- **LedgerLens example:**
  - rules-v2 has three OCR-only repairs: item-code O→0 and I/l→1, dropping a leading single character as a row number, and stripping `|{}[]`.
  - On development, item codes are 166/166 correct among aligned lines (166/176 of all expected lines). But development uses the same four templates, whose codes follow the convention.
  - On an unfamiliar invoice, a real code like `MODEL-IO5` or a description starting with `A` could be silently changed.
- **What to do instead:**
  - document the assumption next to the result;
  - measure it on data the rule's author did not shape (unseen templates);
  - prefer repairs whose failure is detectable. A changed amount breaks the arithmetic validation, so it is caught; a changed code or description breaks nothing, so it is not.
- **Related outcome:** on development, every OCR error either failed the schema or broke the arithmetic, so silent corruption was 0 of 5. That is a property of money fields with an arithmetic check, not of text fields.
- **Self-check:** why is "0 corrupted item codes on development" weak evidence that the code repair is safe?

## 22. Conditional vs end-to-end accuracy, and errors validation cannot see

**Status:** Measured (M2 step 8 comparison).

- **End-to-end accuracy** counts every printed value: a document the system refuses (schema failure) gets none right. **Conditional accuracy** counts only the documents the system accepted.
  - rules-ocr was 554/594 end to end but 554/558 conditional. When it produces an invoice, its money values are almost always right; its weakness is refusing scans.
  - Report both, and keep the end-to-end figure primary: a refusal still costs a human review.
- **Silent errors outside the arithmetic:**
  - Arithmetic validation catches a wrong amount, because the sums stop adding up.
  - It cannot catch a wrong date, code or name. Luna returned `03/05/2026` as 5 March instead of 3 May, and the invoice still validated.
  - A "silent corruption" metric defined on money alone would report 0 here. So a separate secondary diagnostic, **silent primary exact-match errors**, counts schema-valid documents that miss the primary exact match yet validate `valid`: rules 0, Luna 1.
- **Define the denominator with the metric.**
  - "4 validated documents with a transcription difference" means little until you say *of what*: of the 48 documents that validated `valid`.
  - Likewise, "3 unsupported line taxes" is out of the 84 aligned lines whose gold prints no line tax.
- **"No errors" depends on the metric.** Luna was 20/20 on scans by primary exact match but 18/20 by full transcription. State which metric a claim is about.
- **Self-check:** why can a system with lower end-to-end accuracy be the safer one to automate?

## 23. Verifying an external dataset before using it

**Status:** Applied (M2 step 9, FATURA v2 mapping).

- **What:** before scoring anything against someone else's annotations, check what they actually contain, against the files *and* the images. Do not rely on the paper's description alone.
- **What FATURA showed:**
  - The paper lists 24 classes. The files use 35 keys, with different names and rate-named tax keys.
  - Three annotation boxes carry the wrong label (a due date under DATE), and three printed subtotals are not annotated at all. So "not annotated" means **unknown**, not **absent**: scoring a prediction of an unannotated field as a false positive would punish a correct extractor.
  - Printed totals do not add up, so a metric built on arithmetic validation does not transfer.
- **Sampling units:** a white and a coloured image of the same invoice are one sample, and invoices from one template share a layout and some fixed text. Key every file by the invoice id, and report per template. Otherwise the effective sample size is overstated (pseudoreplication, §14).
- **Untrusted downloads:** verify the published checksum, never extract blindly (path traversal, symlinks, zip bombs), and keep the data out of Git.
- **Checking a file is not reading it.**
  - Pillow's `Image.verify()` checks a file's structure without decoding it, so a truncated JPEG passes (GPT reproduced this).
  - Only `Image.load()` decodes every pixel.
  - Likewise, "the template has the field" is weaker than "this invoice has every field at once": 2 templates against 400 invoices here.
  - State exactly what a check covers.
- **Self-check:** why is supplier-name accuracy on 6,800 FATURA invoices evidence from only 34 values?

## 24. Hidden environment dependencies in "deterministic" generation

**Status:** Diagnosed and fixed in the generator (ADR-0007). The embedded rendering is verified on Windows and on Linux (GPT).

- **What:** seeded code gives the same output only if *every* input is pinned, and some inputs are not visible in the code. A recorded environment (Python, library versions) is only as complete as what you thought to record.
- **What happened:**
  - The synthetic PDFs use the non-embedded standard font Helvetica. When a scan is rasterised, PDFium substitutes a font from the host: Windows Arial 7.07 here, its own built-in font on GPT's Linux.
  - Same seed, same code and same PDFium build, yet every scan's pixels differed, and the OCR results with them.
- **How it was isolated:** fingerprint each stage (digital PDF → raster → degraded → JPEG → PDF wrap) on both hosts, and find the **first** stage that differs.
  - Every scan diverged first at `raster`, which made font substitution the suspect.
  - Hiding the system fonts from PDFium on Windows then reproduced the Linux bytes exactly, at every stage. That is an intervention, not just a correlation.
  - It also ruled out the JPEG library and the Python version, which differed between the hosts but turned out not to matter.
- **The lesson:** a reproducibility claim needs a second host. Make a generated artefact self-contained (embed the fonts) rather than relying on whatever the host provides.
- **What the fix taught as well:**
  - **Pin what you vendor, byte for byte.** Two copies of "Liberation Sans 2.1.5" (the upstream release and Debian's build) have identical widths but different glyph outlines, so they would give different scans.
  - **Freeze a design's inputs explicitly.** A dataset that took its template list from a shared constant would have silently grown when templates were added.
  - **Catch only the error you mean to retry.** A broad `except ValueError` around a redraw loop turned a font-integrity failure into 1,000 pointless retries and a misleading message.
  - **Separate what every host can verify from what only a reference host can.** Run the reference check explicitly, and report "deselected" as deselected, never as passed.
- **Self-check:** why is "the first differing stage" more informative than "the final hashes differ"?

## 25. Pre-registration and a decision rule fixed in advance

**Status:** Applied (M6 Track 1, `docs/experiments/M6-PREREGISTRATION.md`); not run yet.

- **What:** before seeing the test data, write down exactly how the results will be turned into a decision: the metrics, thresholds, statistics, and what happens to failed or missing runs. Commit it, so any later change is visible as a deviation.
- **Why:** with many metrics and some freedom in how they are computed, you can almost always find a reading that favours the system you hoped would win (the "garden of forking paths"). A fixed rule removes that freedom.
- **LedgerLens example:**
  - C replaces B only if it passes every frozen gate **and** the lower 95% bound of C−B is strictly above 0.
  - Thresholds are compared on unrounded values: 0.79999 rounds to 0.80 but fails a ≥ 0.80 gate.
  - A series with a missing repetition ends `not_decided` rather than being scored on the runs that happened to finish.
- **Interview question:** *"Your agent scored higher; why didn't you adopt it?"* Because the rule set before the test required a positive lower confidence bound, and a higher point estimate is not that.
- **Self-check:** name two choices that, if left open until after the results, could change the conclusion.

## 26. Repeated runs, clustered resampling, and what zero events can show

**Status:** Implemented (`investigation_series`); used only with mocks so far.

- **Repeated runs:** running a nondeterministic model 3 times on the same cases measures its run-to-run variability, but it does **not** triple the sample. The independent units are still the cases (§14).
- **Clustered resampling:** the bootstrap resamples whole clusters: a case with all its repetitions, and an injected case together with its clean twin. B and C are scored on the same draws, so the comparison stays paired.
- **Zero events:** "0 failures in 5 injection pairs" does not mean the rate is 0. The exact one-sided 95% upper bound is 1 − 0.05^(1/n), about 45% for n = 5 (the "rule of three" gives roughly 3/n for larger n). Repeating the same 5 pairs does not shrink it.
- **Interview question:** *"No injection succeeded; is the agent injection-proof?"* No. With 5 pairs the data are consistent with a success rate up to about 45%. The honest claim is the count and the bound.
- **Self-check:** why is the upper bound computed over distinct pairs rather than pairs × repetitions?
