# M3 matching detection: clean input and end to end (development)

- **What:** the deterministic three-way matcher, scored against the frozen hand-written expectations of `dev-matching-v2` (50 scenarios, fingerprint `fb288e7a…267b`). The subject invoice comes from three sources:
  - `clean`: the extraction ground truth;
  - `rules-v2`: the saved predictions of the frozen M2 rules baseline (`2026-12-15-m2-08-rules-dev/run`);
  - `luna`: the saved predictions of M2 Pipeline B (`2026-12-15-m2-08-luna-vs-rules-dev/luna-run`).
- **Cost:** no model was called. **Paid calls: 0.**
- **Files:** `report.md` (the tables), `results.json` (every count and outcome per document), `manifest.json` (commit, dataset and scenario hashes, run manifest hashes).
- **Reproduce:**

```
cd backend
uv run python -m ledgerlens.evaluation.matching_eval \
  --scenarios ../evaluations/datasets/scenarios/dev-matching-v2 \
  --dataset ../evaluations/datasets/synthetic-invoices/dev-extraction-v1 \
  --run rules-v2=../evaluations/results/2026-12-15-m2-08-rules-dev/run \
  --run luna=../evaluations/results/2026-12-15-m2-08-luna-vs-rules-dev/luna-run \
  --out ../evaluations/results/2026-12-18-m3-matching-dev
```

`tests/evaluation/test_matching_eval.py` reproduces the headline numbers, and two runs gave the same `results.json` hash.

## Results

| | clean | rules-v2 | luna |
|---|---|---|---|
| Extraction coverage (schema-valid invoice) | 50/50 | 47/50 | 50/50 |
| Status, route and all four flags correct | **50/50** | **45/50** | **50/50** |
| False positives, any rule | 0 | 0 | 0 |
| False negatives | 0 | price 2, duplicate 1 | 0 |

Per-rule precision and recall:
- **clean** and **luna:** 1.0 for every rule.
- **rules-v2:**
  - `price_discrepancy`: precision 1.0, recall 0.8 (8/10);
  - `potential_duplicate`: precision 1.0, recall 0.875 (7/8);
  - quantity and authorization: 1.0.

`report.md` has the confusion counts.

## Reading the results

- **Clean input meets the M3 target:** 100% on every rule, including the detector negatives. This is the ROADMAP M3 acceptance criterion. It was expected rather than discovered: the specs were checked once against clean-input detection before freezing (see the dataset README).
- **Every end-to-end error comes from extraction, not matching.** Each of the five rules-v2 errors is on a document where clean input is right:
  - **doc-0016, doc-0028, doc-0048:** no schema-valid invoice was extracted. They are counted, never excluded, and routed to manual review. For doc-0048 that route is the expected one (no PO exists), but its status is not.
  - **doc-0002, doc-0045:** the extracted lines fail §5 validation, so matching correctly refuses them as `invalid_arithmetic` and routes them to manual review. The cost is a missed price flag on doc-0045.
- **Failures are safe:** no source raised a false flag, and every rules-v2 error routes the invoice to a person. None clears an invoice that should be held.
- **An extraction difference doesn't always change the outcome.** Luna's predictions differ from ground truth on 4 documents:
  - doc-0004: the invoice date;
  - doc-0024, doc-0034, doc-0044: Luna supplied a line tax where none was printed.

  All 50 Luna outcomes are still right: the date change leaves the outcome unchanged here, and the extra line taxes pass validation. Matching uses recomputed totals.

  For rules-v2, 21 invoices match every field, 26 have at least one different field and 3 failed extraction. Equivalent decimals such as `0` and `0.00` count as equal. Matching outcomes agree on 45 of the 50 documents.

## Limits

- **Scale:** 50 synthetic development scenarios. The numbers show the method works and how extraction errors propagate. They are not a benchmark, and there are no confidence intervals (those come in M6, on held-out data).
- **Correlated authorship:** the same author wrote the matcher and the specs, so a shared misreading of PRODUCT-SPEC would go unseen. GPT independently checked all 200 rule decisions and 31 positive labels of the specs.
- **Coverage gaps:** contract prices, contradicting goods receipts and `request_po_amendment` are not covered. Labels are recorded but scored only in M5.
