# m2-09 FATURA v2 field-mapping verification (2026-12-15)

**Stage: M2 step 9, the last M2 acceptance item (ROADMAP: "the FATURA v2 field mapping is verified").** This step maps and verifies the annotations against LedgerLens header fields. **No extraction model was run on FATURA, and no paid call was made.**

## Dataset provenance

| Item | Value |
|---|---|
| Dataset | FATURA (v2 in EVALUATION §3), "FATURA Dataset" |
| Authors | Mahmoud Limam, Marwa Dhiaf, Yousri Kessentini (Digital Research Center of Sfax) |
| Record | Zenodo record 10371464, DOI [10.5281/zenodo.10371464](https://doi.org/10.5281/zenodo.10371464), published 2023-12-13; the only version of concept DOI 10.5281/zenodo.8261507 |
| File | `FATURA2.zip`, 690,717,658 bytes |
| MD5 (published by Zenodo) | `4c9404462f22c5241eb1a290a02eb2a2`: verified |
| SHA-256 (recorded from the first verified download; now also required) | `984e3812b8b7c632e668a2dd92afab5ae44631face24efe53e543910e5fca474` |
| Dataset licence | **CC BY 4.0** (Zenodo record metadata) |
| Paper | arXiv:2311.11856, "FATURA: A Multi-Layout Invoice Image Dataset for Document Analysis and Understanding". The paper itself is CC BY-NC-SA 4.0, a different licence from the dataset's. Only the dataset is used. |
| Downloaded | 2026-12-15, by `python -m ledgerlens.evaluation.fatura download` |
| Stored | `evaluations/datasets/external/fatura-v2/` (git-ignored). **No dataset file is committed.** |

**Attribution (CC BY 4.0):** FATURA Dataset by Mahmoud Limam, Marwa Dhiaf and Yousri Kessentini (Digital Research Center of Sfax), Zenodo, doi:10.5281/zenodo.10371464, licensed CC BY 4.0. This folder contains derived statistics and short quoted label patterns from its annotations.

## Reproduce

From `backend/`:

```
uv run python -m ledgerlens.evaluation.fatura download
uv run python -m ledgerlens.evaluation.fatura_mapping --images --out ../evaluations/results/2026-12-15-m2-09-fatura-mapping
```

**What the download script does:**
- It downloads only from `https://zenodo.org/`, writes to a `.part` file, and renames it only after the size, the published MD5 and the recorded SHA-256 all match.
- An existing archive is reused only if it verifies. One that does not is refused, never overwritten.
- The archive is never extracted. Every member name is checked first (no absolute path, drive, `..`, backslash or symlink), and member sizes, the total size and compression ratios are bounded.

**The verification:**
- It first checks the archive's identity (size, MD5 and SHA-256), refuses to write a report for any other archive, and records the identity in `verification.json`. Test fixtures need an explicit `--unofficial`.
- It reads the annotations in place, over all 10,000 invoices. With `--images`, it **fully decodes every pixel** of all 20,000 images (`Image.load()`, with truncated images not tolerated). It rejects a corrupt or non-JPEG image, a side over 4,096 px, or a white/coloured pair of different sizes.
- It is deterministic: two runs gave byte-identical files.

*The first version (`84350cc`) used `Image.verify()` only, which GPT showed accepts a truncated JPEG. The report was regenerated after the fix, with the same result: all 10,000 pairs decode at 595 × 841.*

| File | sha256 |
|---|---|
| `verification.json` | `bc2c1625347a93483774e51792898a82c0160124fbfe414d0352ced44ad35a53` |
| `verification.md` | `ac01c2495bad153190245021b5e517b4a2b89c8fd047a13178f7a267b84dc813` |

## Archive structure (observed)

```
invoices_dataset_final/
  images/Template{T}_Instance{I}.jpg              10,000  white background, 595 x 841 px (A4 at 72 dpi)
  colored_images/Template{T}_Instance{I}.jpg      10,000  coloured background, same size
  Annotations/Original_Format/Template{T}_Instance{I}.json          10,000  named classes: used
  Annotations/COCO_compatible_format/..._coco_{train,dev,test}.json 10,000  numeric class ids only
  Annotations/layoutlm_HF_format/..._hugg_{train,dev,test}.json     10,000  numeric ner_tags only
  strat1_{train,dev,test}.csv, Strat2_Split.txt   the authors' splits (strategy 2 splits by template)
```

- **Templates and instances:** T = 1..50, I = 0..199, exactly 200 invoices per template.
- **Original_Format:** each class maps to `{bbox, text}`. The bbox is in PDF points with the origin at the bottom left. The text is the field as printed, *including its label and currency* (`TOTAL : 734.33 EUR`).
- **COCO and HuggingFace files:** these have no category-name table in the archive, so their numeric ids cannot be mapped verifiably. They are not used.

## Background variants

- **One invoice, two images.** The white and coloured images of `Template{T}_Instance{I}` share **one** annotation file. The verification shows that every invoice has exactly one annotation, one white and one coloured image, and that each pair fully decodes at the same size (10,000 of 10,000, all 595 × 841).
- **Same content.** The crops viewed (below) show identical content in both.
- **Background colour is per template.** The record states that the colour "varies across templates but not across instances", so the colour identifies the template.
- **Enforced in code.** `fatura_mapping.invoice_index` keys every file by the invoice id `(template, instance)` and refuses an archive where either image or the annotation is missing. The sampling unit is the invoice, so a white and a coloured image can never count as two samples. The template id is preserved for per-template reporting (EVALUATION §3).

## Mapping table: FATURA class → LedgerLens header field

**Field availability** is counted over all 10,000 invoices.

| FATURA class | LedgerLens field | Meaning | Normalisation | Confidence | Availability | Limitations |
|---|---|---|---|---|---|---|
| `NUMBER` | `invoice_number` | invoice identifier | drop the label (`INVOICE #`, `INVOICE ID`, `Invoice number`); keep the token as printed | **high** | 8,800 invoices / 44 templates | absent in templates 1, 4, 13, 28, 37, 50 |
| `DATE` | `invoice_date` | issue date (`DUE_DATE` is separate) | drop `Invoice Date:` / `Date:`; `DD-Mon-YYYY` → ISO 8601 | **high** | 9,800 / 49 (absent in T20) | 2 annotations are mislabelled due dates and are refused by the normaliser (below). Dates are random, and a due date can precede the issue date |
| `SELLER_NAME` | `supplier_name` | issuing company | whitespace collapsed; compared case-folded (EVALUATION §5) | **medium** | 6,800 / 34 | **one value per template** (fixed template text): 200 invoices give one independent value |
| `PO_NUMBER` | `po_ref` | purchase-order number | drop `PO Number :`; digits as printed | **medium** | 1,400 / 7 | only 7 templates; a bare 2-digit number |
| `SUB_TOTAL` | `subtotal` | amount before tax and discount | drop the label and currency (`USD`, `EUR`, `$`); `Decimal`, 2 places | **high** | 6,797 / 34 | 3 invoices print it but have no annotation (below); it does not reconcile with tax and total |
| `TAX` | `tax_total` | the single VAT amount (`TAX:VAT (r%): amount`) | drop the label, rate and currency; `Decimal` | **medium** | 3,800 / 19 | 19 templates only; other templates show tax as `GST(r%)` rows, which are excluded |
| `TOTAL` | `total` | amount after tax and discount | drop `TOTAL :` or `BALANCE DUE :` and the currency; `Decimal` | **medium** | 8,000 / 40 | printed as `BALANCE DUE` in 5 templates (5, 33, 38, 48, 49), where no payment is shown, so it is the total. 1 annotation is a mislabelled `DUE_AMOUNT` and is refused |
| `GSTIN_SELLER` | `supplier_tax_id` | seller's GST number | drop the `GSTIN` label and adjacent punctuation; keep the identifier as printed | **medium** | 1,000 / 5 | one value per template; some print garbled (`O4AROPO98743125`) and must be scored as printed |

Mapped money is always a dot-decimal with 2 places (the excluded `DISCOUNT` sometimes prints 1) and **no thousands separators** (0 of the 19,396 `SUB_TOTAL`, `TOTAL`, `TAX` and `AMOUNT_DUE` texts contain a comma). The currencies are USD, EUR and `$`. There is no INR and no Indian digit grouping.

**LedgerLens fields with no FATURA class:**
- `service_period`;
- `notes`, which is optional (`NOTE` is excluded);
- **all line-item fields:** `TABLE` is a bounding box with no text.

### Excluded classes and why

| Class(es) | Reason |
|---|---|
| `TABLE` | line items: a box only, with no text, so line fields cannot be scored |
| `GST(1%)` … `GST(20%)` (7 rate-named keys) | amounts named by rate. In template 25, five rates of the subtotal are printed side by side (`GST(1%) : 9.00`, …, `GST(20%) : 179.97`), so a `GST(r%)` value is not the invoice's tax total |
| `GSTIN` | a GSTIN with no seller or buyer role |
| `GSTIN_BUYER` | buyer's tax id: no LedgerLens field |
| `AMOUNT_DUE` | the amount to be paid, labelled `DUE_AMOUNT`, `BALANCE_DUE` or `AMOUNT_DUE`. Not the total by definition, and printed next to `TOTAL` in 2 of its 4 templates |
| `DISCOUNT`, `DUE_DATE`, `BUYER`, `BILL_TO`, `SEND_TO`, `SELLER_ADDRESS`, `SELLER_EMAIL`, `SELLER_SITE`, `CONDITIONS`, `PAYMENT_DETAILS`, `TITLE`, `TOTAL_WORDS` | no LedgerLens field |
| `NOTE` | free text; LedgerLens `notes` is optional and not a header metric |
| `LOGO` | image region without text |
| `INVOICE_INFO` | an empty list in every annotation |
| `OTHER` | OCR-like text of the whole page, not a field |

Every one of the 35 classes found is either mapped or excluded with a reason. A test enforces this, and the verification reports any new class as "undecided".

## Verification results

**Against the annotations (all 10,000 invoices):**
- **Normalisation:** every annotated value of every mapped class normalises, except for 3 mislabelled annotations:
  - `Template38_Instance128` and `Template40_Instance58`: the `DATE` box holds `Due Date : …`, and their `DUE_DATE` annotation is missing;
  - `Template18_Instance4`: the `TOTAL` box holds `DUE_AMOUNT : 240.38 $`, and its `AMOUNT_DUE` annotation is missing.

  The strict label patterns refuse these, so they become unscorable rather than wrong gold.
- **Printed but not annotated:** `SUB_TOTAL` in `Template7_Instance163`, `Template16_Instance182` and `Template46_Instance157`. The value is in the page text (`OTHER`), but its class is not annotated. **A missing annotation is therefore treated as unknown, not as "absent from the invoice".** A field is scorable only where it is annotated and normalises.
- **Duplicates:** no annotation contains a duplicate key, and every invoice has exactly one annotation and one image per background.
- **Values fixed by template:** `SELLER_NAME` (34 of 34 templates) and `GSTIN_SELLER` (5 of 5) have one value per template. All other mapped fields vary per invoice.
- **Ambiguous labels:**
  - `TOTAL` printed as `BALANCE DUE` (5 templates);
  - `AMOUNT_DUE` printed beside `TOTAL` (2 templates);
  - rate-named `GST(r%)` keys;
  - `GSTIN` with no role.

**Against the images (visual check):** field crops were viewed side by side from the white and coloured images of `Template1_Instance7`, `Template5_Instance120`, `Template18_Instance33`, `Template25_Instance60`, `Template33_Instance150` and `Template41_Instance199`, covering all 8 mapped classes and the excluded `AMOUNT_DUE`, `DISCOUNT` and `GST(r%)`.
- Every annotated text matched the printed text exactly, including the labels.
- The white and coloured crops showed the same content.
- The crops are not committed: they contain dataset images.

**Arithmetic (a diagnostic on annotated values only):** `SUB_TOTAL` + `TAX` + every `GST(r%)` − `DISCOUNT` is compared with `TOTAL`, within 0.02.
- **Missing terms count as zero:** a tax or discount that is not annotated counts as zero, and an invoice without an annotated `SUB_TOTAL` or `TOTAL` is "incomplete".
- **Result:** 8 consistent and 5,589 inconsistent, out of the 5,597 invoices that have both; 4,403 are incomplete.
- **What "inconsistent" does not prove:** that the printed arithmetic is wrong. An unannotated charge, tax or discount, or a different tax base, could explain a given case.
- **One case checked in full:** `Template1_Instance7`, by viewing the whole lower half of the image. Its item amounts sum exactly to the printed subtotal (1074.24), and the summary prints only subtotal, discount 11.28, tax 48.40 and total 1077.74, with no other charge. That printed arithmetic is inconsistent: 1074.24 − 11.28 + 48.40 = 1111.36.
- **Other invoices** were not checked against their images.
- **The paper** states only that the total matches the sum of the product amounts; products are not annotated with text, so that claim was not checked across the dataset.

## Decision: ADR-0006

After GPT's review, the incompatibilities below are resolved by [ADR-0006](../../../docs/decisions/0006-fatura-header-only-contract.md):
- The strict `Invoice` schema and the frozen pipelines stay unchanged.
- A future FATURA benchmark uses a separately versioned, nullable, header-only extraction contract for the eight mapped fields.
- Only verified annotated fields are scored; unannotated and rejected annotations are unknown.
- The extractor never sees the annotation mask.
- No line-item scoring and no arithmetic validation on FATURA.
- Results are reported per field and per template.

The contract is **not implemented yet**.

## Incompatibilities with the evaluation plan (found in step 9)

EVALUATION §3 plans FATURA as "a subset sampled by invoice, using white backgrounds, header fields only, where the annotations map to our schema". The mapping supports that, field by field. Four findings constrain *how* it can be used. They need a decision before any FATURA extraction run:

1. **Arithmetic validation is not meaningful on FATURA.** The annotated totals reconcile on only 8 of 5,597 invoices (and in a fully viewed case the printed arithmetic is itself inconsistent), so the validation outcome, "validation = expected" and money-based silent corruption cannot be measured on FATURA. Only field-level transcription accuracy can be.
2. **The frozen pipelines' strict schema does not fit FATURA.**
   - `Invoice` requires `invoice_number`, `invoice_date`, `supplier_name`, `po_ref`, `subtotal`, `tax_total`, `total` and at least one line.
   - **Per invoice:** only **400 of 10,000** individual invoices annotate every required header field at once, and all 400 also normalise. They are exactly the 200 of template 5 and the 200 of template 6.
   - **Per template:** the same two templates (5 and 6) are the only ones where every required field is annotated on *some* invoice, which is a weaker condition.
   - `PO_NUMBER` appears in only 7 templates.
   - On the rest, a correct extractor must either fail the schema (rules-v2 fails closed) or fill a field the invoice does not print.
   - So running the frozen pipelines unchanged would mostly measure schema failures, not transcription. A FATURA run needs a header-only output with optional fields. That would be a new, separately evaluated extraction version: not a change to the frozen ones.
3. **Some fields have far fewer independent values than invoices.**
   - `supplier_name` and `supplier_tax_id` are template constants: 34 and 5 independent values, not 6,800 and 1,000.
   - `po_ref` and `tax_total` cover 7 and 19 templates.
   - Per-template reporting (already required by §3) is necessary for these.
4. **Format coverage differs from LedgerLens' own data:**
   - USD, EUR and `$`, with no INR and no thousands separators;
   - `DD-Mon-YYYY` dates only;
   - 595 × 841 px images (72 dpi).

   FATURA therefore tests layout generalisation, not Indian amount formats. This matches §3's claim limits ("generalisation to unseen layouts, not real-world performance").

**One factual correction to EVALUATION §3.** It says "24 classes". The paper lists 24 classes, but the Original_Format annotations use **35 class keys**: different names (`SUB_TOTAL`, `PO_NUMBER`, `NUMBER`), seven rate-named `GST(r%)` keys, and `GSTIN`, `GSTIN_SELLER`, `GSTIN_BUYER`, `INVOICE_INFO` and `OTHER`.
