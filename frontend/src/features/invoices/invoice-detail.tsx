"use client";

import { FileText, History, Lock, Sparkles } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { Amount } from "@/components/domain/amount";
import { DISPOSITION_LABELS, REASON_LABELS } from "@/components/domain/labels";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { MatchStatusPill, RoutePill, StatusPill, ValidationStatus } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiError } from "@/lib/api/client";
import { useDocument, useInvoice, useWorkspace, type InvoiceDetail } from "@/lib/api/hooks";
import { formatDate, formatRate, sameDecimal } from "@/lib/format";

import { PdfViewer } from "../playground/pdf-viewer";
import { ComparisonView } from "./comparison";
import { ExceptionList } from "./exceptions";

export function InvoiceDetailView({ workspaceId, invoiceId }: { workspaceId: number; invoiceId: number }) {
  const invoice = useInvoice(invoiceId);
  const workspace = useWorkspace(workspaceId);
  if (invoice.isPending) return <PageSkeleton />;
  if (invoice.error) {
    const missing = invoice.error instanceof ApiError && invoice.error.code === "not_found";
    return (
      <div className="p-6">
        <ProblemAlert
          error={invoice.error}
          title={missing ? "Invoice not found" : undefined}
          onRetry={missing ? undefined : () => invoice.refetch()}
        />
      </div>
    );
  }
  if (invoice.data.workspace_id !== workspaceId) return <InvalidRoute what="invoice in this workspace" />;
  return <Detail invoice={invoice.data} workspaceTitle={workspace.data?.title} />;
}

function Detail({ invoice, workspaceTitle }: { invoice: InvoiceDetail; workspaceTitle?: string }) {
  const ws = invoice.workspace_id;
  const matched = invoice.outcome !== null;
  const legacy = invoice.origin === "legacy";
  return (
    <>
      <PageHeader
        eyebrow={
          <>
            <Link href="/cases" className="hover:underline">
              Cases
            </Link>{" "}
            /{" "}
            <Link href={`/w/${ws}`} className="hover:underline">
              {workspaceTitle ?? `Workspace ${ws}`}
            </Link>{" "}
            /{" "}
            <Link href={`/w/${ws}/invoices`} className="hover:underline">
              Invoices
            </Link>{" "}
            / <span className="num">#{invoice.id}</span>
          </>
        }
        title={invoice.invoice_number}
        description={
          <>
            <span className="[overflow-wrap:anywhere]">{invoice.supplier_name} · PO <span className="num">{invoice.po_ref}</span></span> · {formatDate(invoice.invoice_date)} ·{" "}
            <Amount value={invoice.total} className="text-foreground" />
          </>
        }
        actions={
          <>
            {invoice.outcome ? (
              <>
                <MatchStatusPill status={invoice.outcome.status} />
                <RoutePill route={invoice.outcome.route} />
              </>
            ) : (
              <StatusPill tone="neutral" icon={History} label={`${legacy ? "Migrated" : "Case history"} · ${DISPOSITION_LABELS[invoice.disposition]}`} />
            )}
            {invoice.outcome?.route === "exceptions" && (
              <Button asChild size="sm">
                <Link href={`/w/${ws}/invoices/${invoice.id}/investigation`}>
                  <Sparkles aria-hidden /> Investigate
                </Link>
              </Button>
            )}
            {invoice.source && (
              <Button asChild size="sm" variant="outline">
                <Link href={`/w/${ws}/documents/${invoice.source.document_id}`}>
                  <FileText aria-hidden /> Document
                </Link>
              </Button>
            )}
          </>
        }
      />
      <div className="space-y-4 p-6 [overflow-wrap:anywhere]">
        {legacy && (
          <p className="text-sm text-muted-foreground">
            Migrated invoice. The original document and matching date are unavailable.
          </p>
        )}
        <OutcomeSummary invoice={invoice} />
        <Tabs defaultValue={matched ? "matching" : "invoice"}>
          <TabsList>
            <TabsTrigger value="matching">Matching</TabsTrigger>
            <TabsTrigger value="exceptions">
              Exceptions <span className="num ml-1 text-xs">{invoice.exceptions.length}</span>
            </TabsTrigger>
            <TabsTrigger value="invoice">Invoice</TabsTrigger>
          </TabsList>
          <TabsContent value="matching" className="pt-2">
            {matched ? (
              <ComparisonView invoiceId={invoice.id} />
            ) : (
              <p className="rounded-md border bg-surface p-4 text-sm text-muted-foreground">
                {legacy ? "No match outcome was stored for this invoice."
                  : "This earlier invoice supplies context for matching. It was never matched in this workspace."}
              </p>
            )}
          </TabsContent>
          <TabsContent value="exceptions" className="pt-2">
            <ExceptionList invoice={invoice} />
          </TabsContent>
          <TabsContent value="invoice" className="pt-2">
            <InvoiceContent invoice={invoice} />
          </TabsContent>
        </Tabs>
      </div>
    </>
  );
}

function OutcomeSummary({ invoice }: { invoice: InvoiceDetail }) {
  const outcome = invoice.outcome;
  const items: [string, ReactNode][] = [
    [
      "Supplier (resolved)",
      invoice.supplier ? (
        <>
          {invoice.supplier.name}
          {invoice.supplier.tax_id && (
            <span className="num ml-1 text-xs text-muted-foreground">{invoice.supplier.tax_id}</span>
          )}
        </>
      ) : (
        <span className="text-muted-foreground">Not resolved</span>
      ),
    ],
    [
      "Purchase order",
      outcome?.purchase_order ? (
        <span className="num">
          {outcome.purchase_order.po_number} rev {outcome.purchase_order.revision}
          <span className="ml-1 font-sans text-xs text-muted-foreground">
            ordered {formatDate(outcome.purchase_order.order_date)}
          </span>
        </span>
      ) : (
        <span className="text-muted-foreground">{outcome ? "Not matched" : "—"}</span>
      ),
    ],
    ["Matching date", invoice.as_of ? formatDate(invoice.as_of) : "—"],
    ["Arithmetic (§5)", <ValidationStatus key="v" status={invoice.validation.status} />],
  ];
  return (
    <section aria-label="Match outcome" className="rounded-md border bg-surface">
      <dl className="grid grid-cols-1 divide-y sm:grid-cols-2 sm:divide-y-0 lg:grid-cols-4 lg:divide-x">
        {items.map(([label, value]) => (
          <div key={label} className="space-y-1 px-4 py-3">
            <dt className="text-xs text-muted-foreground">{label}</dt>
            <dd className="text-[13px]">{value}</dd>
          </div>
        ))}
      </dl>
      {outcome && outcome.reasons.length > 0 && (
        <div className="border-t bg-danger-bg/40 px-4 py-3 text-[13px]">
          <p className="font-medium">Manual review because:</p>
          <ul className="mt-1 list-disc space-y-0.5 pl-5">
            {outcome.reasons.map((reason) => (
              <li key={reason}>
                {REASON_LABELS[reason] ?? reason}
                {reason === "unmatched_item_codes" && (
                  <span className="num ml-1 text-xs">({outcome.unmatched_items.join(", ")})</span>
                )}
                {reason === "supplier_conflict" && outcome.supplier_candidate && (
                  <span className="ml-1 text-xs text-muted-foreground">
                    ({outcome.supplier_candidate.name}, recorded tax id{" "}
                    <span className="num">{outcome.supplier_candidate.tax_id ?? "none"}</span>; printed{" "}
                    <span className="num">{invoice.supplier_tax_id ?? "none"}</span>)
                  </span>
                )}
              </li>
            ))}
          </ul>
          {outcome.route === "manual_review" && invoice.exceptions.length > 0 && (
            <p className="mt-1 text-xs text-muted-foreground">Detected exceptions are kept and listed, whatever the route.</p>
          )}
        </div>
      )}
    </section>
  );
}

function InvoiceContent({ invoice }: { invoice: InvoiceDetail }) {
  const recomputed = invoice.validation.recomputed;
  const edited = new Set(invoice.source?.edited_fields ?? []);
  const manual = edited.has("*");
  const linesChanged = edited.has("lines.length");
  const mark = (path: string) =>
    edited.has(path) ? (
      <span className="ml-1 rounded bg-accent px-1 text-[10px] font-medium text-accent-foreground" title="Corrected by the reviewer">
        edited
      </span>
    ) : null;
  const fields: [string, string, string | null][] = [
    ["invoice_number", "Invoice number", invoice.invoice_number],
    ["invoice_date", "Invoice date", formatDate(invoice.invoice_date)],
    ["supplier_name", "Supplier name", invoice.supplier_name],
    ["supplier_tax_id", "Supplier tax ID", invoice.supplier_tax_id],
    ["po_ref", "PO reference", invoice.po_ref],
    ["service_period", "Service period", invoice.service_period],
  ];
  const content = (
    <div className="min-w-0 space-y-4">
      {invoice.source && (
        <p className="text-xs text-muted-foreground">
          <Lock className="mr-1 inline size-3 align-[-2px]" aria-hidden />
          Stored as accepted from extraction <span className="num">#{invoice.source.extraction_id}</span> (
          {invoice.source.extractor}, {invoice.source.extraction_mode})
          {manual
            ? ". A reviewer entered the whole invoice after extraction failed validation."
            : edited.size > 0
              ? ". Edited fields show differences from the extraction."
              : "."}
          {linesChanged && " The line count changed. Compare rows by item against the PDF."}
        </p>
      )}
      <dl className="grid grid-cols-1 gap-x-6 gap-y-2 rounded-md border bg-surface p-4 text-[13px] sm:grid-cols-2">
        {fields.map(([key, label, value]) => (
          <div key={key}>
            <dt className="text-xs text-muted-foreground">
              {label}
              {mark(key)}
            </dt>
            <dd className={value ? "" : "text-muted-foreground"}>{value ?? "—"}</dd>
          </div>
        ))}
      </dl>
      <div className="rounded-md border bg-surface">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead>Item</TableHead>
              <TableHead>Description</TableHead>
              <TableHead className="text-right">Qty</TableHead>
              <TableHead className="text-right">Unit price</TableHead>
              <TableHead className="text-right">Rate</TableHead>
              <TableHead className="text-right">Net</TableHead>
              <TableHead className="text-right">Line tax</TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {invoice.lines.map((line, i) => (
              <TableRow key={i}>
                <TableCell className="num text-xs">
                  {line.item_code}
                  {mark(`lines[${i}].item_code`)}
                </TableCell>
                <TableCell>
                  {line.description}
                  {mark(`lines[${i}].description`)}
                </TableCell>
                <TableCell className="num text-right">
                  {line.qty}
                  {mark(`lines[${i}].qty`)}
                </TableCell>
                <TableCell className="text-right">
                  <Amount value={line.unit_price} />
                  {mark(`lines[${i}].unit_price`)}
                </TableCell>
                <TableCell className="num text-right">
                  {formatRate(line.tax_rate)}
                  {mark(`lines[${i}].tax_rate`)}
                </TableCell>
                <TableCell className="text-right">
                  <Amount value={line.line_net} />
                  {mark(`lines[${i}].line_net`)}
                  {recomputed?.lines[i] && !sameDecimal(recomputed.lines[i].line_net, line.line_net) && (
                    <div className="num text-[11px] text-danger">recomputed {recomputed.lines[i].line_net}</div>
                  )}
                </TableCell>
                <TableCell className="text-right">
                  <Amount value={line.line_tax} />
                  {mark(`lines[${i}].line_tax`)}
                  {recomputed?.lines[i] && (line.line_tax === null || !sameDecimal(recomputed.lines[i].line_tax, line.line_tax)) && (
                    <div className={line.line_tax === null ? "text-xs text-muted-foreground" : "text-xs text-danger"}>
                      recomputed {recomputed.lines[i].line_tax}
                    </div>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
        <dl className="ml-auto grid w-full max-w-sm grid-cols-[1fr_auto] gap-x-4 gap-y-1 border-t px-4 py-3 text-[13px]">
          {(["subtotal", "tax_total", "total"] as const).map((key) => (
            <div key={key} className="contents">
              <dt className="text-muted-foreground">
                {{ subtotal: "Subtotal", tax_total: "Tax total", total: "Total" }[key]}
                {mark(key)}
              </dt>
              <dd className="text-right">
                <Amount value={invoice[key]} className={key === "total" ? "font-semibold" : undefined} />
                {recomputed && !sameDecimal(recomputed[key], invoice[key]) && (
                  <div className="num text-[11px] text-danger">recomputed {recomputed[key]}</div>
                )}
              </dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="flex flex-wrap items-center gap-2 text-[13px]">
        <ValidationStatus status={invoice.validation.status} />
        {invoice.validation.issues.map((issue, i) => (
          <span key={i} className="text-muted-foreground">
            {issue.line_index != null && `Line ${issue.line_index + 1} · `}
            {issue.message}
          </span>
        ))}
      </div>
      {(invoice.notes || edited.has("notes")) && (
        <div className="rounded-md border bg-surface p-3 text-[13px]">
          <p className="text-xs text-muted-foreground">
            Notes · untrusted text ignored by matching{mark("notes")}
          </p>
          <p className="mt-1 whitespace-pre-wrap">{invoice.notes || "Cleared by the reviewer"}</p>
        </div>
      )}
    </div>
  );
  if (!invoice.source) return content;
  return (
    <div className="grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
      <SourcePdf documentId={invoice.source.document_id} />
      {content}
    </div>
  );
}

function SourcePdf({ documentId }: { documentId: number }) {
  const document = useDocument(documentId);
  if (document.error) return <ProblemAlert error={document.error} title="The document could not be loaded" />;
  if (!document.data) return <div className="h-[32rem] animate-pulse rounded-md border bg-surface" />;
  return (
    <div className="h-[70svh] overflow-hidden rounded-md border">
      <PdfViewer
        fileUrl={document.data.file_url}
        pageSizes={document.data.page_sizes}
        highlights={[]}
        label={null}
        hint="The accepted document"
      />
    </div>
  );
}
