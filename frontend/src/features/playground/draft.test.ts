import assert from "node:assert/strict";
import { test } from "node:test";

import type { Extraction, Validation } from "@/lib/api/hooks";

import { draftOf, editedPaths, issuePath, payloadOf, sourcePaths, withLine, withoutLine } from "./draft.ts";

const INVOICE = {
  invoice_number: "KSE/2026/4215",
  invoice_date: "2026-04-06",
  supplier_name: "Konkan Safety Equipment Co",
  supplier_tax_id: "SYN-TX-51983",
  po_ref: "PO-1947",
  lines: [
    {
      item_code: "HAT-02",
      description: "Hard hat",
      qty: 275,
      unit_price: "398.69",
      tax_rate: "0.18",
      line_net: "109639.75",
    },
  ],
  subtotal: "109639.75",
  tax_total: "19735.16",
  total: "129374.91",
};

function extraction(fields: Partial<Extraction>): Extraction {
  return { invoice: null, raw_output: null, ...fields } as unknown as Extraction;
}

type Issue = Validation["issues"][number];
function issue(fields: Partial<Issue>): Issue {
  return { code: "schema", message: "", line_index: null, ...fields } as Issue;
}

test("draftOf keeps every value as text, amounts unchanged", () => {
  const draft = draftOf(extraction({ invoice: INVOICE as Extraction["invoice"] }));
  assert.equal(draft.total, "129374.91");
  assert.equal(draft.lines[0].qty, "275");
  assert.equal(draft.lines[0].unit_price, "398.69");
  assert.equal(draft.service_period, "");
  assert.equal(draft.lines[0].line_tax, "");
});

test("draftOf falls back to the raw output, ignoring malformed parts", () => {
  const draft = draftOf(
    extraction({ raw_output: { total: 12.5, lines: ["oops", { qty: "two" }] } as Extraction["raw_output"] }),
  );
  assert.equal(draft.total, "12.5");
  assert.equal(draft.lines.length, 2);
  assert.equal(draft.lines[0].item_code, "");
  assert.equal(draft.lines[1].qty, "two");
  assert.equal(draftOf(extraction({})).lines.length, 1);
});

test("payloadOf omits empty optional fields and sends an integer quantity", () => {
  const draft = draftOf(extraction({ invoice: INVOICE as Extraction["invoice"] }));
  const payload = payloadOf(draft);
  assert.equal("service_period" in payload, false);
  assert.equal("notes" in payload, false);
  assert.equal(payload.supplier_tax_id, "SYN-TX-51983");
  assert.equal(payload.invoice_date, "2026-04-06");
  draft.po_ref = "";
  assert.equal(payloadOf(draft).po_ref, "", "a required field left empty is still sent");
  const [line] = payload.lines as Record<string, unknown>[];
  assert.equal(line.qty, 275);
  assert.equal(line.unit_price, "398.69");
  assert.equal("line_tax" in line, false);
});

test("payloadOf sends a non-integer quantity as text, for the server to report", () => {
  const draft = draftOf(extraction({ invoice: INVOICE as Extraction["invoice"] }));
  for (const qty of ["2.5", "", "1e3", "-1", "9999999999"]) {
    draft.lines[0].qty = qty;
    const [line] = payloadOf(draft).lines as Record<string, unknown>[];
    assert.equal(line.qty, qty);
  }
});

test("editedPaths names changed fields as the API does", () => {
  const original = draftOf(extraction({ invoice: INVOICE as Extraction["invoice"] }));
  assert.deepEqual([...editedPaths(original, original)], []);
  const edited = { ...original, total: "1.00", lines: [{ ...original.lines[0], unit_price: "999.99" }] };
  assert.deepEqual([...editedPaths(original, edited)].sort(), ["lines[0].unit_price", "total"]);
  const added = withLine(original);
  assert.ok(editedPaths(original, added).has("lines"));
  assert.ok(editedPaths(original, added).has("lines[1].item_code"));
  assert.deepEqual([...editedPaths(original, withoutLine(original, 0))], ["lines"]);
});

test("issuePath maps issues to field paths", () => {
  assert.equal(issuePath(issue({ code: "line_net_mismatch", line_index: 0 })), "lines[0].line_net");
  assert.equal(issuePath(issue({ code: "total_inconsistent" })), "total");
  assert.equal(issuePath(issue({ code: "schema", message: "lines.0.qty: Input should be a valid integer" })), "lines[0].qty");
  assert.equal(issuePath(issue({ code: "schema", message: "invoice_date: Input should be a valid date" })), "invoice_date");
  assert.equal(issuePath(issue({ code: "unknown_code" })), null);
});

test("PDF evidence follows surviving rows and never leaks row metadata into the request", () => {
  const original = draftOf(extraction({
    invoice: { ...INVOICE, lines: [INVOICE.lines[0], { ...INVOICE.lines[0], item_code: "TNR-07" }] } as Extraction["invoice"],
  }));
  const draft = withLine(withoutLine(original, 0));
  draft.invoice_number = "corrected";
  draft.lines[0] = { ...draft.lines[0], unit_price: "12.00" };
  const box = [{ page: 1, bbox: [1, 2, 3, 4] }];
  const sources = sourcePaths(draft, editedPaths(original, draft), {
    invoice_number: box,
    po_ref: box,
    "lines[0].item_code": box,
    "lines[1].item_code": box,
    "lines[1].unit_price": box,
  });
  assert.deepEqual([...sources], [["po_ref", "po_ref"], ["lines[0].item_code", "lines[1].item_code"]]);
  assert.equal(JSON.stringify(payloadOf(draft)).includes("sourceRow"), false);
  assert.equal(editedPaths(original, draft).has("lines"), true);
});
