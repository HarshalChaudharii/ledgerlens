# dev-matching-v2: frozen matching scenarios

**Version 2 corrects `dev-matching-v1`, which stays frozen as it was first committed.**
- **Specs:** they are byte-identical to v1's except for `spec_version: 2`. Every expected outcome is unchanged.
- **The v1 defect:** two worlds held references that PostgreSQL refuses:
  - doc-0038: a PO of the omitted supplier;
  - doc-0048: an authorization and a goods receipt of the absent PO.
- **The correction:** under spec version 2, the builder no longer creates a default record whose parent is absent, and it refuses a world whose references don't resolve (`integrity_problems`). Only those two world files differ from v1.
- **Tests:** they enforce all of the above. All 50 scenarios are persisted, loaded back and matched through PostgreSQL in `tests/db/test_scenarios_db.py`.

One scenario for each of the 50 invoices in `dev-extraction-v1` (sha256 `10dd64f4…8c09`). Each scenario adds the records that three-way matching needs: suppliers, PO revisions, authorizations, goods receipts and earlier invoices. It also states the outcome the author expects. No new documents are rendered. In the evaluation (M3 step 6), the subject invoice comes from the ground truth (clean input) or from a saved M2 prediction (end to end).

## Layout

| Path | Side | What it holds |
|---|---|---|
| `suppliers.yaml` | input to the builder | The supplier master: 5 suppliers, with names and tax ids as the generator prints them. |
| `specs/doc-XXXX.yaml` | **hand-written** | The record changes for each scenario, plus `expected`: status, route, and every rule's flag, label and decision-table row. |
| `world/doc-XXXX.json` | runtime only | The records the matcher sees. There is no subject invoice and nothing expected. |
| `expected/doc-XXXX.json` | scorer only | The `expected` block of the spec, copied as it is. |
| `manifest.json` | **controller and scorer only** | Per-file sha256, the source dataset's hash, and the `fingerprint` over all of these. It also names each scenario's author tag, so it is never given to the system under test. That system receives only one `world/` file and the subject invoice. |

## How it was made, and what is frozen

- The specs were written from the **ground truth and PRODUCT-SPEC §6 and §10 only**. No extraction prediction was opened while they were written.
- **Disclosure:** the author already knew the M2 results, including which documents rules-v2 and Luna got wrong. Scenarios were not assigned by those errors: each one was chosen for what its ground-truth invoice offered, such as a service period, a missing printed tax id, or a price that lands exactly on the 1% boundary.
- **Every expectation is a literal.** The builder never computes a flag, status, route or label. A one-off authoring script wrote the YAML from those literals; it is not committed.
- **Derived records:** the builder derives only runtime records:
  - each PO revision mirrors the invoice lines, except where the spec changes prices, quantities or lines;
  - the default goods receipt receives every line in full;
  - the default authorization covers any amount;
  - an earlier invoice is a copy of the subject with the changes in the spec, and its printed totals are recomputed by §5, so it is valid.
- **Integrity checks:** the builder refuses a spec whose pinned ground-truth hash differs from the dataset's. `tests/synthetic/test_scenarios.py` pins the fingerprint and rebuilds every generated file byte for byte.
- **The one check made before freezing:** the matcher was run once on clean input (ground truth only), to catch authoring mistakes. It agreed with all 50 specs, so no spec was changed. That agreement is now a regression test.
- **Changes:** a change to a spec makes a new dataset version. This one stays as it is.

Rebuild or verify:

```
cd backend
uv run python -m ledgerlens.synthetic.scenarios build ../evaluations/datasets/scenarios/dev-matching-v2 ../evaluations/datasets/synthetic-invoices/dev-extraction-v1
uv run python -m ledgerlens.synthetic.scenarios check ../evaluations/datasets/scenarios/dev-matching-v2 ../evaluations/datasets/synthetic-invoices/dev-extraction-v1
```

## Defaults

- `as_of` is the invoice date plus 14 days.
- The PO is dated 30 days before the invoice, and so is its authorization.
- The goods receipt is dated 5 days before the invoice.
- The subject's `ingest_seq` is 100; earlier invoices use 1, 2 and so on.

## Coverage

- **Totals:** 50 scenarios. 47 are `matched` (0050 among them, routed to manual review for its unmatched item) and 3 have another status. By route: 17 `clear`, 29 `exceptions`, 4 `manual_review`.
- **Each rule over the 47 matched scenarios:**

  | Rule | Flagged | Not flagged |
  |---|---|---|
  | `price_discrepancy` | 10 | 37 |
  | `quantity_discrepancy` | 7 | 40 |
  | `potential_duplicate` | 8 | 39 |
  | `missing_authorization` | 6 | 41 |

  These counts are taken from `expected/`.

| Group | Documents | Expected |
|---|---|---|
| Clean | 0002, 0007, 0009, 0012, 0030, 0034, 0036, 0049 | Nothing fires. 0009 and 0036 carry a §5 rounding warning; 0007, 0030 and 0034 print no tax id. |
| Price above the PO | 0001, 0004, 0011, 0016, 0043, 0045 (two lines) | `hold_for_credit_note` |
| Price below the PO | 0039 | `approve` |
| Price just over 1% | 0018 (above), 0042 (below) | `hold_for_credit_note`, `approve` |
| Price exactly at 1% | 0037, 0020 | No flag |
| Quantity: rejected stock billed | 0003, 0006 | `hold_for_credit_note` |
| Quantity: not received yet | 0013 (partial), 0014 (no GRN), 0019 (an earlier approved invoice), 0026 (GRN after `as_of`) | `hold_pending_receipt` |
| Quantity: covered | 0022 (an earlier pending invoice does not count), 0023 (net equals billed), 0027 (two GRNs) | No flag |
| Duplicate, §6.3 row 1 | 0028 (another PO, approved), 0033 (`nec 2026 5872`) | `reject_duplicate` |
| Duplicate, row 2 | 0035 | `abstain` |
| Duplicate, row 3 | 0040 | `reject_duplicate` |
| Duplicate, row 4 | 0024, 0044 (recurring monthly, both months received) | `approve` |
| Duplicate, row 5 | 0047 | `abstain` |
| Not a duplicate | 0031 (31 days apart), 0046 (another supplier, same number) | No flag |
| Authorization missing | 0008 (none), 0010 (amount short by 0.01), 0015 (limit short by 0.01), 0017 (dated after `as_of`), 0021 (only the old revision) | `escalate_missing_authorization` |
| Authorization covers the PO | 0025 (amount and limit equal the gross exactly), 0032 (revision 2 not current yet) | No flag |
| Status | 0038 `unknown_supplier`, 0041 `supplier_conflict`, 0048 `unmatched_po` | `manual_review`, no rule runs |
| Unmatched item | 0050 (TAPE-09 not on the PO) | `manual_review`, no flag |
| Several exceptions | 0029 (quantity and duplicate row 4), 0005 (price and authorization) | Each as above |

- **Labels:** they follow PRODUCT-SPEC §6. They are recorded now and scored in M5. M3 scores the status, the route and the flags.
- **What is not covered:**
  - contract prices (§6.1 with a contract);
  - contradicting goods receipts (§6.2 `abstain`);
  - `request_po_amendment`.

  They need records that this set does not model yet.
