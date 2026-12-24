import assert from "node:assert/strict";
import { test } from "node:test";

import { formatAmount, formatBytes, formatDate, formatRate, isZeroDecimal, sameDecimal } from "./format.ts";

test("formatAmount groups Indian-style without touching the digits", () => {
  assert.equal(formatAmount("2134462.59"), "21,34,462.59");
  assert.equal(formatAmount("1234567.50"), "12,34,567.50");
  assert.equal(formatAmount("999.00"), "999.00");
  assert.equal(formatAmount("1000"), "1,000");
  assert.equal(formatAmount("-274997.25"), "-2,74,997.25");
  assert.equal(formatAmount("0.10"), "0.10");
});

test("formatAmount keeps precision a float would lose", () => {
  assert.equal(formatAmount("12345678901234567.89"), "12,34,56,78,90,12,34,567.89");
  assert.equal(formatAmount("0.1000000000000000055511"), "0.1000000000000000055511");
});

test("formatAmount shows missing values as a dash and other text as-is", () => {
  assert.equal(formatAmount(null), "—");
  assert.equal(formatAmount(undefined), "—");
  assert.equal(formatAmount(""), "—");
  assert.equal(formatAmount("12,000"), "12,000");
  assert.equal(formatAmount("abc"), "abc");
});

test("formatRate moves the decimal point instead of multiplying", () => {
  assert.equal(formatRate("0.18"), "18%");
  assert.equal(formatRate("0.05"), "5%");
  assert.equal(formatRate("0.185"), "18.5%");
  assert.equal(formatRate("0.005"), "0.5%");
  assert.equal(formatRate("0.0"), "0%");
  assert.equal(formatRate("1"), "100%");
  assert.equal(formatRate("0.07"), "7%");
  assert.equal(formatRate(null), "—");
  assert.equal(formatRate("x"), "x");
});

test("formatBytes", () => {
  assert.equal(formatBytes(512), "512 B");
  assert.equal(formatBytes(2048), "2.0 KB");
  assert.equal(formatBytes(10 * 1024 * 1024), "10.0 MB");
});

test("formatRate covers every four-place rate between zero and one", () => {
  for (let i = 0; i <= 10_000; i++) {
    assert.equal(formatRate((i / 10_000).toFixed(4)), `${i / 100}%`);
  }
});

test("formatDate reads the calendar date as text, with no time zone", () => {
  assert.equal(formatDate("2026-04-06"), "06 Apr 2026");
  assert.equal(formatDate("2026-12-31"), "31 Dec 2026");
  assert.equal(formatDate(null), "—");
  assert.equal(formatDate("2026-13-01"), "2026-13-01");
  assert.equal(formatDate("06/04/2026"), "06/04/2026");
});

test("sameDecimal compares values, not spellings, without floats", () => {
  assert.equal(sameDecimal("1.50", "1.5"), true);
  assert.equal(sameDecimal("1", "1.00"), true);
  assert.equal(sameDecimal("0100.10", "100.1"), true);
  assert.equal(sameDecimal("-0.00", "0"), true);
  assert.equal(sameDecimal("1.5", "1.05"), false);
  assert.equal(sameDecimal("10", "1"), false);
  assert.equal(sameDecimal("-1.5", "1.5"), false);
  assert.equal(sameDecimal("0.1000000000000000055511", "0.1"), false);
  assert.equal(isZeroDecimal("0.00"), true);
  assert.equal(isZeroDecimal("-0.0"), true);
  assert.equal(isZeroDecimal("0.01"), false);
});
