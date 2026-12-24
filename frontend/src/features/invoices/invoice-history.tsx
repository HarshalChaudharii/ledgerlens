"use client";

import { FileText, History, Loader2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { Amount } from "@/components/domain/amount";
import { EmptyState } from "@/components/domain/empty-state";
import { DISPOSITION_LABELS, SCENARIO_LABELS, SCENARIOS, type Scenario } from "@/components/domain/labels";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { PageSkeleton } from "@/components/domain/route-states";
import { RoutePill, ScenarioBadge, StatusPill } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { useInvoices, useWorkspace, type InvoiceFilters, type InvoiceSummary, type Route } from "@/lib/api/hooks";
import { formatDate } from "@/lib/format";

const ROUTE_FILTERS: { value: Route | undefined; label: string }[] = [
  { value: undefined, label: "All" },
  { value: "clear", label: "Clear" },
  { value: "exceptions", label: "Exceptions" },
  { value: "manual_review", label: "Manual review" },
];

export function InvoiceHistory({ workspaceId }: { workspaceId: number }) {
  const workspace = useWorkspace(workspaceId);
  const [filters, setFilters] = useState<InvoiceFilters>({});
  const invoices = useInvoices(workspaceId, filters);

  if (workspace.isPending) return <PageSkeleton />;
  if (workspace.error) {
    const missing = workspace.error instanceof ApiError && workspace.error.code === "not_found";
    return (
      <div className="p-6">
        <ProblemAlert
          error={workspace.error}
          title={missing ? "Workspace not found" : undefined}
          onRetry={missing ? undefined : () => workspace.refetch()}
        />
      </div>
    );
  }
  const items = invoices.data?.pages.flatMap((page) => page.items) ?? [];
  const pageFailed = invoices.isFetchNextPageError;
  const filtered = filters.route !== undefined || filters.scenario !== undefined;

  return (
    <>
      <PageHeader
        eyebrow={
          <>
            <Link href="/cases" className="hover:underline">
              Cases
            </Link>{" "}
            /{" "}
            <Link href={`/w/${workspaceId}`} className="hover:underline">
              {workspace.data.title}
            </Link>{" "}
            / Invoices
          </>
        }
        title="Invoice history"
        description={
          workspace.data.as_of
            ? `This workspace's invoices, matched as of ${formatDate(workspace.data.as_of)}. Routes and exceptions come from deterministic matching.`
            : "Migrated records. Route and exception filters only apply to documents accepted in the demo."
        }
      />
      <div className="space-y-3 p-6">
        <div className="flex flex-wrap items-center gap-3" role="group" aria-label="Filters">
          <div role="radiogroup" aria-label="Route" className="inline-flex rounded-md border bg-surface p-0.5">
            {ROUTE_FILTERS.map((option) => (
              <button
                key={option.label}
                type="button"
                role="radio"
                aria-checked={filters.route === option.value}
                onClick={() => setFilters((f) => ({ ...f, route: option.value }))}
                className="rounded px-2.5 py-1 text-xs font-medium text-muted-foreground aria-checked:bg-accent aria-checked:text-accent-foreground"
              >
                {option.label}
              </button>
            ))}
          </div>
          <label className="inline-flex items-center gap-2 text-xs text-muted-foreground">
            Exception
            <select
              value={filters.scenario ?? ""}
              onChange={(e) =>
                setFilters((f) => ({ ...f, scenario: (e.target.value || undefined) as Scenario | undefined }))
              }
              className="h-7 rounded-md border bg-surface px-2 text-xs text-foreground"
            >
              <option value="">Any</option>
              {SCENARIOS.map((s) => (
                <option key={s} value={s}>
                  {SCENARIO_LABELS[s]}
                </option>
              ))}
            </select>
          </label>
          {filtered && (
            <Button variant="ghost" size="xs" onClick={() => setFilters({})}>
              Clear filters
            </Button>
          )}
          <span className="ml-auto text-xs text-muted-foreground" aria-live="polite">
            {invoices.data && `${items.length}${invoices.hasNextPage ? "+" : ""} shown`}
          </span>
        </div>

        {invoices.error && !pageFailed ? (
          <ProblemAlert error={invoices.error} onRetry={() => invoices.refetch()} />
        ) : invoices.isPending ? (
          <div className="h-40 animate-pulse rounded-md border bg-surface" aria-label="Loading invoices" />
        ) : items.length === 0 ? (
          filtered ? (
            <EmptyState title="No invoice matches these filters">
              Filters apply to invoices accepted in this workspace; case history has no route.
            </EmptyState>
          ) : (
            <EmptyState
              title="No invoices yet"
              action={
                <Button asChild size="sm">
                  <Link href={`/w/${workspaceId}`}>Add the sample PDF</Link>
                </Button>
              }
            >
              Add the case&apos;s invoice PDF, extract it and accept it: it appears here with its match result.
            </EmptyState>
          )
        ) : (
          <InvoiceTable items={items} workspaceId={workspaceId} />
        )}

        {pageFailed ? (
          <ProblemAlert
            title="Could not load the next page"
            error={invoices.error}
            onRetry={() => invoices.fetchNextPage()}
          />
        ) : invoices.hasNextPage && (
          <Button variant="outline" size="sm" disabled={invoices.isFetchingNextPage} onClick={() => invoices.fetchNextPage()}>
            {invoices.isFetchingNextPage && <Loader2 className="animate-spin" aria-hidden />}
            Load more
          </Button>
        )}
      </div>
    </>
  );
}

function InvoiceTable({ items, workspaceId }: { items: InvoiceSummary[]; workspaceId: number }) {
  const router = useRouter();
  return (
    <div className="rounded-md border bg-surface">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Invoice</TableHead>
            <TableHead>Supplier</TableHead>
            <TableHead>PO</TableHead>
            <TableHead>Date</TableHead>
            <TableHead className="text-right">Total</TableHead>
            <TableHead>Route</TableHead>
            <TableHead>Exceptions</TableHead>
            <TableHead>Source</TableHead>
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((invoice) => {
            const href = `/w/${workspaceId}/invoices/${invoice.id}`;
            return (
              <TableRow
                key={invoice.id}
                className="cursor-pointer"
                onClick={(e) => {
                  if (!(e.target as HTMLElement).closest("a")) router.push(href);
                }}
              >
                <TableCell>
                  <Link href={href} className="font-medium text-primary hover:underline">
                    {invoice.invoice_number}
                  </Link>
                  <span className="num ml-1.5 text-xs text-muted-foreground">#{invoice.id}</span>
                </TableCell>
                <TableCell className="max-w-56 truncate" title={invoice.supplier_name}>
                  {invoice.supplier_name}
                </TableCell>
                <TableCell className="num text-xs">{invoice.po_ref}</TableCell>
                <TableCell className="whitespace-nowrap text-muted-foreground">{formatDate(invoice.invoice_date)}</TableCell>
                <TableCell className="text-right">
                  <Amount value={invoice.total} />
                </TableCell>
                <TableCell>
                  {invoice.outcome ? (
                    <RoutePill route={invoice.outcome.route} />
                  ) : (
                    <StatusPill tone="neutral" icon={History} label={`${invoice.origin === "legacy" ? "Migrated" : "History"} · ${DISPOSITION_LABELS[invoice.disposition]}`} />
                  )}
                </TableCell>
                <TableCell>
                  {invoice.exceptions.length ? (
                    <span className="flex flex-wrap gap-1">
                      {invoice.exceptions.map((e) => (
                        <ScenarioBadge key={e.id} scenario={e.scenario} />
                      ))}
                    </span>
                  ) : (
                    <span className="text-muted-foreground">—</span>
                  )}
                </TableCell>
                <TableCell className="text-xs text-muted-foreground">
                  {invoice.document_id !== null ? (
                    <Link
                      href={`/w/${workspaceId}/documents/${invoice.document_id}`}
                      className="inline-flex items-center gap-1 text-primary hover:underline"
                    >
                      <FileText className="size-3.5" aria-hidden /> Document
                    </Link>
                  ) : (
                    invoice.origin === "legacy" ? "Migrated" : "Case history"
                  )}
                </TableCell>
              </TableRow>
            );
          })}
        </TableBody>
      </Table>
    </div>
  );
}
