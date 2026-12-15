# ADR-0006: A separate, nullable, header-only extraction contract for the FATURA benchmark

- Status: Accepted (GPT review of M2 step 9, 2026-12-15). Recorded now; **not implemented yet**.
- Date: 2026-12-15

## Context

FATURA v2 is the external extraction check (EVALUATION §3). The step-9 mapping verification (`evaluations/results/2026-12-15-m2-09-fatura-mapping/`) found that it does not fit LedgerLens' own contract:

- **Required fields:** the strict `Invoice` schema requires `invoice_number`, `invoice_date`, `supplier_name`, `po_ref`, `subtotal`, `tax_total`, `total` and at least one line. Only 400 of 10,000 FATURA invoices (templates 5 and 6) annotate every required header field, and none annotates line items with text.
- **Arithmetic:** with annotated values only, totals reconcile on 8 of 5,597 invoices. Arithmetic validation is therefore not meaningful there.
- **Annotation defects:** some printed fields are not annotated, and some boxes are mislabelled.

Running the frozen pipelines unchanged on FATURA would mostly measure schema failures. A correct extractor must either fail closed or fill a field that the invoice does not print. Neither outcome measures transcription.

## Decision

1. **Unchanged:** the strict `Invoice` schema and the frozen extraction pipelines (rules-v2 at `df0e9a3`, Luna Pipeline B). They stay LedgerLens' production and development contract.
2. **New contract for FATURA:** a future FATURA benchmark uses a **separately versioned, header-only extraction contract**:
   - exactly the eight mapped fields: `invoice_number`, `invoice_date`, `supplier_name`, `supplier_tax_id`, `po_ref`, `subtotal`, `tax_total` and `total`;
   - every field nullable;
   - no line items.

   It is a new extraction version with its own prompt or rules version, and it is evaluated in its own right.
3. **Scoring:**
   - Only verified annotated fields are scored: annotated, and normalised by `fatura_mapping`.
   - Unannotated fields and rejected annotations (mislabelled, or not normalisable) are **unknown**, and a prediction for them is not scored either way.
4. **Leakage:** the extractor never sees the annotation mask. Which fields are annotated, and any other annotation content, stays scorer-side, just as ground truth does (EVALUATION §4).
5. **Not on FATURA:**
   - no line-item scoring;
   - no arithmetic validation, so no validation outcome and no money-based silent corruption.
6. **Reporting:**
   - results per field and per template;
   - the sampling unit is the invoice, with the white and coloured images nested under it;
   - template-constant fields (`supplier_name`, `supplier_tax_id`) are reported with their number of independent values.

## Consequences

- **Not directly comparable:** FATURA results measure layout generalisation of header transcription. They are not comparable one-to-one with LedgerLens development results, which use the strict schema, line items and validation. Claims say so.
- **Not built yet:** the contract, its prompt and rules versions, and the scorer are not built in M2. They are designed and reviewed before any FATURA extraction run.
- **Comparing systems:** the contract differs from the frozen ones. A system's FATURA score is that of its header-only variant, and the variant is named in every claim.
