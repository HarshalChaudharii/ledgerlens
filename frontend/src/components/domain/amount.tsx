import { cn } from "cn";

import { formatAmount } from "@/lib/format";

/** An INR amount from a decimal string: monospaced, tabular figures, never a float. */
export function Amount({ value, className }: { value: string | null | undefined; className?: string }) {
  return <span className={cn("num", className)}>{formatAmount(value)}</span>;
}
