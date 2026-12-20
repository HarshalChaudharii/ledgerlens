/**
 * Display formatting. Amounts arrive as decimal strings and are formatted as strings: they are
 * never parsed into JavaScript numbers, so no float rounding can change a displayed amount.
 */

const DECIMAL = /^(-?)(\d+)(?:\.(\d+))?$/;

/** INR with Indian digit grouping: "1234567.50" -> "12,34,567.50". Other text is returned as-is. */
export function formatAmount(value: string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "—";
  const match = DECIMAL.exec(value);
  if (!match) return value;
  const [, sign, whole, fraction] = match;
  const last3 = whole.slice(-3);
  const rest = whole.slice(0, -3).replace(/\B(?=(\d{2})+(?!\d))/g, ",");
  const grouped = rest ? `${rest},${last3}` : last3;
  return `${sign}${grouped}${fraction !== undefined ? `.${fraction}` : ""}`;
}

/** A tax rate as a percentage, by moving the decimal point: "0.18" -> "18%". */
export function formatRate(value: string | null | undefined): string {
  if (!value) return "—";
  const match = DECIMAL.exec(value);
  if (!match) return value;
  const [, sign, whole, fraction = ""] = match;
  const digits = (whole + fraction.padEnd(2, "0")).replace(/^0+(?=\d)/, "");
  const point = digits.length - (fraction.length > 2 ? fraction.length - 2 : 0);
  const integer = digits.slice(0, point) || "0";
  const decimals = digits.slice(point).replace(/0+$/, "");
  return `${sign}${integer}${decimals ? `.${decimals}` : ""}%`;
}

/** USD cost, as given: "0.0002" -> "$0.0002". */
export function formatUsd(value: string): string {
  return `$${value}`;
}

const DATE_TIME = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
  timeStyle: "short",
});

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : DATE_TIME.format(date);
}

export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}
