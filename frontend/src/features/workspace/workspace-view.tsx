"use client";

import { FileStack, FileText, FileUp, Loader2, Sparkles } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useRef } from "react";

import { EmptyState } from "@/components/domain/empty-state";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { PageSkeleton } from "@/components/domain/route-states";
import { Button } from "@/components/ui/button";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api/client";
import {
  useAddSample,
  useDemoCases,
  useMeta,
  useUpload,
  useWorkspace,
  type Workspace,
} from "@/lib/api/hooks";
import { formatBytes, formatDateTime } from "@/lib/format";

const ORIGIN_LABEL = { upload: "Uploaded", sample: "Dataset sample", rendered: "Rendered sample" };

export function WorkspaceView({ workspaceId }: { workspaceId: number }) {
  const { data: workspace, error, isPending, refetch } = useWorkspace(workspaceId);
  if (isPending) return <PageSkeleton />;
  if (error) {
    return (
      <div className="p-6">
        <ProblemAlert
          error={error}
          title={error instanceof ApiError && error.code === "not_found" ? "Workspace not found" : undefined}
          onRetry={error instanceof ApiError && error.code === "not_found" ? undefined : () => refetch()}
        />
      </div>
    );
  }
  return <WorkspaceDetail workspace={workspace} />;
}

function Counts({ workspace }: { workspace: Workspace }) {
  const items: [string, number][] = [
    ["Suppliers", workspace.counts.suppliers],
    ["Purchase orders", workspace.counts.purchase_orders],
    ["Goods receipts", workspace.counts.goods_receipts],
    ["Invoices", workspace.counts.invoices],
    ["Documents", workspace.counts.documents],
  ];
  return (
    <dl className="grid grid-cols-2 divide-x rounded-md border bg-surface sm:grid-cols-5">
      {items.map(([label, value]) => (
        <div key={label} className="px-4 py-3">
          <dt className="text-xs text-muted-foreground">{label}</dt>
          <dd className="num text-lg font-semibold">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

function WorkspaceDetail({ workspace }: { workspace: Workspace }) {
  const router = useRouter();
  const { data: cases } = useDemoCases();
  const { data: meta } = useMeta();
  const sample = useAddSample(workspace.id);
  const upload = useUpload(workspace.id);
  const input = useRef<HTMLInputElement>(null);

  const readOnly = workspace.demo_case_id === null;
  const demoCase = cases?.find((c) => c.id === workspace.demo_case_id);
  const sampleUnavailable = demoCase?.sample_document === "none";
  const open = (documentId: number) => router.push(`/w/${workspace.id}/documents/${documentId}`);
  const maxBytes = meta?.extraction.max_upload_bytes;

  return (
    <>
      <PageHeader
        eyebrow={
          <>
            <Link href="/cases" className="hover:underline">
              Cases
            </Link>{" "}
            / <span className="num">{workspace.demo_case_id ?? "legacy data"}</span>
          </>
        }
        title={workspace.title}
        description={
          workspace.as_of
            ? `Matching runs as of ${workspace.as_of}, against this workspace's data only.`
            : "Data from before workspaces: read-only."
        }
        actions={
          <>
            <Button asChild variant="outline" size="sm">
              <Link href={`/w/${workspace.id}/invoices`}>
                <FileStack aria-hidden /> Invoice history
              </Link>
            </Button>
            {!readOnly && (
              <>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <span tabIndex={sampleUnavailable ? 0 : undefined}>
                      <Button
                        variant="outline"
                        size="sm"
                        disabled={sample.isPending || sampleUnavailable}
                        onClick={() => sample.mutate(undefined, { onSuccess: (d) => open(d.id) })}
                      >
                        {sample.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <Sparkles aria-hidden />}
                        Use sample PDF
                      </Button>
                    </span>
                  </TooltipTrigger>
                  <TooltipContent className="max-w-72">
                    {sampleUnavailable
                      ? "This case's invoice does not fit the demo PDF templates. Upload a PDF instead."
                      : "Adds the case's own invoice PDF to this workspace."}
                  </TooltipContent>
                </Tooltip>
                <Button size="sm" disabled={upload.isPending} onClick={() => input.current?.click()}>
                  {upload.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <FileUp aria-hidden />}
                  Upload PDF
                </Button>
                <input
                  ref={input}
                  type="file"
                  accept="application/pdf,.pdf"
                  className="sr-only"
                  tabIndex={-1}
                  aria-label="Choose a PDF invoice to upload"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    e.target.value = "";
                    if (file) upload.mutate(file, { onSuccess: (d) => open(d.id) });
                  }}
                />
              </>
            )}
          </>
        }
      />
      <div className="space-y-4 p-6">
        <Counts workspace={workspace} />
        {sample.error && <ProblemAlert error={sample.error} title="The sample was not added" />}
        {upload.error && <ProblemAlert error={upload.error} title="The PDF was not uploaded" />}
        <section className="space-y-2" aria-labelledby="documents-title">
          <h2 id="documents-title" className="text-base font-semibold">
            Documents
          </h2>
          {workspace.documents.length === 0 ? (
            <EmptyState title="No documents yet">
              {readOnly
                ? "This workspace is read-only."
                : `Use the case's sample PDF, or upload a PDF invoice${
                    maxBytes ? ` (at most ${formatBytes(maxBytes)}, ${meta?.extraction.max_pages} pages)` : ""
                  }. Then extract and validate it.`}
            </EmptyState>
          ) : (
            <div className="rounded-md border bg-surface">
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>File</TableHead>
                    <TableHead>Origin</TableHead>
                    <TableHead>Added</TableHead>
                    <TableHead className="w-0" />
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {workspace.documents.map((d) => (
                    <TableRow key={d.id}>
                      <TableCell className="font-medium">
                        <span className="inline-flex items-center gap-2">
                          <FileText className="size-4 text-muted-foreground" aria-hidden />
                          {d.filename}
                        </span>
                      </TableCell>
                      <TableCell className="text-muted-foreground">{ORIGIN_LABEL[d.origin]}</TableCell>
                      <TableCell className="text-muted-foreground">{formatDateTime(d.created_at)}</TableCell>
                      <TableCell>
                        <Button asChild size="xs" variant="outline">
                          <Link href={`/w/${workspace.id}/documents/${d.id}`}>Open playground</Link>
                        </Button>
                      </TableCell>
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
