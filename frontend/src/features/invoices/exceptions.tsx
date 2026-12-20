"use client";

import { Check, Minus, Sparkles, X } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Amount } from "@/components/domain/amount";
import { DISPOSITION_LABELS } from "@/components/domain/labels";
import { ScenarioBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { ExceptionOut, InvoiceDetail } from "@/lib/api/hooks";
import { formatAmount, formatDate } from "@/lib/format";

/** PRODUCT-SPEC §6: the rule each detector applies, in one line. */
const RULES: Record<ExceptionOut["scenario"], string> = {
  price_discrepancy: "|invoice − PO| unit price is more than 1% of the PO price (§6.1).",
  quantity_discrepancy:
    "Billed (this invoice plus earlier approved ones) exceeds net received, with zero tolerance (§6.2).",
  potential_duplicate:
    "Same supplier, and the same normalised invoice number, or the same total within 30 days (§6.3).",
  missing_authorization:
    "No authorization of the current PO revision, visible on the matching date, covers the PO gross (§6.4).",
};

/**
 * Detected exceptions with their deterministic evidence: computed values and record ids only.
 * No label or recommendation here: Investigate opens configurations A, B and C (M7.3).
 */
export function ExceptionList({ invoice }: { invoice: InvoiceDetail }) {
  if (invoice.exceptions.length === 0) {
    return (
      <p className="rounded-md border bg-surface p-4 text-sm text-muted-foreground">
        {!invoice.outcome
          ? "No matching outcome is recorded for this invoice."
          : invoice.outcome.route === "manual_review"
            ? "Manual review is required. No exception was recorded for the checks that could run."
            : "Matching detected no exception on this invoice."}
      </p>
    );
  }
  return (
    <div className="space-y-3">
      {invoice.exceptions.map((exception) => (
        <section key={exception.id} className="rounded-md border bg-surface" aria-labelledby={`exception-${exception.id}`}>
          <header className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
            <span id={`exception-${exception.id}`}>
              <ScenarioBadge scenario={exception.scenario} />
            </span>
            <span className="num text-xs text-muted-foreground">exception #{exception.id}</span>
            <span className="text-xs text-muted-foreground">{RULES[exception.scenario]}</span>
            {invoice.outcome?.route === "exceptions" ? (
              <Button asChild size="xs" variant="outline" className="ml-auto">
                <Link href={`/w/${invoice.workspace_id}/invoices/${invoice.id}/investigation?exception=${exception.id}`}>
                  <Sparkles aria-hidden /> Investigate
                </Link>
              </Button>
            ) : (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span className="ml-auto" tabIndex={0}>
                    <Button size="xs" variant="outline" disabled>
                      <Sparkles aria-hidden /> Investigate
                    </Button>
                  </span>
                </TooltipTrigger>
                <TooltipContent className="max-w-64">
                  Only an invoice routed to exceptions by matching in this workspace is investigated.
                </TooltipContent>
              </Tooltip>
            )}
          </header>
          <div className="overflow-x-auto p-1">
            <Evidence exception={exception} workspaceId={invoice.workspace_id} />
          </div>
        </section>
      ))}
    </div>
  );
}

function Evidence({ exception, workspaceId }: { exception: ExceptionOut; workspaceId: number }) {
  switch (exception.scenario) {
    case "price_discrepancy":
      return (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Line</TableHead>
              <TableHead>Item</TableHead>
              <TableHead className="text-right">PO price</TableHead>
              <TableHead className="text-right">Invoice price</TableHead>
              <TableHead className="text-right">Absolute difference</TableHead>
              <TableHead className="text-right">1% limit</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {exception.evidence.lines.map((line) => (
              <TableRow key={line.line_index}>
                <TableCell className="num">{line.line_index + 1}</TableCell>
                <TableCell className="num text-xs">{line.item_code}</TableCell>
                <TableCell className="text-right">
                  <Amount value={line.po_unit_price} />
                </TableCell>
                <TableCell className="text-right">
                  <Amount value={line.invoice_unit_price} className="font-semibold text-discrepancy" />
                </TableCell>
                <TableCell className="text-right">
                  <Amount value={line.difference} />
                </TableCell>
                <TableCell className="num text-right text-muted-foreground">{line.limit}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <Caption>
            PO <span className="num">{exception.evidence.po_number}</span> rev {exception.evidence.revision}
          </Caption>
        </Table>
      );
    case "quantity_discrepancy":
      return (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Item</TableHead>
              <TableHead className="text-right">PO qty</TableHead>
              <TableHead className="text-right">This invoice</TableHead>
              <TableHead className="text-right">Earlier approved</TableHead>
              <TableHead className="text-right">Billed</TableHead>
              <TableHead className="text-right">Received</TableHead>
              <TableHead className="text-right">Rejected</TableHead>
              <TableHead className="text-right">Net received</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {exception.evidence.lines.map((line) => (
              <TableRow key={line.item_code}>
                <TableCell className="num text-xs">{line.item_code}</TableCell>
                <TableCell className="num text-right">{line.po_qty}</TableCell>
                <TableCell className="num text-right">{line.this_invoice_qty}</TableCell>
                <TableCell className="num text-right">
                  {line.prior_approved_qty}
                  {line.prior_approved_invoices.length > 0 && (
                    <div className="text-[11px]">
                      {line.prior_approved_invoices.map((id) => (
                        <InvoiceLink key={id} id={id} workspaceId={workspaceId} />
                      ))}
                    </div>
                  )}
                </TableCell>
                <TableCell className="num text-right font-semibold text-discrepancy">{line.billed}</TableCell>
                <TableCell className="num text-right">{line.qty_received}</TableCell>
                <TableCell className="num text-right">{line.qty_rejected}</TableCell>
                <TableCell className="num text-right font-semibold">{line.net_received}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <Caption>
            PO <span className="num">{exception.evidence.po_number}</span> rev {exception.evidence.revision} · goods
            receipts{" "}
            {exception.evidence.lines.some((l) => l.goods_receipts.length)
              ? [...new Set(exception.evidence.lines.flatMap((l) => l.goods_receipts))].map((id) => (
                  <span key={id} className="num mr-1">
                    grn:{id}
                  </span>
                ))
              : "none visible"}
          </Caption>
        </Table>
      );
    case "potential_duplicate":
      return (
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Earlier invoice</TableHead>
              <TableHead>Same number</TableHead>
              <TableHead>Same total</TableHead>
              <TableHead className="text-right">Days apart</TableHead>
              <TableHead>Same PO</TableHead>
              <TableHead>Same lines</TableHead>
              <TableHead>Same service period</TableHead>
              <TableHead className="text-right">Totals (earlier · this)</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {exception.evidence.candidates.map((c) => (
              <TableRow key={c.invoice_id}>
                <TableCell>
                  <InvoiceLink id={c.invoice_id} workspaceId={workspaceId} label={c.invoice_number} />
                  <div className="text-[11px] text-muted-foreground">{DISPOSITION_LABELS[c.disposition]}</div>
                </TableCell>
                <TableCell>
                  <Check3 value={c.same_number} />
                </TableCell>
                <TableCell>
                  <Check3 value={c.same_total} />
                </TableCell>
                <TableCell className="num text-right">{c.days_apart}</TableCell>
                <TableCell>
                  <Check3 value={c.same_po} />
                </TableCell>
                <TableCell>
                  <Check3 value={c.same_lines} />
                </TableCell>
                <TableCell>
                  <Check3 value={c.same_service_period} />
                  <div className="text-[11px] text-muted-foreground">
                    {c.service_periods.map((p) => p ?? "none").join(" · ")}
                  </div>
                </TableCell>
                <TableCell className="num text-right text-xs">{c.totals.map(formatAmount).join(" · ")}</TableCell>
              </TableRow>
            ))}
          </TableBody>
          <Caption>Totals are the recomputed (§5) totals; printed totals can differ by rounding.</Caption>
        </Table>
      );
    case "missing_authorization":
      return (
        <div className="space-y-2 p-3 text-[13px]">
          <p>
            PO <span className="num">{exception.evidence.po_number}</span> rev {exception.evidence.revision} has a gross of{" "}
            <Amount value={exception.evidence.po_gross} className="font-semibold" />.
          </p>
          {exception.evidence.authorizations.length === 0 ? (
            <p className="text-muted-foreground">No authorization record of this revision is visible on the matching date.</p>
          ) : (
            <Table>
              <TableHeader>
                <TableRow>
                  <TableHead>Record</TableHead>
                  <TableHead>Approved on</TableHead>
                  <TableHead className="text-right">Approved amount</TableHead>
                  <TableHead>Covers gross</TableHead>
                  <TableHead className="text-right">Approver limit</TableHead>
                  <TableHead>Covers gross</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {exception.evidence.authorizations.map((a) => (
                  <TableRow key={a.authorization_id}>
                    <TableCell className="num text-xs">#{a.authorization_id}</TableCell>
                    <TableCell>{formatDate(a.approved_at)}</TableCell>
                    <TableCell className="text-right">
                      <Amount value={a.approved_amount} />
                    </TableCell>
                    <TableCell>
                      <Check3 value={a.amount_covers_gross} />
                    </TableCell>
                    <TableCell className="text-right">
                      <Amount value={a.approver_limit} />
                    </TableCell>
                    <TableCell>
                      <Check3 value={a.limit_covers_gross} />
                    </TableCell>
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          )}
        </div>
      );
  }
}

function Caption({ children }: { children: ReactNode }) {
  return <caption className="caption-bottom px-3 py-2 text-left text-xs text-muted-foreground">{children}</caption>;
}

/** Yes, no, or unknown (a comparison that could not be made): icon and text, never colour alone. */
function Check3({ value }: { value: boolean | null }) {
  if (value === null)
    return (
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Minus className="size-3.5" aria-hidden /> Unknown
      </span>
    );
  return value ? (
    <span className="inline-flex items-center gap-1 text-xs font-medium">
      <Check className="size-3.5" aria-hidden /> Yes
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
      <X className="size-3.5" aria-hidden /> No
    </span>
  );
}

function InvoiceLink({ id, workspaceId, label }: { id: string; workspaceId: number; label?: string }) {
  return (
    <Link href={`/w/${workspaceId}/invoices/${id}`} className="mr-1.5 text-primary hover:underline">
      {label ?? <span className="num">#{id}</span>}
      {label && <span className="num ml-1 text-[11px] text-muted-foreground">#{id}</span>}
    </Link>
  );
}
