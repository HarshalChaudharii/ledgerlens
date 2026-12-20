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
