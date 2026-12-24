"use client";

import { useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Loader2, Play, RotateCw, WifiOff } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useState } from "react";

import { cn } from "cn";

import { EmptyState } from "@/components/domain/empty-state";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { JobStatusPill, ValidationStatus } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api/client";
import {
  isTerminal,
  keys,
  useAccept,
  useDocument,
  useExtraction,
  useJob,
  useStartExtraction,
  type DocumentRecord,
  type ExtractionMode,
  type Job,
} from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

import type { Draft } from "./draft";
import { ExtractionEditor } from "./extraction-editor";
import { PdfViewer, type Box } from "./pdf-viewer";

type OfflineMode = Exclude<ExtractionMode, "live">;

const MODES: { value: ExtractionMode; label: string; help: string }[] = [
  { value: "rules", label: "Rules v2", help: "The deterministic M2 extractor: text layer, or OCR. Offline, free." },
  {
    value: "recorded",
    label: "Recorded",
    help: "The verified gpt-6-luna output recorded by the M2 development run for this exact file. Not charged.",
  },
  { value: "live", label: "Live", help: "Paid live AI is disabled in this interface (M7.1)." },
];

export function Playground({ workspaceId, documentId }: { workspaceId: number; documentId: number }) {
  const { data: document, error, isPending, refetch } = useDocument(documentId);
  if (isPending) return <PageSkeleton />;
  if (error) {
    const missing = error instanceof ApiError && error.code === "not_found";
    return (
      <div className="p-6">
        <ProblemAlert
          error={error}
          title={missing ? "Document not found" : undefined}
          onRetry={missing ? undefined : () => refetch()}
        />
      </div>
    );
  }
  if (document.workspace_id !== workspaceId) return <InvalidRoute what="document in this workspace" />;
  return <DocumentPlayground key={document.id} document={document} />;
}

function DocumentPlayground({ document }: { document: DocumentRecord }) {
  const available = document.extraction_modes.filter((m): m is OfflineMode => m !== "live");
  const [mode, setMode] = useState<OfflineMode>(available.includes("recorded") ? "recorded" : "rules");
  const [jobId, setJobId] = useState<number | null>(document.jobs[0]?.id ?? null);
  const [chosen, setChosen] = useState<number | null>(null); // a run the user picked
  const [following, setFollowing] = useState(false); // show the watched job's result when done
  const [selection, setSelection] = useState<{ id: number; path: string; label: string; source?: string } | null>(null);
  const [edit, setEdit] = useState<{ id: number; value: Draft } | null>(null);
  const accept = useAccept(document.id, document.workspace_id);
  const acceptedRun = document.extractions.find((run) => run.accepted_invoice_id !== null);

  const start = useStartExtraction(document.id);
  const job = useJob(jobId);
  const finished = job.data && job.data.status === "succeeded" ? job.data.result_id : null;
  const extractionId =
    (following ? finished : null) ?? chosen ?? document.extractions[0]?.id ?? null;
  const extraction = useExtraction(extractionId);
  const invoiceId = accept.data?.invoice_id ?? acceptedRun?.accepted_invoice_id ?? extraction.data?.accepted_invoice_id ?? null;
  const unsaved = edit !== null && invoiceId === null;
  const lockRun = unsaved || accept.isPending;

  // When the job being watched finishes, refresh the document's list of runs.
  const client = useQueryClient();
  const settled = job.data && isTerminal(job.data) ? job.data.id : null;
  useEffect(() => {
    if (settled !== null) void client.invalidateQueries({ queryKey: keys.document(document.id) });
  }, [settled, client, document.id]);

  const run = () =>
    start.mutate(mode, {
      onSuccess: (started) => {
        setJobId(started.id);
        setFollowing(true);
      },
      onError: (failure) => {
        // Already running: follow that job instead of starting another.
        if (failure instanceof ApiError && failure.code === "job_in_progress" && failure.problem.job_id) {
          setJobId(failure.problem.job_id);
          setFollowing(true);
        }
      },
    });

  const select = useCallback((path: string, label: string, source?: string) => {
    if (extractionId !== null) setSelection({ id: extractionId, path, label, source });
  }, [extractionId]);
  const selected = selection?.id === extractionId ? selection : null;
  const highlights: Box[] = useMemo(() => {
    return extraction.data?.locations[selected?.source ?? ""] ?? [];
  }, [extraction.data, selected]);

  const running = job.data !== undefined && !isTerminal(job.data);
  const switching = start.isPending || running || (jobId !== null && job.isPending);

  return (
    <div className="flex flex-col lg:h-[calc(100svh-48px)]">
      <PageHeader
        eyebrow={
          <>
            <Link href="/cases" className="hover:underline">
              Cases
            </Link>{" "}
            /{" "}
            <Link href={`/w/${document.workspace_id}`} className="hover:underline">
              Workspace {document.workspace_id}
            </Link>{" "}
            / Extraction playground
          </>
        }
        title={document.filename}
        description={`${document.pages} page${document.pages === 1 ? "" : "s"} · added ${formatDateTime(document.created_at)}`}
        actions={
          <>
            <ModeSelector value={mode} available={available} onChange={setMode} />
            <Button size="sm" onClick={run} disabled={switching || lockRun}>
              {start.isPending || running ? (
                <Loader2 className="animate-spin" aria-hidden />
              ) : document.extractions.length ? (
                <RotateCw aria-hidden />
              ) : (
                <Play aria-hidden />
              )}
              Extract
            </Button>
          </>
        }
      />
      {job.error ? (
        <ProblemAlert error={job.error} title="Could not refresh the extraction job" onRetry={() => job.refetch()} />
      ) : (
        <JobBanner job={job.data} startError={start.error} shown={extraction.data?.id} />
      )}
      {unsaved && !accept.isPending && (
        <p className="border-b bg-muted px-6 py-1 text-xs">Accept or discard your edits before switching runs.</p>
      )}
      <div className="grid min-h-0 grid-cols-1 lg:flex-1 lg:grid-cols-[minmax(0,11fr)_minmax(0,9fr)]">
        <div className="h-[55svh] min-w-0 border-b lg:h-auto lg:min-h-0 lg:border-r lg:border-b-0">
          <PdfViewer
            fileUrl={document.file_url}
            pageSizes={document.page_sizes}
            highlights={highlights}
            label={selected?.label ?? null}
          />
        </div>
        <div className="flex min-h-0 min-w-0 flex-col bg-surface">
          {document.extractions.length > 1 && (
            <RunPicker
              document={document}
              value={extractionId}
              disabled={lockRun || switching}
              onChange={(id) => {
                setSelection(null);
                setChosen(id);
                setFollowing(false);
              }}
            />
          )}
          {/* relative: the field panel's sr-only labels are positioned against this scroller, not the page. */}
          <div className="relative min-h-0 lg:flex-1 lg:overflow-y-auto">
            {extractionId === null ? (
              <div className="p-4">
                <EmptyState title="Not extracted yet">
                  Choose a mode and press Extract. Rules v2 reads the PDF text layer (or OCR);
                  Recorded replays the verified M2 gpt-6-luna run for this exact file.
                </EmptyState>
              </div>
            ) : extraction.isPending ? (
              <div className="p-4 text-sm text-muted-foreground" role="status">
                Loading the extraction…
              </div>
            ) : extraction.error ? (
              <div className="p-4">
                <ProblemAlert error={extraction.error} onRetry={() => extraction.refetch()} />
              </div>
            ) : (
              <ExtractionEditor
                key={extraction.data.id}
                extraction={extraction.data}
                accept={accept}
                invoiceId={invoiceId}
                switching={switching}
                edit={edit?.id === extraction.data.id ? edit.value : null}
                setEdit={(value) => {
                  const id = extraction.data.id;
                  setSelection(null);
                  setChosen(id);
                  setFollowing(false);
                  setEdit(value ? { id, value } : null);
                  if (accept.isError) accept.reset();
                }}
                active={selected?.path ?? null}
                onSelect={select}
              />
            )}
          </div>
        </div>
      </div>
    </div>
  );
}

function ModeSelector({
  value,
  available,
  onChange,
}: {
  value: OfflineMode;
  available: OfflineMode[];
  onChange: (mode: OfflineMode) => void;
}) {
  return (
    <div role="radiogroup" aria-label="Extraction mode" className="inline-flex rounded-md border bg-surface p-0.5">
      {MODES.map((m) => {
        const enabled = m.value !== "live" && available.includes(m.value);
        const reason = !enabled && m.value === "recorded" ? "No verified recording exists for this exact file." : null;
        return (
          <Tooltip key={m.value}>
            <TooltipTrigger asChild>
              <button
                type="button"
                role="radio"
                aria-checked={value === m.value}
                aria-disabled={!enabled}
                onClick={() => enabled && onChange(m.value as OfflineMode)}
                className={cn(
                  "inline-flex h-7 items-center gap-1 rounded-[4px] px-2.5 text-xs font-medium",
                  "text-muted-foreground aria-checked:bg-accent aria-checked:text-accent-foreground",
                  !enabled && "cursor-not-allowed opacity-50",
                )}
              >
                {m.value === "live" && <WifiOff className="size-3" aria-hidden />}
                {m.label}
              </button>
            </TooltipTrigger>
            <TooltipContent className="max-w-72">{reason ?? m.help}</TooltipContent>
          </Tooltip>
        );
      })}
    </div>
  );
}

function JobBanner({ job, startError, shown }: { job: Job | undefined; startError: unknown; shown?: number }) {
  const [now, setNow] = useState(() => Date.now());
  const running = job !== undefined && !isTerminal(job);
  useEffect(() => {
    if (!running) return;
    const timer = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(timer);
  }, [running]);

  if (startError && !(startError instanceof ApiError && startError.code === "job_in_progress")) {
    return (
      <div className="border-b px-6 py-2">
        <ProblemAlert error={startError} title="The extraction did not start" />
      </div>
    );
  }
  if (!job) return null;
  const seconds = job.started_at ? Math.max(0, Math.round((now - Date.parse(job.started_at)) / 1000)) : 0;
  return (
    <div
      aria-live="polite"
      className={cn(
        "flex flex-wrap items-center gap-3 border-b px-6 py-2 text-[13px]",
        job.status === "failed" || job.status === "interrupted" ? "bg-danger-bg/40" : "bg-surface",
      )}
    >
      <JobStatusPill status={job.status} />
      <span className="text-muted-foreground">
        {running
          ? `Extracting · ${job.mode} · ${seconds} s`
          : `Job ${job.id} · ${job.mode} · attempt ${job.attempt} · finished ${formatDateTime(job.finished_at)}`}
      </span>
      {job.error && (
        <span className="text-danger">
          <span className="num">{job.error.code}</span>: {job.error.detail}
        </span>
      )}
      {(job.status === "failed" || job.status === "interrupted") && (
        <span className="text-muted-foreground">Press Extract to try again: a retry is a new, explicit run.</span>
      )}
      {job.status === "succeeded" && job.result_id === shown && (
        <span className="inline-flex items-center gap-1 text-success">
          <CheckCircle2 className="size-3.5" aria-hidden /> Result shown below
        </span>
      )}
    </div>
  );
}

function RunPicker({
  document,
  value,
  disabled,
  onChange,
}: {
  document: DocumentRecord;
  value: number | null;
  disabled: boolean;
  onChange: (id: number) => void;
}) {
  return (
    <div className="flex items-center gap-2 overflow-x-auto border-b px-4 py-2" role="group" aria-label="Extraction runs">
      <span className="shrink-0 text-xs text-muted-foreground">Runs</span>
      {document.extractions.map((e) => (
        <button
          key={e.id}
          type="button"
          aria-pressed={e.id === value}
          disabled={disabled}
          onClick={() => onChange(e.id)}
          className="inline-flex shrink-0 items-center gap-1.5 rounded-md border px-2 py-1 text-xs disabled:opacity-60 aria-pressed:border-primary aria-pressed:bg-accent"
        >
          <span className="num">#{e.id}</span>
          <span>{e.extractor}</span>
          <ValidationStatus status={e.validation_status} />
          {e.accepted_invoice_id !== null && <span className="text-success">accepted</span>}
        </button>
      ))}
    </div>
  );
}
