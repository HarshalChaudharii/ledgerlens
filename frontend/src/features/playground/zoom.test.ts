import assert from "node:assert/strict";
import { test } from "node:test";

import { fitZoom } from "./zoom.ts";

const A4 = 595;

test("a page opens at 100% when it fits, never larger", () => {
  assert.equal(fitZoom(1200, A4), 1);
  assert.equal(fitZoom(600, A4), 1);
});

test("a narrow panel opens at the largest zoom that fits", () => {
  assert.equal(fitZoom(500, A4), 0.75);
  assert.equal(fitZoom(330, A4), 0.5);
  assert.equal(fitZoom(200, A4), 0.5); // nothing fits: the smallest zoom, then scroll
});

test("nothing measured yet keeps 100%", () => {
  assert.equal(fitZoom(0, A4), 1);
  assert.equal(fitZoom(800, undefined), 1);
});
