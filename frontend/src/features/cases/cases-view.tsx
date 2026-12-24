"use client";

import { FolderOpen, Loader2, Plus, Search, Trash2 } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";

import { cn } from "cn";

import { EmptyState } from "@/components/domain/empty-state";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import {
  useCreateWorkspace,
  useDeleteWorkspace,
  useDemoCases,
  useWorkspaces,
  type DemoCase,
  type Workspace,
} from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

type Source = "all" | DemoCase["source"];

const SOURCES: { value: Source; label: string }[] = [
  { value: "all", label: "All" },
  { value: "matching", label: "Matching" },
  { value: "investigation", label: "Investigation" },
];

const SAMPLE_LABEL: Record<DemoCase["sample_document"], string> = {
  dataset: "Dataset PDF",
  rendered: "Rendered PDF",
  none: "Upload only",
};

export function CasesView() {
  return (
    <>
      <PageHeader
        title="Cases"
        description="Load a development scenario into its own workspace, then add its invoice PDF and extract it."
      />
      <div className="space-y-6 p-6">
        <LoadedWorkspaces />
        <CaseLibrary />
      </div>
    </>
  );
}

function SectionTitle({ children, count }: { children: string; count?: number }) {
  return (
    <h2 className="flex items-center gap-2 text-base font-semibold">
      {children}
      {count !== undefined && (
        <span className="num rounded-md bg-muted px-1.5 text-xs text-muted-foreground">{count}</span>
      )}
    </h2>
  );
}

function TableSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="space-y-2 rounded-md border bg-surface p-3" aria-label="Loading" role="status">
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-6 w-full" />
      ))}
    </div>
  );
}

const RECENT = 8; // newest first; the rest behind "Show all"

function LoadedWorkspaces() {
  const { data, error, isPending, refetch } = useWorkspaces();
  const [deleting, setDeleting] = useState<Workspace | null>(null);
  const [showAll, setShowAll] = useState(false);
  const shown = showAll ? data : data?.slice(0, RECENT);

  return (
    <section className="space-y-2" aria-labelledby="workspaces-title">
      <div id="workspaces-title">
        <SectionTitle count={data?.length}>Loaded workspaces</SectionTitle>
      </div>
      {isPending ? (
        <TableSkeleton rows={2} />
      ) : error ? (
        <ProblemAlert error={error} title="Workspaces could not be loaded" onRetry={() => refetch()} />
      ) : data.length === 0 ? (
        <EmptyState title="No workspaces yet">
          Load a case from the library below. Each workspace holds that case&apos;s suppliers,
          purchase orders and receipts, isolated from every other workspace.
        </EmptyState>
      ) : (
        <div className="rounded-md border bg-surface">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Workspace</TableHead>
                <TableHead>Case</TableHead>
                <TableHead className="text-right">Documents</TableHead>
                <TableHead className="text-right">Invoices</TableHead>
                <TableHead>Created</TableHead>
                <TableHead className="w-0" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {shown?.map((w) => (
                <TableRow key={w.id}>
                  <TableCell className="max-w-96 truncate font-medium">
                    <Link href={`/w/${w.id}`} className="hover:underline">
                      {w.title}
                    </Link>
                  </TableCell>
                  <TableCell className="num text-xs text-muted-foreground">
                    {w.demo_case_id ?? "legacy data (read-only)"}
                  </TableCell>
                  <TableCell className="num text-right">{w.counts.documents}</TableCell>
                  <TableCell className="num text-right">{w.counts.invoices}</TableCell>
                  <TableCell className="text-muted-foreground">{formatDateTime(w.created_at)}</TableCell>
                  <TableCell>
                    <div className="flex justify-end gap-1">
                      <Button asChild variant="outline" size="xs">
                        <Link href={`/w/${w.id}`}>
                          <FolderOpen aria-hidden /> Open
                        </Link>
                      </Button>
                      {w.demo_case_id !== null && (
                        <Button
                          variant="ghost"
                          size="icon-xs"
                          aria-label={`Delete workspace ${w.title}`}
                          onClick={() => setDeleting(w)}
                        >
                          <Trash2 aria-hidden />
                        </Button>
                      )}
                    </div>
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
          {data.length > RECENT && (
            <div className="flex items-center justify-between border-t px-3 py-2 text-xs text-muted-foreground">
              <span>
                {showAll ? `All ${data.length} workspaces` : `The ${RECENT} newest of ${data.length} workspaces`}
              </span>
              <Button variant="ghost" size="xs" aria-expanded={showAll} onClick={() => setShowAll(!showAll)}>
                {showAll ? "Show fewer" : `Show all ${data.length}`}
              </Button>
            </div>
          )}
        </div>
      )}
      <DeleteWorkspaceDialog workspace={deleting} onClose={() => setDeleting(null)} />
    </section>
  );
}

function DeleteWorkspaceDialog({
  workspace,
  onClose,
}: {
  workspace: Workspace | null;
  onClose: () => void;
}) {
  const remove = useDeleteWorkspace();
  return (
    <Dialog
      open={workspace !== null}
      onOpenChange={(open) => {
        if (!open) {
          remove.reset();
          onClose();
        }
      }}
    >
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Delete this workspace?</DialogTitle>
          <DialogDescription>
            {workspace?.title}: its documents, extractions and accepted invoices are deleted. The
            case itself stays in the library and can be loaded again.
          </DialogDescription>
        </DialogHeader>
        {remove.error && <ProblemAlert error={remove.error} title="Not deleted" />}
        <DialogFooter>
          <DialogClose asChild>
            <Button variant="outline">Cancel</Button>
          </DialogClose>
          <Button
            variant="destructive"
            disabled={remove.isPending || workspace === null}
            onClick={() =>
              workspace && remove.mutate(workspace.id, { onSuccess: () => onClose() })
            }
          >
            {remove.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <Trash2 aria-hidden />}
            Delete workspace
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

function CaseLibrary() {
  const { data, error, isPending, refetch } = useDemoCases();
  const [query, setQuery] = useState("");
  const [source, setSource] = useState<Source>("all");
  const create = useCreateWorkspace();
  const router = useRouter();

  const cases = useMemo(() => {
    const needle = query.trim().toLowerCase();
    return (data ?? []).filter(
      (c) =>
        (source === "all" || c.source === source) &&
        (!needle || `${c.case} ${c.title} ${c.tag} ${c.dataset}`.toLowerCase().includes(needle)),
    );
  }, [data, query, source]);

  const load = (c: DemoCase) =>
    create.mutate(c.id, { onSuccess: (workspace) => router.push(`/w/${workspace.id}`) });

  return (
    <section className="space-y-2" aria-labelledby="library-title">
      <div className="flex flex-wrap items-center gap-3">
        <div id="library-title">
          <SectionTitle count={data ? cases.length : undefined}>Case library</SectionTitle>
        </div>
        <div className="ml-auto flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search
              className="pointer-events-none absolute top-1/2 left-2 size-3.5 -translate-y-1/2 text-muted-foreground"
              aria-hidden
            />
            <Input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search cases"
              aria-label="Search cases"
              className="h-8 w-60 bg-surface pl-7"
            />
          </div>
          <div role="group" aria-label="Source" className="inline-flex rounded-md border bg-surface p-0.5">
            {SOURCES.map((s) => (
              <button
                key={s.value}
                type="button"
                aria-pressed={source === s.value}
                onClick={() => setSource(s.value)}
                className={cn(
                  "h-7 rounded-[4px] px-2.5 text-xs font-medium text-muted-foreground",
                  "aria-pressed:bg-accent aria-pressed:text-accent-foreground",
                )}
              >
                {s.label}
              </button>
            ))}
          </div>
        </div>
      </div>
      <p className="text-xs text-muted-foreground">
        Development data only: the held-out and preliminary evaluation sets are never loaded, and a
        case&apos;s answer key stays out of its workspace.
      </p>
      {create.error && <ProblemAlert error={create.error} title="The case could not be loaded" />}
      {isPending ? (
        <TableSkeleton rows={8} />
      ) : error ? (
        <ProblemAlert error={error} title="The case library could not be loaded" onRetry={() => refetch()} />
      ) : cases.length === 0 ? (
        <EmptyState title="No case matches">Clear the search or choose another source.</EmptyState>
      ) : (
        <div className="rounded-md border bg-surface">
          <Table>
            <TableHeader>
              <TableRow>
                <TableHead>Case</TableHead>
                <TableHead>Exercise</TableHead>
                <TableHead>Scenario</TableHead>
                <TableHead>Sample</TableHead>
                <TableHead>Offline extraction · investigation</TableHead>
                <TableHead className="w-0" />
              </TableRow>
            </TableHeader>
            <TableBody>
              {cases.map((c) => {
                const loading = create.isPending && create.variables === c.id;
                return (
                  <TableRow key={c.id}>
                    <TableCell>
                      <div className="num font-medium">{c.case}</div>
                      <div className="num text-xs text-muted-foreground">{c.dataset}</div>
                    </TableCell>
                    <TableCell className="max-w-96 truncate">{c.title}</TableCell>
                    <TableCell>
                      <Badge variant="outline" className="num">
                        {c.tag}
                      </Badge>
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {SAMPLE_LABEL[c.sample_document]}
                    </TableCell>
                    <TableCell className="text-muted-foreground">
                      {c.extraction_modes.filter((m) => m !== "live").join(", ")}
                      {c.source === "investigation" && (
                        <span className="block text-xs">A rules · B/C replay if input and model match</span>
                      )}
                    </TableCell>
                    <TableCell>
                      <Button
                        size="xs"
                        variant="outline"
                        disabled={create.isPending}
                        onClick={() => load(c)}
                        aria-label={`Load ${c.case} into a new workspace`}
                      >
                        {loading ? <Loader2 className="animate-spin" aria-hidden /> : <Plus aria-hidden />}
                        Load
                      </Button>
                    </TableCell>
                  </TableRow>
                );
              })}
            </TableBody>
          </Table>
        </div>
      )}
    </section>
  );
}
