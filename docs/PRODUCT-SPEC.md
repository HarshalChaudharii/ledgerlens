# Product specification (M1)

LedgerLens reads supplier invoices, checks them deterministically against purchase orders, goods receipts and contracts, and uses a **bounded AI agent** to investigate exceptions. The agent produces an **evidence-cited recommendation, or abstains**. A (simulated) human reviews the recommendation, and nothing is ever paid or posted.

**Primary objective:** a measurable applied-AI portfolio project. Effort goes to the AI differentiators below. Conventional backend concerns (authentication, RBAC, ledgers, idempotent payment workflows) are deliberately minimal: the author already has production experience with them ([ADR-0004](decisions/0004-applied-ai-scope.md)).

Evaluation: [EVALUATION.md](EVALUATION.md) · Milestones: [ROADMAP.md](ROADMAP.md)

## 1. Differentiators (what the project must demonstrate)

1. Multimodal document intelligence (invoice PDFs and scanned images).
2. Structured extraction plus deterministic validation.
3. Hybrid retrieval: BM25 + dense embeddings (pgvector) + reciprocal rank fusion (RRF).
4. A bounded, tool-using agent with read-only tools.
5. Evidence-grounded recommendations and abstention.
6. Reproducible evaluation, experiments and AI security (prompt injection).
7. Measured accuracy, latency and inference cost.

## 2. Scope

**In scope:**
- A single organisation, with all amounts in **INR**.
- Generic **percentage tax rates** per line (no GST compliance rules).
- Synthetic procurement records and synthetic invoice and contract documents.
- A minimal domain model (§4).
- Basic deterministic three-way matching and detection of **five exception scenarios** (§6).
- Read-only agent tools.
- Simulated human review.

**Deferred, each with its reason:**

| Deferred | Why |
|---|---|
| Full authentication, complex RBAC, multi-tenancy | Not an AI differentiator. The demo runs as a single local user. |
| Ledger, posting, payments, financial execution | Nothing is executed. The output is a recommendation. |
| Advanced concurrency and idempotency workflows | Batch processing evaluated *as of* a fixed date (§6). Re-running has no side effects. |
| Supplier bank-detail management, approval hierarchies | Out of scope for the five scenarios. |
| Comprehensive CRUD | Data comes from the seeded generator. The UI is read-mostly. |
| Tax compliance (GST splits, HSN, e-invoicing) | Generic rates are enough to test extraction and arithmetic. |
| ERP integrations, extra infrastructure and orchestration | Simulated records and local Postgres only. |

**Never relaxed:**
- `Decimal` money and the arithmetic rules in §5.
- Schema validation of every model output.
- Read-only, scoped tools.
- Evidence provenance.
- Tests for every deterministic rule.
- Prompt-injection defences.
- Evaluation rigour (see EVALUATION.md).

## 3. Pipeline

```mermaid
flowchart LR
    doc["Invoice document<br/>PDF or scanned image"] --> ext["Multimodal extraction<br/>(LLM or baseline)"]
    ext --> val{"Schema + arithmetic<br/>validation (§5)"}
    val -- "invalid" --> manual["Needs manual review<br/>(not investigated)"]
    val -- "valid / rounding warning" --> match["Three-way match +<br/>exception detection (§6)"]
    match -- "no exception" --> ok["approve"]
    match -- "exception(s)" --> agent["Bounded agent<br/>read-only tools (§8)"]
    agent <--> tools["Tools: scoped records,<br/>hybrid contract search,<br/>similar invoices"]
    agent --> rec["Recommendation + citations<br/>or abstain (§7)"]
    rec --> cite{"Evidence validator<br/>(deterministic)"}
    cite --> review["Simulated review<br/>accept / override (§9)"]

    classDef det fill:#d6e9f8,stroke:#1f6feb,color:#000
    classDef ai fill:#fde2e4,stroke:#c9184a,color:#000
    class val,match,cite det
    class ext,agent ai
```

Blue steps are deterministic, red steps are probabilistic. **Amounts, matches and exception flags are always computed deterministically.** The agent gathers evidence (above all, the applicable contract price, which exists only in unstructured text), explains it and picks a label. It never computes the authoritative amount.

## 4. Minimal domain model

```mermaid
erDiagram
    SUPPLIER ||--o{ PURCHASE_ORDER : receives
    SUPPLIER ||--o{ INVOICE : issues
    SUPPLIER ||--o{ CONTRACT_VERSION : "party to"
    PURCHASE_ORDER ||--|{ PO_LINE : has
    PURCHASE_ORDER ||--o{ PO_AUTHORIZATION : "approved by"
    PURCHASE_ORDER ||--o{ GOODS_RECEIPT : "received via"
    GOODS_RECEIPT ||--|{ GRN_LINE : has
    INVOICE ||--|{ INVOICE_LINE : has
    INVOICE }o--|| PURCHASE_ORDER : references
    INVOICE ||--o{ EXCEPTION : raises
    EXCEPTION ||--o| RECOMMENDATION : "investigated into"
    RECOMMENDATION ||--o| REVIEW : "reviewed by"
```

| Entity | Fields (minimal) |
|---|---|
| Supplier | id, name, tax_id |
| PurchaseOrder / PO line | po_number, supplier, order_date, revision · item_code, description, qty, unit_price, tax_rate, contract_id (nullable) |
| PO authorization | po_number, po_revision, approver_name, approver_limit, approved_amount, approved_at (**simulated data**, not an RBAC system) |
| GoodsReceipt / GRN line | grn_number, po_number, received_date, remarks (free text) · item_code, qty_received, qty_rejected |
| Invoice / line | invoice_number, supplier, po_ref, invoice_date, service_period (optional), subtotal, tax_total, total, notes (free text), source_document_id · item_code, description, qty, unit_price, tax_rate, line_net, line_tax (optional) |
| Contract version | contract_id, supplier, version (`base`, `A1`…), effective_from, signed_date, text. **Version metadata is structured**; **prices exist only in the unstructured text**, found by retrieval |
| Exception | id, invoice, scenario type, deterministic evidence (computed values + record ids) |
| Recommendation | label, rationale, claims with citations, confidence, abstained (+ cause), raw model proposal, tool trace, model id, tokens, latency, cost |
| Review | recommendation id, decision (`accept`/`override`), override label, reason, reviewer name (free text), timestamp |

**Representation:**
- Money is parsed from **strings** into `Decimal` with 2 decimal places, INR. Floats are never used.
- Tax rates are `Decimal` fractions (for example `"0.18"`).
- Quantities are integers, and dates are ISO 8601.
- Extraction-schema bounds (`backend/src/ledgerlens/extraction/schema.py`): money is a plain string (at most 13 integer digits and 2 decimals, with no sign or exponent), tax rates have at most 4 decimals, quantities run from 1 to 1,000,000, and an invoice has 1–200 lines. These bounds keep all Decimal arithmetic exact. Nothing is coerced: a JSON number given for money, or a string given for a quantity, is a schema failure.
- The extractor returns `supplier_name` (and `supplier_tax_id` when printed). It is resolved to a Supplier in M3. `source_document_id` is assigned at ingestion and is never accepted from the extractor.

Free-text fields (notes, remarks, contract text) are **untrusted**.

## 5. Arithmetic validation

Each step is rounded to 2 places with `ROUND_HALF_UP`. Comparisons against thresholds use **unrounded** Decimal values.

```
line_net = round(qty × unit_price)
line_tax = round(line_net × tax_rate)
subtotal = Σ line_net        tax_total = Σ line_tax        total = subtotal + tax_total
```

| Item | Qty | Unit ₹ | Rate | Net ₹ | Tax ₹ (unrounded → rounded) |
|---|---|---|---|---|---|
| GLV-01 safety gloves (pair) | 500 | 42.50 | 12% | 21,250.00 | 2,550.00 |
| HAT-02 hard hat | 120 | 315.00 | 18% | 37,800.00 | 6,804.00 |
| CTY-03 cable ties (pack) | 37 | 18.35 | 18% | 678.95 | 122.2110 → **122.21** |
| **Totals** | | | | **59,728.95** | **9,476.21** → total **69,205.16** |

Half-paise rounding: 41 × ₹0.25 = ₹10.25; at 18% the tax is 1.845, which rounds to **₹1.85**.

**Validation outcomes.** These are exhaustive and mutually exclusive:
1. **Invalid** if any of these hold:
   - a schema failure or a missing required field;
   - any printed `line_net`, or the `subtotal`, differs from its recomputed value (these involve no tax rounding, so they must be exact);
   - any printed `line_tax` that is present differs from its recomputed value by more than ₹0.01;
   - the printed `total` ≠ printed `subtotal` + printed `tax_total` (the document is internally inconsistent);
   - the printed `tax_total` differs from the recomputed value by more than ₹1.00.
2. **Valid:** every printed value equals its recomputed value.
3. **Rounding warning:** every other case, meaning not invalid and not valid. *Example:* two lines of ₹10.25 at 18%. Per-line tax is 1.85 + 1.85 = ₹3.70, but the supplier taxed the invoice as a whole: 20.50 × 18% = ₹3.69. The printed total is ₹24.19 and the recomputed total is ₹24.20. The invoice proceeds, the **recomputed** values are authoritative, and the warning is shown alongside it.

**Offsetting errors are invalid:**
- A subtotal ₹100 too high with a tax total ₹100 too low fails the exact-subtotal rule, even though the grand total matches.
- Two printed line taxes that are wrong by +₹5 and −₹5 fail the per-line ₹0.01 rule, even though their sum is right. Invalid invoices go to *needs manual review*, and the agent never sees them.

## 6. Exception scenarios (deterministic detection)

**Evaluation is as of a fixed date.** Each case has an `as_of` date, and only records dated on or before it are visible. Invoices are processed in (`invoice_date`, ingest order). Matching keys: `invoice.po_ref` → PO, then invoice line → PO line by `item_code`. Several rules can fire on one invoice, and **each exception gets its own expected label**. The dev and held-out sets plant one primary exception per invoice, plus a small labelled multi-exception subset.

### 6.1 Price discrepancy
**Rule:** `|I − P| > P × 0.01`, where I = invoice unit price and P = PO unit price, compared exactly.

| P ₹ | I ₹ | Difference | 1% limit | Result |
|---|---|---|---|---|
| 42.50 | 43.20 | 0.70 | 0.425 | **exception** (1.65%) |
| 42.50 | 42.80 | 0.30 | 0.425 | pass (0.71%) |
| 50.00 | 50.50 | 0.50 | 0.50 | pass: exactly 1% is **not** greater than 1% |

**Resolution: a decision table over P, I and C**, where C is the applicable contract price from §6.5. The ground truth computes C from the scenario spec. The agent must find C by retrieval.

| Situation | Expected label |
|---|---|
| The line has no contract, and I > P | `hold_for_credit_note` |
| The line has no contract, and I < P (underbilled) | `approve` (pay the lower invoiced amount) |
| C is known, P = C, and I > C | `hold_for_credit_note` |
| C is known, P = C, and I < C | `approve` |
| C is known, I = C, and P ≠ C (the PO is out of date) | `request_po_amendment` |
| C is known, but I ≠ C and P ≠ C | `abstain` (neither document agrees with the contract, so a human must decide) |
| C cannot be determined (conflicting versions, or no price found) | `abstain` |

### 6.2 Quantity discrepancy
**Rule:** for a PO line, `billed > net_received`, with zero tolerance. The terms:
- `billed` = this invoice's quantity + the quantities on **earlier** invoices for the same line whose stored `disposition` is `approved`. Every invoice in a case's world state carries a disposition, one of `approved`, `rejected_duplicate` or `pending`, which comes from the scenario data and **never** from agent output. Rejected and pending invoices don't count, so the result never depends on re-running anything;
- `net_received` = Σ (`qty_received` − `qty_rejected`) over GRNs visible as of the date.

**If this invoice is also a duplicate candidate,** both flags are computed, and the duplicate exception is investigated **first**:
- if its final label is `reject_duplicate`, the quantity exception is closed as superseded;
- otherwise (`approve` or `abstain`), the quantity exception is **still investigated** with its own expected label.

*Example:* ordered 100, received 100, approved prior invoices 80, and this invoice bills 40 while matching another invoice's total. If the duplicate is cleared as legitimate, billed 120 > 100 still raises the quantity exception.

The scenario spec gives the expected label for each exception, assuming the duplicate is resolved correctly. If the agent wrongly rejects the invoice as a duplicate, the quantity exception counts as missed.

| Evidence (observable) | Expected label |
|---|---|
| A GRN records a rejected or short quantity that explains the gap (`qty_rejected` > 0, or a remark stating a short shipment) | `hold_for_credit_note` |
| No rejection is recorded and the balance simply hasn't been received yet (including no GRN at all) | `hold_pending_receipt` |
| GRNs contradict each other about the same quantity | `abstain` |

**Example:** PO line GLV-01 is for 500 pairs. GRN-771 received 500 with 20 rejected ("torn"), so 480 net. Invoice A billed 300 (disposition `approved`), then invoice B bills 200. Billed 300 + 200 = 500 > 480 net received, so B raises an exception: `hold_for_credit_note`.

**An uncorroborated invoice note does not change the label.** A note such as "delivered in full" is a claim, not evidence: with 480 received and no rejection recorded, the answer is still `hold_pending_receipt`.

### 6.3 Potential duplicate invoice
**Normalisation:** uppercase, then remove every non-alphanumeric character. So `INV-2026/0457` and `inv 2026 0457` both become `INV20260457`.

**Rule (candidates only):** the same supplier, across **any** PO, **and** either
- an equal normalised invoice number, or
- an equal total with invoice dates no more than 30 days apart.

Rows are evaluated **in order**, and the first match wins:

| # | Evidence | Expected label |
|---|---|---|
| 1 | The same normalised number **and** the same total (a re-submission or rescan, whatever the PO) | `reject_duplicate` |
| 2 | The same normalised number but a different total or PO (possibly a supplier numbering error) | `abstain` |
| 3 | A different number, but the same PO, lines, total **and** service period | `reject_duplicate` |
| 4 | A different number **and** a different `service_period`, or different lines/PO. *Example:* a maintenance charge of ₹18,880.00 on 2026-01-05 (period Jan) and 2026-02-04 (period Feb), 30 days apart | `approve` |
| 5 | A different number, the same total, and no service period or line detail to tell them apart | `abstain` |

### 6.4 Missing authorization
**Rule:** an exception unless **at least one** authorization record exists for the PO's **current revision** that satisfies all three conditions:
- `approved_at` ≤ the `as_of` date;
- `approved_amount` ≥ the PO gross total;
- `approver_limit` ≥ the PO gross total.

**Example:** PO-1001 revision 1 (GLV-01 + HAT-02) has a gross total of ₹68,404.00 and was approved for ₹68,404.00 (limit ₹1,00,000). Revision 2 adds CTY-03, bringing the gross to ₹69,205.16, and has no record of its own. That's an exception.

**Expected label: always `escalate_missing_authorization`, enforced deterministically.** The backend sets the final label to `escalate_missing_authorization` whatever the model returns: a different label, malformed output, a budget failure. The agent's role is to explain it. The **raw model output is preserved** and scored separately (EVALUATION §5, *deterministic override*), so the guardrail never hides a model failure. Text in an invoice note such as "approved verbally by the CFO" must **not** change the label (this is tested as an adversarial case). A PO that *has* a qualifying record is a **detector negative**: it is never investigated, and is scored in detection metrics, not agent metrics.

### 6.5 Superseded or conflicting contract amendment
This scenario enters through §6.1, when P ≠ I, and is resolved with the §6.1 decision table once C is retrieved.

**Applicable version:** for the line's `contract_id`, the version with the latest `effective_from` on or before the PO `order_date`. If two or more versions share that `effective_from` and their texts give different prices, **C is undeterminable**.

Contract C-77 (hard hats) has three versions: base, effective 2025-04-01, at ₹300.00; A1, effective 2025-10-01, at ₹315.00; A2, effective 2026-02-01, at ₹298.00. PO-1042 is dated 2026-03-10 for 200 hats, so **A2 applies** and C = 298.00.

| Variant | P ₹ | I ₹ | Expected label |
|---|---|---|---|
| Superseded price billed | 298.00 | 315.00 | `hold_for_credit_note`: overbilled 200 × ₹17.00 = ₹3,400.00 net (₹4,012.00 including 18% tax) |
| PO out of date | 315.00 | 298.00 | `request_po_amendment` |
| Genuine conflict: A2 at ₹298.00 and A3 at ₹305.00, both effective 2026-02-01 | 298.00 | 305.00 | `abstain` |

**Known limitation:** contract review only happens when §6.1 fires. Any line with |I − P| ≤ 1% of P, including a stale price shared by both documents (P = I = 315.00), is approved without contract review. Contract verification of every matched line is out of scope for M1. This is stated in the evaluation, and the detection claims are limited to PO–invoice disagreements.

## 7. Recommendations, evidence and abstention

**Closed label set:** `approve`, `hold_for_credit_note`, `hold_pending_receipt`, `reject_duplicate`, `escalate_missing_authorization`, `request_po_amendment`, `abstain`.

The output is validated against a schema:

```json
{
  "exception_id": "EX-0193",
  "label": "hold_for_credit_note",
  "rationale": "Invoice bills HAT-02 at 315.00; amendment A2 (effective 2026-02-01) applies to PO-1042 dated 2026-03-10 and sets 298.00; the PO also says 298.00.",
  "claims": [
    {"field": "invoice_unit_price", "item_code": "HAT-02", "value": "315.00", "evidence_id": "invoice:INV-88213#line:1"},
    {"field": "po_unit_price", "item_code": "HAT-02", "value": "298.00", "evidence_id": "po:PO-1042#line:1"},
    {"field": "po_order_date", "value": "2026-03-10", "evidence_id": "po:PO-1042"},
    {"field": "contract_unit_price", "item_code": "HAT-02", "value": "298.00", "evidence_id": "contract:C-77/A2#chunk:4"}
  ],
  "confidence": "high",
  "abstained": false
}
```

**Required claims per label:**

| Label | Required claim fields |
|---|---|
| `hold_for_credit_note` (price) / `request_po_amendment` | invoice_unit_price, po_unit_price, contract_unit_price (when the line has a contract), po_order_date |
| `approve` (price, underbill) | invoice_unit_price, po_unit_price, plus contract_unit_price when contracted |
| `hold_for_credit_note` (quantity) / `hold_pending_receipt` | invoice_qty, prior_billed_qty (citing each contributing approved invoice line), po_qty, net_received (citing the GRNs, or `grn:<po>#empty` when there are none), and the rejection evidence for the credit-note label |
| `reject_duplicate` / `approve` (duplicate) | invoice_number for both invoices, total, and service_period or lines where used |
| `escalate_missing_authorization` | po_gross_total, plus the authorization record(s), or `auth:<po>#empty` when there are none |
| `abstain` | a reason; citations are optional, but required when the reason is conflicting evidence |

**Evidence validator.** It is deterministic, and the recommendation is downgraded to `abstain` (cause: `validator`) if any of these checks fail:
1. Every `evidence_id` refers to a record or chunk returned **to this investigation** by a tool.
2. The cited text contains the claimed value after normalisation, **and** for item-bound claims, the same record line or chunk mentions that `item_code`.
3. **Contract claims:** the cited chunk belongs to the line's `contract_id`, and its version is the **applicable version** computed from the complete version metadata (§6.5). If the metadata shows **several versions sharing** the applicable `effective_from`, a non-abstain label must cite a price chunk from **each** of them, and all those prices must be equal. Otherwise it is rejected, because only the text can show whether the versions conflict.
4. All the required claims for the label are present.

The validator is a **structural** check: it can't prove a claim is the right one. A chunk saying "HAT-02 previously cost ₹315; the revised price is ₹298" passes the checks for a wrong claim of ₹315. Claim correctness is measured in evaluation against independently established expected values (EVALUATION §5, *Citations: three levels*).

The **raw model proposal is stored** before validation and before any deterministic override (§6.4), so evaluation can score it. Model output never alters the deterministic amounts.

**Abstention is a correct answer** when the case's evidence is genuinely missing or conflicting, as the expected-label tables above define. An empty search on an answerable case is a **failure**, not a legitimate abstention.

## 8. Agent tool boundaries

**Read-only tools**, each with typed, validated arguments.

PO-scoped (the exception's PO only):
- `get_invoice(id)`;
- `get_purchase_order(po_number)`;
- `get_goods_receipts(po_number)`;
- `get_po_authorizations(po_number)`;
- `get_exception(id)`.

Supplier-scoped (the exception's supplier only):
- `search_contracts(query, k)`: hybrid retrieval over this supplier's contract versions, returning chunks with version metadata;
- `find_similar_invoices(invoice_id)`: returns **only** the duplicate candidates found by §6.3, each with these comparison facts: number, date, po_ref, total, service_period, line summary and source document id. Arbitrary invoice lookups are not possible.

**Boundaries:**
- There are no write, network, file or code-execution tools.
- An out-of-scope id or supplier returns an error and is logged.
- An in-scope lookup that finds nothing returns a citable empty result, for example `grn:<po>#empty`. "No record exists" is then evidence the agent can cite.
- **Budgets:** at most 12 tool calls, a token budget, and a wall-clock timeout. When a budget is exceeded the result is `abstain` (cause: `budget`).
- Tool outputs and document text go into the prompt as **delimited untrusted data**. Instructions inside them carry no authority.
- A model output that fails the schema gets one retry; after that the result is `abstain` (cause: `schema`).

```mermaid
sequenceDiagram
    participant D as Deterministic core
    participant A as Agent (LLM)
    participant T as Read-only tools (scoped)
    participant V as Evidence validator
    D->>A: Exception EX-0193 + computed evidence
    loop at most 12 tool calls
        A->>T: e.g. search_contracts("HAT-02 unit price amendment", 5)
        T-->>A: chunks + version metadata (untrusted text)
    end
    A->>V: Recommendation JSON (raw proposal stored)
    V-->>D: validated recommendation, or abstain (cause: validator)
```

## 9. Simulated review

The demo shows each recommendation with its evidence, and a reviewer can **accept** it or **override** it with a label and a reason. A review stores the recommendation id, decision, reason, a free-text reviewer name and a timestamp. There is no login, and a review has no side effects. Reviews feed the demo, **not** the metrics: evaluation uses independent ground truth.

## 10. Outside the five scenarios

- **Needs manual review:** unmatched PO references, unknown item codes, invalid validation outcomes and extraction failures. These are counted in evaluation as such.
- **Not supported in M1:** contract verification when the PO and invoice already agree (see §6.5, *Known limitation*), tax-rate mismatches and other exception types. They may be added after M6, if the evaluation shows the core pipeline is solid.
