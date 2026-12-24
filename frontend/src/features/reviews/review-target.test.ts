import assert from "node:assert/strict";
import { test } from "node:test";

import { reviewTarget } from "./review-target.ts";

const label = { exception_id: 8, scenario: "price_discrepancy", superseded: false, final_label: "approve" } as const;
const original = { id: 2, config: "C", status: "succeeded", labels: [label] } as const;

test("the review opens the exact run after a failed, active or successful retry", () => {
  for (const status of ["failed", "running", "succeeded"] as const) {
    const newer = { ...original, id: 3, status };
    assert.equal(reviewTarget([newer, original], 2, "C", 8), original);
  }
});

test("invalid and superseded review links never fall back to a different result", () => {
  assert.equal(reviewTarget([original], 12, "C", 8), undefined);
  assert.equal(reviewTarget([original], 2, "B", 8), undefined);
  assert.equal(reviewTarget([original], 2, "C", 9), undefined);
  assert.equal(reviewTarget([{ ...original, status: "failed" }], 2, "C", 8), undefined);
  const hidden = { ...original, labels: [{ ...label, final_label: null, superseded: true }] };
  assert.equal(reviewTarget([hidden], 2, "C", 8), undefined);
});
