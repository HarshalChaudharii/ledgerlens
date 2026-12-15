# FATURA v2 mapping verification

- Invoices: 10000 (50 templates x [200] instances); archive members: 50012
- Pairing: each invoice: exactly one annotation, one white and one coloured image. Image pairs: {'fully_decoded_pairs_by_size': {'595x841': 10000}}
- Archive: {'official': True, 'size': 690717658, 'md5': '4c9404462f22c5241eb1a290a02eb2a2', 'sha256': '984e3812b8b7c632e668a2dd92afab5ae44631face24efe53e543910e5fca474'}
- Arithmetic (annotated values only): {'consistent': 8, 'incomplete': 4403, 'inconsistent': 5589}
  (uses only annotated values: SUB_TOTAL + TAX + every GST(r%) - DISCOUNT against TOTAL, within 0.02; a tax or discount that is not annotated counts as zero; 'incomplete' when SUB_TOTAL or TOTAL is not annotated. 'inconsistent' does not by itself prove that the printed arithmetic is wrong: an unannotated charge, tax or discount, or a different tax base, could explain it)
- Templates with every required field annotated somewhere in the template: [5, 6] (templates in which every required field's class is annotated on at least one invoice; the invoices need not be the same ones)
- Invoices with every required field at once: 400 annotated, 400 normalised, by template {'5': {'annotated': 200, 'normalised': 200}, '6': {'annotated': 200, 'normalised': 200}} (required: invoice_date, invoice_number, po_ref, subtotal, supplier_name, tax_total, total)
- Classes without a decision: none

## Mapped fields

| Class | Target | Confidence | Invoices | Templates | Normalised | Failures | One value per template |
|---|---|---|---|---|---|---|---|
| NUMBER | invoice_number | high | 8800 | 44 | 8800 | 0 | 0 of 44 |
| DATE | invoice_date | high | 9800 | 49 | 9798 | 2 | 0 of 49 |
| SELLER_NAME | supplier_name | medium | 6800 | 34 | 6800 | 0 | 34 of 34 |
| PO_NUMBER | po_ref | medium | 1400 | 7 | 1400 | 0 | 0 of 7 |
| SUB_TOTAL | subtotal | high | 6797 | 34 | 6797 | 0 | 0 of 34 |
| TAX | tax_total | medium | 3800 | 19 | 3800 | 0 | 0 of 19 |
| TOTAL | total | medium | 8000 | 40 | 7999 | 1 | 0 of 40 |
| GSTIN_SELLER | supplier_tax_id | medium | 1000 | 5 | 1000 | 0 | 5 of 5 |

## Label patterns (digits shown as 9)

- **NUMBER:** `Invoice number 9Y9M9d-9` 764; `INVOICE ID INV9` 761; `Invoice number INV/9-9/9` 757; `INVOICE ID 9-9` 748; `INVOICE # INV/9-9/9` 745; `Invoice number INV9` 742; `INVOICE ID INV/9-9/9` 736; `INVOICE # 9-9` 732
- **DATE:** `Invoice Date: 9-Dec-9` 443; `Invoice Date: 9-Sep-9` 441; `Date: 9-Jan-9` 434; `Invoice Date: 9-Nov-9` 423; `Date: 9-Dec-9` 420; `Invoice Date: 9-Oct-9` 419; `Invoice Date: 9-Jul-9` 417; `Date: 9-May-9` 415
- **SELLER_NAME:** `Bailey Group` 200; `Barnes, Garcia and Martin` 200; `Berg, Ward and Wright` 200; `Brooks LLC` 200; `Buchanan and Sons` 200; `Duran, Morgan and Lopez` 200; `Faulkner LLC` 200; `Fernandez PLC` 200
- **PO_NUMBER:** `PO Number :9` 1400
- **SUB_TOTAL:** `SUB_TOTAL : 9 $` 2281; `SUB_TOTAL : 9 USD` 2270; `SUB_TOTAL : 9 EUR` 2246
- **TAX:** `TAX:VAT (9%): 9 EUR` 1294; `TAX:VAT (9%): 9 USD` 1266; `TAX:VAT (9%): 9 $` 1240
- **TOTAL:** `TOTAL : 9 EUR` 2350; `TOTAL : 9 $` 2347; `TOTAL : 9 USD` 2302; `BALANCE DUE : 9 USD` 342; `BALANCE DUE : 9 $` 339; `BALANCE DUE : 9 EUR` 319; `DUE_AMOUNT : 9 $` 1
- **GSTIN_SELLER:** `(GSTIN: 9 9` 200; `GSTIN 9SPTNO9LG9` 200; `GSTIN : 9AABCBSS9GIZX` 200; `GSTIN : 9HDE9RESRT9` 200; `GSTIN O9AROPO9,` 200

## All classes

| Class | Invoices | Templates | Partial templates | Decision |
|---|---|---|---|---|
| AMOUNT_DUE | 799 | 4 | [18] | excluded: amount to be paid (DUE_AMOUNT, BALANCE_DUE, AMOUNT_DUE); not the invoice total by definition, and it is printed next to TOTAL in 2 of its 4 templates |
| BILL_TO | 1600 | 8 |  | excluded: no LedgerLens field (buyer block) |
| BUYER | 6200 | 31 |  | excluded: no LedgerLens field (buyer block) |
| CONDITIONS | 2400 | 12 |  | excluded: payment terms: no LedgerLens field |
| DATE | 9800 | 49 |  | mapped to `invoice_date` |
| DISCOUNT | 2400 | 12 |  | excluded: no LedgerLens field |
| DUE_DATE | 5798 | 29 | [38, 40] | excluded: no LedgerLens field |
| GST(1%) | 200 | 1 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GST(12%) | 200 | 1 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GST(18%) | 600 | 3 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GST(20%) | 200 | 1 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GST(5%) | 200 | 1 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GST(7%) | 200 | 1 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GST(9%) | 400 | 2 |  | excluded: rate-named amounts; in template 25 five rates of the subtotal are listed side by side, so a GST(r%) value is not the invoice's tax total |
| GSTIN | 1400 | 7 |  | excluded: a GSTIN without seller/buyer role: cannot be assigned to supplier_tax_id |
| GSTIN_BUYER | 600 | 3 |  | excluded: the buyer's tax id: no LedgerLens field |
| GSTIN_SELLER | 1000 | 5 |  | mapped to `supplier_tax_id` |
| NOTE | 5200 | 26 |  | excluded: free-text remark; LedgerLens notes is optional and not a header metric |
| NUMBER | 8800 | 44 |  | mapped to `invoice_number` |
| OTHER | 10000 | 50 |  | excluded: OCR-like text of the whole page, not a field |
| PAYMENT_DETAILS | 2600 | 13 |  | excluded: bank details: no LedgerLens field |
| PO_NUMBER | 1400 | 7 |  | mapped to `po_ref` |
| SELLER_ADDRESS | 8200 | 41 |  | excluded: no LedgerLens field |
| SELLER_EMAIL | 4400 | 22 |  | excluded: no LedgerLens field |
| SELLER_NAME | 6800 | 34 |  | mapped to `supplier_name` |
| SELLER_SITE | 1400 | 7 |  | excluded: no LedgerLens field |
| SEND_TO | 1800 | 9 |  | excluded: no LedgerLens field (buyer block) |
| SUB_TOTAL | 6797 | 34 | [7, 16, 46] | mapped to `subtotal` |
| TAX | 3800 | 19 |  | mapped to `tax_total` |
| TITLE | 7400 | 37 |  | excluded: document title: no LedgerLens field |
| TOTAL | 8000 | 40 |  | mapped to `total` |
| TOTAL_WORDS | 4000 | 20 |  | excluded: total in words: no LedgerLens field |
| INVOICE_INFO | 0 | 0 |  | excluded: always an empty list in the archive |
| LOGO | 0 | 0 |  | excluded: an image region without text |
| TABLE | 0 | 0 |  | excluded: line items: a bounding box only, no text; LedgerLens line fields cannot be scored |

## Not annotated, although the template has the field

- **SUB_TOTAL:** Template7_Instance163 (printed), Template16_Instance182 (printed), Template46_Instance157 (printed)
