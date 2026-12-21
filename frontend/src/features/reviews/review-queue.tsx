"use client";

import { ArrowRight, Info } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { CONFIGS, LABELS } from "@/components/domain/labels";
import { EmptyState } from "@/components/domain/empty-state";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { PageSkeleton } from "@/components/domain/route-states";
import { LabelPill, ScenarioBadge } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { ApiError } from "@/lib/api/client";
import { useReviewQueue, useWorkspace, type QueueItem, type ReviewState } from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

import { ModeTag } from "../investigations/recommendation";
import { ReviewState as ReviewPill } from "./review-panel";

const STATES: { value: ReviewState; label: string }[] = [
  { value: "pending", label: "Pending" },
  { value: "reviewed", label: "Reviewed" },
  { value: "all", label: "All" },
];

/**
 * The workspace's recommendations awaiting a human decision: the latest successful run of each
 * configuration on each invoice. Reviewing happens on the investigation screen, beside the
 * evidence; this list only finds the work.
 */
export function ReviewQueueView({ workspaceId }: { workspaceId: number }) {
  const workspace = useWorkspace(workspaceId);
  const [state, setState] = useState<ReviewState>("pending");
  const queue = useReviewQueue(workspaceId, state);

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
  const counts = queue.data ? { pending: queue.data.pending, reviewed: queue.data.reviewed } : null;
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
            / Review
          </>
        }
        title="Review queue"
        description="Recommendations from each configuration's latest successful run, awaiting a human decision. Reviews are simulated: they are recorded with provenance and change nothing."
      />
      <div className="space-y-3 p-6">
        <div className="flex flex-wrap items-center gap-3">
          <div role="radiogroup" aria-label="Review state" className="inline-flex rounded-md border bg-surface p-0.5">
            {STATES.map((option) => (
              <button
                key={option.value}
                type="button"
                role="radio"
                aria-checked={state === option.value}
                onClick={() => setState(option.value)}
                className="rounded px-2.5 py-1 text-xs font-medium text-muted-foreground aria-checked:bg-accent aria-checked:text-accent-foreground"
              >
                {option.label}
                {counts && option.value !== "all" && <span className="num ml-1">{counts[option.value]}</span>}
              </button>
            ))}
          </div>
          <p className="flex items-center gap-1 text-xs text-muted-foreground">
            <Info className="size-3.5" aria-hidden /> A superseded exception has no recommendation, so it is not listed.
          </p>
        </div>
        {queue.error ? (
          <ProblemAlert error={queue.error} onRetry={() => queue.refetch()} />
        ) : queue.isPending ? (
          <div className="h-40 animate-pulse rounded-md border bg-surface" aria-label="Loading the queue" />
        ) : queue.data.items.length === 0 ? (
          <Empty state={state} total={queue.data.pending + queue.data.reviewed} workspaceId={workspaceId} />
        ) : (
          <QueueTable items={queue.data.items} workspaceId={workspaceId} />
        )}
      </div>
    </>
  );
}

function Empty({ state, total, workspaceId }: { state: ReviewState; total: number; workspaceId: number }) {
  if (total === 0)
    return (
      <EmptyState
        title="Nothing to review yet"
        action={
          <Button asChild size="sm">
            <Link href={`/w/${workspaceId}/invoices`}>Open the invoices</Link>
          </Button>
        }
      >
        Investigate an invoice routed to exceptions: each configuration&apos;s recommendations appear here for review.
      </EmptyState>
    );
  return (
    <EmptyState title={state === "pending" ? "Nothing pending" : "No review recorded yet"}>
      {state === "pending" ? "Every recommendation here has a review." : "Recorded reviews appear here, newest first."}
    </EmptyState>
  );
}

function QueueTable({ items, workspaceId }: { items: QueueItem[]; workspaceId: number }) {
  return (
    <div className="overflow-x-auto rounded-md border bg-surface">
      <Table>
        <TableHeader>
          <TableRow>
            <TableHead>Invoice</TableHead>
            <TableHead>Exception</TableHead>
            <TableHead>Configuration</TableHead>
            <TableHead>Recommendation</TableHead>
            <TableHead>Review</TableHead>
            <TableHead className="w-24" />
          </TableRow>
        </TableHeader>
        <TableBody>
          {items.map((item) => (
            <TableRow key={item.recommendation_id}>
              <TableCell className="align-top">
                <Link href={`/w/${workspaceId}/invoices/${item.invoice_id}`} className="font-medium text-primary hover:underline">
                  {item.invoice_number}
                </Link>
                <div className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{item.supplier_name}</div>
              </TableCell>
              <TableCell className="align-top">
                <ScenarioBadge scenario={item.scenario} />
                <div className="num mt-1 text-[11px] text-muted-foreground">#{item.exception_id}</div>
              </TableCell>
              <TableCell className="space-y-1 align-top">
                <div className="text-[13px]">
                  <span className="num mr-1 font-semibold">{item.config}</span>
                  {CONFIGS[item.config].name}
                </div>
                <ModeTag mode={item.mode} config={item.config} />
              </TableCell>
              <TableCell className="space-y-1 align-top">
                <LabelPill label={item.final_label} />
                {item.raw_label && item.raw_label !== item.final_label && (
                  <div className="text-[11px] text-muted-foreground">proposed {LABELS[item.raw_label]}</div>
                )}
              </TableCell>
              <TableCell className="space-y-1 align-top">
                <ReviewPill review={item.review} />
                {item.review && (
                  <div className="text-[11px] text-muted-foreground">
                    {formatDateTime(item.review.created_at)}
                    {item.review_count > 1 && ` · ${item.review_count} reviews`}
                  </div>
                )}
              </TableCell>
              <TableCell className="text-right align-top">
                <Button asChild size="xs" variant={item.review ? "outline" : "default"}>
                  <Link
                    href={`/w/${workspaceId}/invoices/${item.invoice_id}/investigation?exception=${item.exception_id}&config=${item.config}&run=${item.run_id}`}
                  >
                    {item.review ? "Open" : "Review"} <ArrowRight aria-hidden />
                  </Link>
                </Button>
              </TableCell>
            </TableRow>
          ))}
        </TableBody>
      </Table>
    </div>
  );
}
