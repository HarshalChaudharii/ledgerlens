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
  const integer = (whole + fraction.slice(0, 2).padEnd(2, "0")).replace(/^0+(?=\d)/, "");
  const decimals = fraction.slice(2).replace(/0+$/, "");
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

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** A calendar date "2026-04-06" -> "06 Apr 2026", from the text: no time zone can shift it. */
export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  const month = match ? MONTHS[Number(match[2]) - 1] : undefined;
  return match && month ? `${match[3]} ${month} ${match[1]}` : value;
}

const DECIMAL_PARTS = /^(-?)0*(\d+?)(?:\.(\d*?)0*)?$/;

/** Two decimal strings with the same value ("1.50" and "1.5"), compared as text, never floats. */
export function sameDecimal(a: string, b: string): boolean {
  const x = DECIMAL_PARTS.exec(a);
  const y = DECIMAL_PARTS.exec(b);
  if (!x || !y) return a === b;
  const key = (m: RegExpExecArray) => {
    const digits = `${m[2]}.${m[3] ?? ""}`;
    return /^0\.$/.test(digits) ? "0." : `${m[1]}${digits}`; // -0 is 0
  };
  return key(x) === key(y);
}

export function isZeroDecimal(value: string): boolean {
  return sameDecimal(value, "0");
}
