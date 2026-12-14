# M2 step 8: development-scale extraction comparison

**Status:** design and offline implementation complete. The free rules + OCR runs wait for Tesseract to be installed (`docs/OCR-SETUP.md`). The paid Luna run is **not authorised**.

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
3. **Evaluate rules + OCR on development (free):** run `m2-08-rules-dev.toml` once.
4. **Evaluate Luna on development (paid, only after approval):** run `m2-08-luna-dev.toml` once, with `--allow-live` and a $0.20 cap. The conservative upper bound is $0.1435; the expected actual cost is about $0.015–0.025.
5. **Compare (offline):**

   ```
   uv run python -m ledgerlens.evaluation.compare <rules run> <luna run> --dataset ../evaluations/datasets/synthetic-invoices/dev-extraction-v1 --labels rules-ocr luna-b --extraction --out <results dir>
   ```

**After step 3,** neither approach is changed in response to development failures before the comparison is complete. A later change creates a new version and a new run, and the development result of the frozen version stays reported.

**Both systems see exactly the same 50 document files,** and nothing else: no file names, ids, templates, formats or quality labels.

## 5. Measurements

These come from `compare --extraction`, which re-scores every run with the primary scorer and refuses a run whose re-score does not reproduce its `metrics.json`.

**Primary and secondary metrics (EVALUATION §5)**, unchanged definitions:
- header tuple P/R/F1 and strict line P/R/F1;
- document exact match and total exact match;
- schema failure rate and validation outcomes;
- per-field F1 and accuracy;
- unsupported optional-field predictions and full-transcription match.

**Monetary accuracy:** each printed gold money value counts once (594 in the development set). It is correct only if it is equal on the scorer-aligned line, and a schema failure gets none right.

**Arithmetic validation:**
- the predicted outcome against the generator's expected outcome;
- **silent corruption:** documents with a wrong money value whose prediction still validates as `valid`.

**Paired comparison** (same documents): both correct, only A, only B and neither, for document exact match, total match and money values, with an exact two-sided McNemar p-value. The p-values are descriptive: no multiplicity correction, and this is development data.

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
