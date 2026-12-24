/** Pure text helpers of the investigation screen (unit-tested without a browser). */

/** The validator's failure codes (validator-v4), as one line each. */
const FAILURES: Record<string, string> = {
  unknown_evidence: "cites a record that was never returned to the investigation",
  wrong_record: "cites a kind of record that cannot hold that field",
  value_not_found: "the cited record does not hold the claimed value",
  item_missing: "names no item, though the field is per item",
  item_not_found: "the cited record is about another item",
  wrong_contract: "cites another contract than the line's",
  not_applicable_version: "cites a contract version that does not apply on the PO date",
  missing_claim: "a citation the label requires is missing",
  missing_rejection_evidence: "the rejected quantity is not cited",
  missing_version_citation: "an applicable contract version is not cited",
  tie_prices_differ: "two applicable versions state different prices",
  wrong_exception_id: "answers another exception",
  label_not_applicable: "the label is not allowed for this kind of exception",
};

/** A failure code as a sentence, and the reference after its first colon. */
export function describeFailure(code: string): { text: string; detail: string } {
  const [kind, ...rest] = code.split(":");
  return { text: FAILURES[kind] ?? kind, detail: rest.join(":") };
}

/**
 * Splits text around each occurrence of a decimal value, for highlighting: odd indexes are the
 * matches. "298.00" also finds "298" and "298.0", and "1298" finds "1,298.00"; digits that are
 * part of a longer number never match. Anything but a plain decimal matches nothing.
 */
export function splitOn(text: string, value: string): string[] {
  const plain = value.replace(/^(?:₹|INR|Rs\.?)\s*/i, "").replace(/,/g, "").trim();
  const match = /^(\d+)(?:\.(\d*?)0*)?$/.exec(plain);
  if (!match) return [text];
  const [, whole, fraction = ""] = match;
  const grouped = whole.replace(/\B(?=(\d{3})+(?!\d))/g, ",?");
  const pattern = new RegExp(
    `(?<![\\d.,])(${grouped}${fraction ? `\\.${fraction}0*` : "(?:\\.0+)?"})(?![\\d]|[.,]\\d)`,
    "g",
  );
  return text.split(pattern);
}

/** Mirror the validator's item spans. A date, the digits in an item code,
 * or another item's price cannot support the selected claim. */
export function splitItemPrice(text: string, value: string, item: string | null): string[] {
  if (!item) return [text];
  const parts: string[] = [];
  let current: string | null = null;
  let start = 0;
  const entry = /\b[A-Z]{2,5}-\d{2,3}\b|(?:INR|Rs\.?|₹)\s*(\d[\d,]*(?:\.\d+)?)/g;
  for (const token of text.matchAll(entry)) {
    const amount = token[1];
    if (!amount) {
      current = token[0];
    } else if (current === item && splitOn(amount, value)[1] === amount) {
      const end = token.index + token[0].length;
      parts.push(text.slice(start, end - amount.length), amount);
      start = end;
    }
  }
  return [...parts, text.slice(start)];
}
