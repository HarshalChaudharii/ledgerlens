import assert from "node:assert/strict";
import { test } from "node:test";

import { describeFailure, splitOn } from "./text.ts";

const marked = (text: string, value: string) => splitOn(text, value).filter((_, i) => i % 2 === 1);

const clause = "Hard hat (HAT-02): INR 298.00 per piece; vest (VEST-05): INR 1,298.00; total 2298.0";

test("a claimed price is found however its decimals are written, and only as a whole number", () => {
  assert.deepEqual(marked(clause, "298"), ["298.00"]);
  assert.deepEqual(marked(clause, "298.00"), ["298.00"]);
  assert.deepEqual(marked(clause, "INR 298.0"), ["298.00"]);
});

test("a grouped amount is found and the text stays whole", () => {
  assert.deepEqual(marked(clause, "1298.00"), ["1,298.00"]);
  assert.equal(splitOn(clause, "1298").join(""), clause);
});

test("nothing is marked for a value the text does not hold, or one that is not a number", () => {
  assert.deepEqual(marked(clause, "305.00"), []);
  assert.deepEqual(splitOn(clause, "HAT-02"), [clause]);
});

test("a validator failure names the check and keeps the reference", () => {
  assert.deepEqual(describeFailure("value_not_found:po_unit_price@po:PO-1#line:1"), {
    text: "the cited record does not hold the claimed value",
    detail: "po_unit_price@po:PO-1#line:1",
  });
  assert.equal(describeFailure("something_new").text, "something_new");
});
