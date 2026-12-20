"use client";

import { AlertTriangle, CheckCircle2 } from "lucide-react";

import { cn } from "cn";

import { Amount } from "@/components/domain/amount";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { ScenarioBadge, StatusPill } from "@/components/domain/status";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { useComparison, type Comparison } from "@/lib/api/hooks";
import { formatAmount, formatDate, isZeroDecimal } from "@/lib/format";

type Row = Comparison["rows"][number];

const FLAGGED = "bg-discrepancy-bg/70 text-discrepancy";

/**
 * The three-way comparison (M7-PLAN §2): invoice, PO revision and goods receipts per invoice
 * line. Amber cells are the line-level exceptions stored by deterministic matching; the
 * values in them are recomputed exactly for display. Colour is never the only signal: each
 * flagged cell also carries an icon and text.
 */
export function ComparisonView({ invoiceId }: { invoiceId: number }) {
  const comparison = useComparison(invoiceId);
  if (comparison.error) return <ProblemAlert error={comparison.error} onRetry={() => comparison.refetch()} />;
  if (!comparison.data) return <div className="h-48 animate-pulse rounded-md border bg-surface" aria-label="Loading comparison" />;
  const data = comparison.data;
  const po = data.purchase_order;
  return (
    <div className="space-y-3">
      <p className="text-[13px] text-muted-foreground">
        {po ? (
          <>
            Against{" "}
            <span className="num text-foreground">
              {po.po_number} rev {po.revision}
            </span>{" "}
            (ordered {formatDate(po.order_date)}).{" "}
            {data.as_of
              ? `Receipts through ${formatDate(data.as_of)} are included.`
              : "Matching date unknown. Only receipt totals saved in exception evidence are shown."}{" "}
            Amber cells indicate stored line exceptions.
          </>
        ) : (
          "No purchase order was matched, so there is nothing to compare line by line: see the reasons above, and the printed lines on the Invoice tab."
        )}
      </p>
      {po && (
        <div className="overflow-x-auto rounded-md border bg-surface">
          <Table className="min-w-[56rem]">
            <TableHeader>
              <TableRow>
                <TableHead className="w-10">#</TableHead>
                <TableHead>Item</TableHead>
                <TableHead className="text-right">Invoice qty × price</TableHead>
                <TableHead className="text-right">PO qty × price</TableHead>
                <TableHead className="text-right">Price difference</TableHead>
                <TableHead className="text-right">Received (net)</TableHead>
                <TableHead>Exceptions</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {data.rows.map((row) => (
                <ComparisonRow key={row.line_index} row={row} />
              ))}
            </TableBody>
          </Table>
        </div>
      )}
      {data.po_lines_not_invoiced.length > 0 && (
        <p className="text-[13px] text-muted-foreground">
          PO lines not on this invoice:{" "}
          {data.po_lines_not_invoiced.map((line) => (
            <span key={line.evidence_id} className="num mr-3 text-xs">
              {line.item_code} ({line.qty} × {formatAmount(line.unit_price)})
            </span>
          ))}
        </p>
      )}
    </div>
  );
}

function ComparisonRow({ row }: { row: Row }) {
  const priceFlag = row.flags.includes("price_discrepancy");
  const quantityFlag = row.flags.includes("quantity_discrepancy");
  return (
    <TableRow className="align-top">
      <TableCell className="num text-muted-foreground">{row.line_index + 1}</TableCell>
      <TableCell>
        <div className="num text-xs font-medium">{row.item_code}</div>
        <div className="max-w-52 truncate text-xs text-muted-foreground" title={row.description}>
          {row.description}
        </div>
      </TableCell>
      <TableCell className="text-right">
        <div className="num">
          {row.invoice.qty} × <span className={cn(priceFlag && "font-semibold text-discrepancy")}>{formatAmount(row.invoice.unit_price)}</span>
        </div>
        <div className="text-xs text-muted-foreground">
          = <Amount value={row.invoice.line_net} />
        </div>
      </TableCell>
      <TableCell className="text-right">
        {row.po ? (
          <>
            <div className="num">
              {row.po.qty} × {formatAmount(row.po.unit_price)}
            </div>
            <div className="num text-[11px] text-muted-foreground">{row.po.evidence_id}</div>
          </>
        ) : (
          <StatusPill tone="danger" icon={AlertTriangle} label="Not on the PO" />
        )}
      </TableCell>
      <TableCell className={cn("text-right", priceFlag && FLAGGED)}>
        {row.price ? (
          <>
            <div className="num inline-flex items-center gap-1">
              {priceFlag && <AlertTriangle className="size-3.5" aria-hidden />}
              {isZeroDecimal(row.price.difference) ? "0.00" : signed(row.price.difference)}
            </div>
            <div className={cn("text-[11px]", priceFlag ? "" : "text-muted-foreground")}>
              {priceFlag ? "exceeds" : "within"} 1% (<span className="num">±{row.price.limit}</span>)
            </div>
          </>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell className={cn("text-right", quantityFlag && FLAGGED)}>
        {!row.received && row.quantity ? (
          <span className="inline-flex items-center gap-1 text-xs">
            <AlertTriangle className="size-3.5" aria-hidden />
            Stored net {row.quantity.net_received} · billed {row.quantity.billed}
          </span>
        ) : row.received ? (
          <>
            <div className="num inline-flex items-center gap-1">
              {quantityFlag && <AlertTriangle className="size-3.5" aria-hidden />}
              {row.received.net_received}
            </div>
            <div className={cn("text-[11px]", quantityFlag ? "" : "text-muted-foreground")}>
              {row.received.receipts.length === 0
                ? "no goods receipt"
                : `${row.received.qty_received} received${row.received.qty_rejected ? `, ${row.received.qty_rejected} rejected` : ""}`}
            </div>
            {row.quantity && (
              <div className="text-[11px]">
                billed <span className="num">{row.quantity.billed}</span>
                {row.quantity.prior_approved_qty > 0 && (
                  <>
                    {" "}
                    (this <span className="num">{row.quantity.this_invoice_qty}</span> + earlier approved{" "}
                    <span className="num">{row.quantity.prior_approved_qty}</span>)
                  </>
                )}{" "}
                &gt; net <span className="num">{row.quantity.net_received}</span>
              </div>
            )}
          </>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </TableCell>
      <TableCell>
        {row.flags.length ? (
          <span className="flex flex-col items-start gap-1">
            {row.flags.map((flag) => (
              <ScenarioBadge key={flag} scenario={flag} />
            ))}
          </span>
        ) : row.po ? (
          <span className="inline-flex items-center gap-1 text-xs text-success">
            <CheckCircle2 className="size-3.5" aria-hidden /> No line exception
          </span>
        ) : (
          <span className="text-muted-foreground">—</span>
        )}
      </TableCell>
    </TableRow>
  );
}

/** "17.00" -> "+17.00", "-0.70" stays: the invoice minus the PO price. */
function signed(value: string): string {
  return value.startsWith("-") ? formatAmount(value) : `+${formatAmount(value)}`;
}
