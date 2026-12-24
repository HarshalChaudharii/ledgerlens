/** Display names for the backend's closed sets. The values themselves come from the API. */

export const MATCH_STATUS_LABELS = {
  matched: "Matched",
  invalid_arithmetic: "Invalid arithmetic",
  unknown_supplier: "Unknown supplier",
  supplier_conflict: "Supplier conflict",
  unmatched_po: "Unmatched PO",
} as const;

export const SCENARIO_LABELS = {
  price_discrepancy: "Price discrepancy",
  quantity_discrepancy: "Quantity discrepancy",
  potential_duplicate: "Potential duplicate",
  missing_authorization: "Missing authorization",
} as const;

export type Scenario = keyof typeof SCENARIO_LABELS;
export const SCENARIOS = Object.keys(SCENARIO_LABELS) as Scenario[];

/** PRODUCT-SPEC §6 and §10: why an invoice needs manual review. */
export const REASON_LABELS: Record<string, string> = {
  invalid_arithmetic: "The invoice's arithmetic is invalid (§5), so it was not matched",
  unknown_supplier: "No supplier matches the printed tax id or name",
  supplier_conflict: "The printed name matches a supplier whose recorded tax id differs",
  unmatched_po: "No PO revision of this supplier matches the printed PO reference",
  unmatched_item_codes: "Some invoice items are not on the PO",
};

export const DISPOSITION_LABELS = {
  approved: "Approved",
  rejected_duplicate: "Rejected as duplicate",
  pending: "Pending",
} as const;

/** PRODUCT-SPEC §7: the closed recommendation labels. */
export const LABELS = {
  approve: "Approve",
  hold_for_credit_note: "Hold for credit note",
  hold_pending_receipt: "Hold pending receipt",
  reject_duplicate: "Reject as duplicate",
  escalate_missing_authorization: "Escalate: missing authorization",
  request_po_amendment: "Request PO amendment",
  abstain: "Abstain",
} as const;

/** EVALUATION §7: the three configurations compared, with what each one does. */
export const CONFIGS = {
  A: {
    name: "Rules",
    short: "A · Rules",
    help: "Deterministic decision tables over the prescribed records and one BM25 contract search. No model.",
  },
  B: {
    name: "Fixed RAG",
    short: "B · Fixed RAG",
    help: "The same prescribed records and one hybrid contract search, then one model call with all of them.",
  },
  C: {
    name: "Agent",
    short: "C · Agent",
    help: "The model chooses each read-only tool call itself, within 12 calls, 60,000 tokens and 120 s.",
  },
} as const;

/** The seven read-only tools (PRODUCT-SPEC §8), as a reader would name them. */
export const TOOLS: Record<string, string> = {
  get_exception: "Read the exception",
  get_invoice: "Read an invoice",
  get_purchase_order: "Read the purchase order",
  get_goods_receipts: "Read the goods receipts",
  get_po_authorizations: "Read the PO authorizations",
  search_contracts: "Search the supplier's contracts",
  find_similar_invoices: "Find similar invoices",
};

/** Why an investigation abstained: the model's choice, or a guardrail of the code. */
export const CAUSES = {
  model: "The model abstained",
  validator: "The validator rejected the proposal",
  budget: "A limit was reached",
  schema: "The output failed the schema twice",
  provider: "The provider call failed",
} as const;

export const ABSTAIN_REASONS = {
  conflicting_evidence: "Conflicting evidence",
  missing_evidence: "Missing evidence",
  other: "Other",
} as const;

/**
 * Claim fields (PRODUCT-SPEC §7), and for each kind of record the field holding the claimed value
 * (validator FIELD_SOURCES; null: stated in the contract text). Display only: the validator
 * decides whether a claim holds.
 */
export const CLAIM_FIELDS: Record<string, { label: string; sources: Record<string, string | null> }> = {
  invoice_unit_price: { label: "Invoice unit price", sources: { invoice_line: "unit_price" } },
  po_unit_price: { label: "PO unit price", sources: { po_line: "unit_price" } },
  po_order_date: { label: "PO order date", sources: { po: "order_date" } },
  contract_unit_price: { label: "Contract unit price", sources: { contract_chunk: null } },
  invoice_qty: { label: "Invoice quantity", sources: { invoice_line: "qty" } },
  prior_billed_qty: {
    label: "Previously billed quantity",
    sources: { invoice_line: "qty", exception: "prior_billed_qty" },
  },
  po_qty: { label: "PO quantity", sources: { po_line: "qty" } },
  net_received: { label: "Net received", sources: { grn_line: "net_received", grn_empty: "net_received" } },
  qty_rejected: { label: "Quantity rejected", sources: { grn_line: "qty_rejected" } },
  invoice_number: {
    label: "Invoice number",
    sources: { invoice: "invoice_number", similar_invoice: "invoice_number" },
  },
  total: { label: "Total", sources: { invoice: "total", similar_invoice: "total" } },
  service_period: {
    label: "Service period",
    sources: { invoice: "service_period", similar_invoice: "service_period" },
  },
  po_gross_total: { label: "PO gross total", sources: { po: "gross_total", exception: "po_gross_total" } },
  authorization: { label: "Authorization", sources: { auth: "authorization", auth_empty: "authorization" } },
  same_po: { label: "Same PO", sources: { similar_invoice: "same_po" } },
  same_lines: { label: "Same lines", sources: { similar_invoice: "same_lines" } },
};

/** Evidence record kinds, as a reader would name them. */
export const EVIDENCE_KINDS: Record<string, string> = {
  exception: "Exception",
  invoice: "Invoice",
  invoice_line: "Invoice line",
  similar_invoice: "Similar invoice",
  po: "Purchase order",
  po_line: "PO line",
  grn_line: "Goods receipt line",
  grn_empty: "No goods receipt",
  auth: "Authorization",
  auth_empty: "No authorization",
  similar_empty: "No similar invoice",
  contract_chunk: "Contract clause",
};
