# M2 step 8: development-scale extraction comparison

**Status:** complete (2026-12-15). rules-v2 was frozen at `df0e9a3` and run once (§8). Luna Pipeline B was run once with user authorisation (calculated cost $0.019178). **That authorised run is consumed**; no further paid run is authorised, and `m2-08-luna-dev.toml` is kept unchanged as the historical configuration. The paired comparison is in §9 and `evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/`.

## 1. Research question

> Does multimodal LLM extraction provide measurable value over traditional text extraction and OCR-based rules when invoice layouts and document quality vary?

**Development-stage evidence (EVALUATION §11):**
- point estimates with paired counts on 50 synthetic invoices;
- not a reported benchmark;
- no claim about real-world documents.

## 2. Systems (both frozen before the development set is evaluated)

| System | Config | What it is |
|---|---|---|
| **Rules + OCR** (`rules-ocr-baseline`, `rules-v2`) | `m2-08-rules-dev.toml` | The PDF text layer when any page has one, otherwise Tesseract 5 OCR with line reconstruction from word boxes. Then label and row rules written for T1–T4 (`extraction/rules_v2.py`, ADR-0005). Free and local. |
| **Multimodal LLM** (`gpt-6-luna`, Pipeline B) | `m2-08-luna-dev.toml` = `extraction-default.toml` settings | The provisional default from step 7: the PDF goes to the Responses API, money is copied as printed, and `ledgerlens.extraction.amounts` normalises it. Effort `none`, detail `high`, 4,000 output tokens. Unchanged since step 7, so nothing is tuned here. |

- **rules-v1** (the prototype baseline: text layer only, T1/T2 rules) stays unchanged, so that earlier results reproduce. It is **not** part of this comparison.
- **The baseline is not weakened on purpose:**
  - it gets OCR;
  - its lexicon covers all four development templates;
  - its author knew the generator's templates, which favours the baseline.

  Its known limits are listed in its module docstring.

## 3. Data

**Datasets:** `tuning-extraction-v1` (16 invoices, seed 20261216) and `dev-extraction-v1` (50, seed 20261215). Both datasheets live in `evaluations/datasets/synthetic-invoices/`.

**Development design:**
- **Templates:** T1 13, T2 13, T3 12, T4 12.
- **Amount format:** independent of the template (T1 7 Indian / 6 Western; T2 6/7; T3 6/6; T4 6/6), giving 25/25.
- **Quality:** 30 digital, 10 clean scans and 10 moderately degraded scans, spread over every (template, format) cell.
- **Scans** are seeded, image-only PDFs with no text layer.

## 4. Procedure and discipline

1. **Tune (free):** run `m2-08-rules-tuning.toml`. Adjust the rules and OCR settings (page segmentation mode, line-reconstruction thresholds, OCR character fixes) while looking at **tuning** results only.
2. **Freeze:**
   - commit the rules;
   - record `rules_sha256` (in every rules-v2 run manifest) and the commit here;
   - push for review.
3. **Evaluate rules + OCR on development (free):** run `m2-08-rules-dev.toml` once. Its manifest's `rules_sha256` must equal the frozen value (§4.1).
4. **Evaluate Luna on development (paid, only after approval):** run `m2-08-luna-dev.toml` once, with `--allow-live` and a $0.20 cap. The conservative upper bound is $0.1435; the expected actual cost is about $0.015–0.025.
5. **Compare (offline):**

   ```
   uv run python -m ledgerlens.evaluation.compare <rules run> <luna run> --dataset ../evaluations/datasets/synthetic-invoices/dev-extraction-v1 --labels rules-ocr luna-b --extraction --out <results dir>
   ```

**After step 3,** neither approach is changed in response to development failures before the comparison is complete. A later change creates a new version and a new run, and the development result of the frozen version stays reported.

**Both systems see exactly the same 50 document files,** and nothing else: no file names, ids, templates, formats or quality labels.

### 4.1 Tuning record (tuning set only)

**First real-OCR run (before tuning).** GPT ran Tesseract 5.5.0 on two tuning scans, and this run used Tesseract 5.5.3 on all eight. Every scan failed the schema, while every digital document was exact. The cause was the parsing, not OCR: in the rebuilt text a label is separated from its value by a column gap (a tab), and the rules expected both in one segment.

**Changes made, each from tuning documents only:**

| Change | Seen on |
|---|---|
| A segment that is exactly a known label is joined with the following segment. That segment must not itself be a label, and for a money label it must look like an amount. This also handles T4's two label/value pairs per row | all 8 scans |
| OCR-only item-code repair (O → 0 and I/l → 1 in the digit part of a `LETTERS-DIGITS` code) | `TNR-O7`, tuning doc-0001 |
| OCR-only row cleaning: table-border debris removed (`667,531.26}`, `3. \|`) and a misread leading row number dropped (`A` for `4`) | doc-0014 and doc-0011 |

The OCR repairs never apply to a text layer.

**Unchanged:** Tesseract settings (`--psm 3`, 300 dpi), line-reconstruction thresholds, labels and row patterns.

**Result on the tuning set** (run `20261214T184710Z-m2-08-rules-tuning`, not committed; `runs/` is git-ignored):
- 15 of 16 documents are exact;
- header F1 1.0, and the total is correct on all 16;
- strict lines: 62 TP, 1 FP, 1 FN;
- both leakage checks passed, including the perturbation check: repeated extraction produced identical structured predictions under ground-truth perturbation (it compares predictions, not the intermediate OCR text).

**The one remaining error is genuine OCR:** on a degraded T1 scan (doc-0014), Tesseract reads a line tax `1,192.50` as `4,192.50`. The arithmetic validation reports that document `invalid`, so the error is caught rather than silent. It is not "repaired": rules may not change values to satisfy the arithmetic.

**Frozen (GPT-approved, 2026-12-15):**
- commit `df0e9a3df16bd2cfa283d9da9466d73ec8c894cb`;
- `rules_sha256 = 8f63407286c63f59285c7cc42aa8b92292eb89edc10661cf3c900048b15f3157`, covering `rules_v2.py`, `rules_baseline.py` and `ocr.py`.

Before the development run, the fingerprint was recomputed at the clean HEAD and matched; the run manifest records the same value. rules-v2 is not changed for this comparison, and its development failures are reported, not fixed (§8).

### 4.2 Limitation: OCR-specific repair heuristics

The three OCR-only repairs of §4.1 encode conventions of the four synthetic templates:
- `LETTERS-DIGITS` codes with digits only after the hyphen (`TNR-O7` becomes `TNR-07`);
- a leading single character, or a number of one to three digits, being a row number that can be dropped;
- `|{}[]` at token ends being table-border debris.

They are reasonable for T1–T4. On unfamiliar invoices, they could corrupt legitimate product codes or descriptions: a code whose digit part really contains `O` or `I`, a description that starts with a single letter, or text with real brackets. The development set cannot measure this, because it uses the same templates; there, no repair was seen to corrupt a value (item codes 166/166 among aligned lines; 166/176 of all expected lines). **It is to be measured on unseen templates** (the Codex-authored held-out split), not by further tuning on the tuning set.

## 5. Measurements

These come from `compare --extraction`, which re-scores every run with the primary scorer and refuses a run whose re-score does not reproduce its `metrics.json`.

**Primary and secondary metrics (EVALUATION §5)**, unchanged definitions:
- header tuple P/R/F1 and strict line P/R/F1;
- document exact match and total exact match;
- schema failure rate and validation outcomes;
- per-field F1 and accuracy;
- unsupported optional-field predictions and full-transcription match.

**Monetary accuracy:** each printed gold money value counts once (594 in the development set). It is correct only if it is equal on the scorer-aligned line, and a schema failure gets none right. This end-to-end figure is the primary one. **Conditional monetary accuracy** (secondary, added 2026-12-15 after GPT's review of the rules result, before the Luna run) counts the same values over schema-valid documents only; it shows how accurate a system is when it does produce an invoice.

**Arithmetic validation:**
- the predicted outcome against the generator's expected outcome;
- **silent corruption:** documents with a wrong money value whose prediction still validates as `valid`.

**Paired comparison** (same documents): both correct, only A, only B and neither, for document exact match, total match and money values.
- An exact two-sided McNemar p-value is reported for **document exact match and total match only**, where the paired units are documents.
- Money values get **counts only**. The values within one invoice are correlated (one failed OCR page loses all of them), so a test treating 594 values as independent would overstate the evidence.
- The p-values are descriptive: no multiplicity correction, and this is development data.

**Integrity checks** (`compare`, before anything is written):
- a duplicate, missing or unexpected document id in a run's predictions or scores is refused;
- every document is re-scored, and must equal its saved `scores.jsonl` row and, aggregated, `metrics.json`;
- template, quality and format come from the hash-verified ground truth, and a disagreeing manifest entry is refused.

**Breakdowns** by template, quality and amount format (all descriptive, see §6), with every denominator shown.

**Operations:**
- latency P50/P95 overall and per group (rules latency includes OCR);
- API cost per document;
- provider errors;
- representative errors.

**Failed documents are never excluded.** A provider error or OCR failure is scored as a schema failure, so it counts as wrong in every metric.

## 6. Interpretation limits

- **Quality groups contain different invoices.** A difference between digital and scanned groups is descriptive. It is not the isolated causal effect of degradation; that would need the same invoices in each quality.
- **Small groups:** 10 scans of each kind, 12–13 per template and 6–7 per cell. A one-document difference is 8–10 percentage points in a group.
- **Synthetic data:** the templates, the rules and the generator share an author. Held-out data is authored independently (EVALUATION §4), and FATURA is the external check.
- **Arithmetic validation covers amounts only.** A wrong date, code or name passes validation if the sums still add up. Luna's day/month swap on the ambiguous `03/05/2026` (doc-0004) validated `valid`. The existing Pipeline B prompt asks for ISO dates but gives no rule for dates that read either way. Neither limitation is changed in this step; a prompt or date-plausibility change would be a new, separately evaluated version.
- **One LLM configuration and one OCR engine.** One Luna run only: step 7 measured run-to-run variability, with 1 error in 2,718 values.

## 7. Cost

- **Rules + OCR:** free.
- **Luna Pipeline B on development:**

  | Measure | Tokens | Amount |
  |---|---|---|
  | Upper bound | 435,358 input + 200,000 output | $0.1435 |
  | Expected actual | | about $0.015–0.025 |
  | Proposed cap | | $0.20 |

  The expected figure comes from step 7's measured Luna Pipeline B rate: run `luna-r1-b1`, 12 documents, $0.003297, which is $0.000275 per document, or $0.014 for 50. Scans carry no text layer, so their input is mostly image tokens, and their pages are larger when rotated; that may move the figure either way.

**Not authorised yet.**

## 8. Result: rules + OCR on development (one run, 2026-12-15)

Full record, artifacts and failure analysis: `evaluations/results/2026-12-15-m2-08-rules-dev/`. This is one arm; the comparison is in §9.

| Metric | Value |
|---|---|
| Document exact match | 45/50 (digital 30/30, clean scan 7/10, degraded scan 8/10) |
| Monetary accuracy (primary, end to end) | 554/594 |
| Monetary accuracy, schema-valid documents (secondary) | 554/558 |
| Total correct | 47/50 |
| Header F1 / strict line F1 | 0.968 / 0.959 |
| Schema failures | 3 |
| Silent corruption | 0 of 5 documents with a money error |
| Latency P50 / P95 | 0.019 s / 2.834 s |

**All five failures are OCR misreads on scans**, and none is silent:
- a space or lost comma inside Indian digit grouping (3 documents: two schema failures and one merged row flagged `invalid`);
- `1` read as `4` (1 document, flagged `invalid`);
- an impossible date (1 document, a schema failure).

Full-transcription match is 21/50, mainly because rules-v2 has no rule for the optional `notes` field.

## 9. Result: paired comparison on development (2026-12-15)

Full record, per-document changes and artifacts: `evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/`. Luna was one paid run: 109,706 input + 16,398 output tokens (API-reported usage). The **calculated** cost is $0.019178, the sum of per-request costs each rounded half up to $0.000001; unrounded tokens × price is $0.0191696. This is against a $0.1435 upper bound and a $0.20 cap. The actual provider billing was not observed.

| | rules-ocr | luna-b |
|---|---|---|
| Document exact match | 45/50 | 49/50 |
| Digital / scanned exact | 30/30 / 15/20 | 29/30 / 20/20 |
| Monetary accuracy (primary) | 554/594 | 594/594 |
| Monetary accuracy, schema-valid (secondary) | 554/558 | 594/594 |
| Full transcription (secondary) | 21/50 | 46/50 |
| Full transcription, digital / scanned (secondary) | 16/30 / 5/20 | 28/30 / 18/20 |
| Silent primary exact-match errors (secondary) | 0 | 1 (doc-0004) |
| Validated (`valid`) with any transcription difference (secondary) | 23/43 | 4/48 |
| Unsupported line-tax predictions (secondary) | 0/83 | 3/84 |
| Schema failures | 3 | 0 |
| Silent corruption (money) | 0 | 0 |
| Latency P50 / P95 | 0.019 s / 2.834 s | 4.611 s / 8.070 s |

**Pre-specified exact McNemar tests:**
- document exact match: 1 vs 5 discordant, **p = 0.219**;
- total match: 0 vs 3 discordant, **p = 0.250**.

Neither is significant at 0.05. The direction favours Luna, but 50 invoices do not establish a difference.

**Reading:**
- Luna fixed all five baseline failures. All were OCR misreads on scans, four of them in Indian digit grouping.
- Luna regressed on one digital document. It swapped day and month in an ambiguous `03/05/2026` date, and the document still validated. That is a **silent field error** outside the money arithmetic, which the money-only silent-corruption metric does not count.
- On digital PDFs, the free text-layer rules were at least as accurate and about 350× faster. Luna's primary-metric advantage on this set is confined to scans, where it had 20/20 primary exact matches. It was not error-free there: full transcription on scans is 18/20, because of two unsupported line-tax values.
- The definitions of the secondary diagnostics are in `compare.py` and the results README. They were added after the results, as reporting only, and they change no primary metric.

This motivates, but does not yet justify, routing by document type. Hybrid routing is **not** implemented, and it would need its own pre-registered evaluation on held-out data.
