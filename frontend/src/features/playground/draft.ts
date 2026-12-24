/**
 * The editable form of an extracted invoice. Every value is kept as the text the reviewer sees;
 * amounts are never converted to numbers. The quantity is the one integer field: it is sent as
 * a JSON integer when it is one, and otherwise as text so the server reports it as an issue.
 */
import type { Extraction, InvoiceData, Validation } from "@/lib/api/hooks";

export const HEADER_FIELDS = [
  { key: "invoice_number", label: "Invoice number" },
  { key: "invoice_date", label: "Invoice date", hint: "YYYY-MM-DD" },
  { key: "supplier_name", label: "Supplier" },
  { key: "supplier_tax_id", label: "Supplier tax id", optional: true },
  { key: "po_ref", label: "PO reference" },
  { key: "service_period", label: "Service period", optional: true },
] as const;

export const TOTAL_FIELDS = [
  { key: "subtotal", label: "Subtotal" },
  { key: "tax_total", label: "Tax total" },
  { key: "total", label: "Total" },
] as const;

export const LINE_FIELDS = [
  { key: "item_code", label: "Item" },
  { key: "description", label: "Description" },
  { key: "qty", label: "Qty", numeric: true },
  { key: "unit_price", label: "Unit price", numeric: true },
  { key: "tax_rate", label: "Rate", numeric: true },
  { key: "line_net", label: "Net", numeric: true },
  { key: "line_tax", label: "Tax", numeric: true, optional: true },
] as const;

type HeaderKey = (typeof HEADER_FIELDS)[number]["key"] | (typeof TOTAL_FIELDS)[number]["key"] | "notes";
type LineKey = (typeof LINE_FIELDS)[number]["key"];

// The original PDF row survives deletion of earlier lines. This never crosses the API.
export type DraftLine = Record<LineKey, string> & { sourceRow: number | null };
export type Draft = Record<HeaderKey, string> & { lines: DraftLine[] };

const OPTIONAL = new Set(["supplier_tax_id", "service_period", "notes", "line_tax"]);

function text(value: unknown): string {
  if (value === null || value === undefined) return "";
  return typeof value === "string" ? value : String(value);
}

function emptyLine(sourceRow: number | null = null): DraftLine {
  return { sourceRow, item_code: "", description: "", qty: "", unit_price: "", tax_rate: "", line_net: "", line_tax: "" };
}

/**
 * The draft of an extraction: its schema-checked invoice, or, when the schema refused the
 * output, whatever fields the untrusted raw output has (as text), for the reviewer to correct.
 */
export function draftOf(extraction: Extraction): Draft {
  const source = (extraction.invoice ?? extraction.raw_output ?? {}) as Record<string, unknown>;
  const raw = typeof source === "object" && !Array.isArray(source) ? source : {};
  const rawLines = Array.isArray(raw.lines) ? raw.lines : [];
  const lines = rawLines.map((line, index) => {
    const row = typeof line === "object" && line !== null ? (line as Record<string, unknown>) : {};
    const draft = emptyLine(index);
    for (const { key } of LINE_FIELDS) draft[key] = text(row[key]);
    return draft;
  });
  const draft = { lines: lines.length ? lines : [emptyLine()] } as Draft;
  for (const { key } of [...HEADER_FIELDS, ...TOTAL_FIELDS]) draft[key] = text(raw[key]);
  draft.notes = text(raw.notes);
  return draft;
}

export function withLine(draft: Draft): Draft {
  return { ...draft, lines: [...draft.lines, emptyLine()] };
}

export function withoutLine(draft: Draft, index: number): Draft {
  return { ...draft, lines: draft.lines.filter((_, i) => i !== index) };
}

/** The draft as an invoice payload: optional fields left empty are omitted. */
export function payloadOf(draft: Draft): Record<string, unknown> {
  const payload: Record<string, unknown> = {};
  for (const [key, value] of Object.entries(draft)) {
    if (key === "lines") continue;
    if (OPTIONAL.has(key) && value === "") continue;
    payload[key] = value;
  }
  payload.lines = draft.lines.map((line) => {
    const row: Record<string, unknown> = {};
    for (const { key } of LINE_FIELDS) {
      const value = line[key];
      if (OPTIONAL.has(key) && value === "") continue;
      row[key] = key === "qty" && /^\d{1,9}$/.test(value) ? Number.parseInt(value, 10) : value;
    }
    return row;
  });
  return payload;
}

/** Field paths whose value differs from the original, as the API names them. */
export function editedPaths(original: Draft, draft: Draft): Set<string> {
  const changed = new Set<string>();
  for (const key of Object.keys(draft) as (keyof Draft)[]) {
    if (key !== "lines" && draft[key] !== original[key]) changed.add(key);
  }
  draft.lines.forEach((line, index) => {
    const before = line.sourceRow === null ? undefined : original.lines[line.sourceRow];
    if (line.sourceRow !== original.lines[index]?.sourceRow) changed.add("lines");
    for (const { key } of LINE_FIELDS) {
      if (!before || before[key] !== line[key]) changed.add(`lines[${index}].${key}`);
    }
  });
  if (draft.lines.length !== original.lines.length) changed.add("lines");
  return changed;
}

/** Current form path -> printed field. A changed value has no printed evidence. */
export function sourcePaths(
  draft: Draft,
  edited: ReadonlySet<string>,
  locations: Extraction["locations"],
): Map<string, string> {
  const paths = new Map<string, string>();
  for (const { key } of [...HEADER_FIELDS, ...TOTAL_FIELDS]) {
    if (!edited.has(key) && locations[key]?.length) paths.set(key, key);
  }
  draft.lines.forEach(({ sourceRow }, index) => {
    if (sourceRow === null) return;
    for (const { key } of LINE_FIELDS) {
      const current = `lines[${index}].${key}`;
      const source = `lines[${sourceRow}].${key}`;
      if (!edited.has(current) && locations[source]?.length) paths.set(current, source);
    }
  });
  return paths;
}

const ISSUE_FIELDS: Record<string, string> = {
  line_net_mismatch: "line_net",
  line_tax_mismatch: "line_tax",
  subtotal_mismatch: "subtotal",
  tax_total_mismatch: "tax_total",
  total_mismatch: "total",
  total_inconsistent: "total",
};

/** The field an issue is about, e.g. "lines[0].line_net" or "invoice_date", if known. */
export function issuePath(issue: Validation["issues"][number]): string | null {
  if (issue.code === "schema") {
    const location = issue.message.split(":", 1)[0] ?? "";
    const path = location.replace(/\.(\d+)(?=\.|$)/g, "[$1]");
    return path || null;
  }
  const field = ISSUE_FIELDS[issue.code];
  if (!field) return null;
  return issue.line_index !== null && issue.line_index !== undefined
    ? `lines[${issue.line_index}].${field}`
    : field;
}

/** A schema-valid validation means the payload is an `InvoiceData` the API will accept. */
export function asInvoice(payload: Record<string, unknown>): InvoiceData {
  return payload as unknown as InvoiceData;
}
