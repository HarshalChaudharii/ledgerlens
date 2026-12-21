"use client";

import { ArrowLeft, Cog, Info, Layers, Loader2, Play, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useRef, useState, type ReactNode } from "react";

import { cn } from "cn";

import { CONFIGS, SCENARIO_LABELS } from "@/components/domain/labels";
import { PageHeader } from "@/components/domain/page-header";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { JobStatusPill, LabelPill, ScenarioBadge } from "@/components/domain/status";
import { EmptyState } from "@/components/domain/empty-state";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { ApiError } from "@/lib/api/client";
import {
  useInvestigation,
  useInvestigations,
  useInvoice,
  useStartInvestigation,
  useWorkspace,
  type ConfigName,
  type InvestigationOverview,
  type InvoiceDetail,
  type RecommendationOut,
  type RunDetail,
  type RunSummary,
} from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

import { EvidencePanel, type Focus } from "./evidence";
import { ClaimList, claimPasses, DecisionPath, ImpactPanel, ModeTag, Rationale, RawOutput } from "./recommendation";
import { reviewTarget } from "../reviews/review-target";
import { ReviewPanel, ReviewState } from "../reviews/review-panel";
import { TraceTimeline } from "./trace";

const ORDER: ConfigName[] = ["A", "B", "C"];

export function InvestigationView({
  workspaceId,
  invoiceId,
  exceptionId,
  config = null,
  runId = null,
}: {
  workspaceId: number;
  invoiceId: number;
  exceptionId: number | null;
  config?: ConfigName | null;
  runId?: number | null;
}) {
  const invoice = useInvoice(invoiceId);
  const overview = useInvestigations(invoiceId);
  const workspace = useWorkspace(workspaceId);
  if (invoice.isPending || overview.isPending) return <PageSkeleton />;
  const error = invoice.error ?? overview.error;
  if (error) {
    const missing = error instanceof ApiError && error.code === "not_found";
    return (
      <div className="p-6">
        <ProblemAlert
          error={error}
          title={missing ? "Invoice not found" : undefined}
          onRetry={missing ? undefined : () => void Promise.all([invoice.refetch(), overview.refetch()])}
        />
      </div>
    );
  }
  if (!invoice.data || !overview.data) return <PageSkeleton />;
  if (invoice.data.workspace_id !== workspaceId) return <InvalidRoute what="invoice in this workspace" />;
  const pinned = runId === null ? undefined : reviewTarget(overview.data.runs, runId, config, exceptionId);
  if (runId !== null && !pinned) return <InvalidRoute what="review item on this invoice" />;
  return (
    <Investigation
      key={`${invoiceId}-${runId ?? "latest"}`}
      pinned={pinned}
      invoice={invoice.data}
      overview={overview.data}
      workspaceTitle={workspace.data?.title}
      initialException={exceptionId}
      initialConfig={config}
    />
  );
}

/** The newest run of each configuration: what the comparison and the detail show. */
function latestRuns(runs: RunSummary[]): Partial<Record<ConfigName, RunSummary>> {
  const latest: Partial<Record<ConfigName, RunSummary>> = {};
  for (const run of runs) latest[run.config] ??= run; // newest first
  return latest;
}

function Investigation({
  invoice,
  overview,
  workspaceTitle,
  initialException,
  initialConfig,
  pinned,
}: {
  pinned?: RunSummary;
  invoice: InvoiceDetail;
  overview: InvestigationOverview;
  workspaceTitle?: string;
  initialException: number | null;
  initialConfig: ConfigName | null;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const ws = invoice.workspace_id;
  const exceptions = overview.exceptions;
  const [selected, setSelected] = useState<number | null>(
    exceptions.find((e) => e.id === initialException)?.id ?? exceptions[0]?.id ?? null,
  );
  // Review links refer to an immutable run, even if another attempt finished later.
  const latest = latestRuns(overview.runs);
  const newer = pinned && latest[pinned.config]?.id !== pinned.id;
  if (pinned) latest[pinned.config] = pinned;
  const queries = {
    A: useInvestigation(latest.A?.id ?? null),
    B: useInvestigation(latest.B?.id ?? null),
    C: useInvestigation(latest.C?.id ?? null),
  };
  const details = { A: queries.A.data, B: queries.B.data, C: queries.C.data };
  const selectedException = exceptions.find((e) => e.id === selected);
  const [chosen, setChosen] = useState<ConfigName | null>(initialConfig);
  const focusConfig: ConfigName =
    chosen ?? (["C", "B", "A"] as const).find((c) => details[c]?.status === "succeeded") ?? "A";
  const [citation, setCitation] = useState<{ runId: number; focus: Focus } | null>(null);

  function address(exception: number | null, config: ConfigName | null) {
    const query = new URLSearchParams();
    if (exception !== null) query.set("exception", String(exception));
    if (config !== null) query.set("config", config);
    if (pinned && config === pinned.config && exception === initialException)
      query.set("run", String(pinned.id));
    router.replace(`${pathname}?${query}`, { scroll: false });
  }
  function selectException(id: number) {
    setSelected(id);
    setCitation(null);
    address(id, chosen);
  }
  function selectConfig(config: ConfigName) {
    setChosen(config);
    setCitation(null);
    address(selected, config);
  }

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
            /{" "}
            <Link href={`/w/${ws}/invoices/${invoice.id}`} className="hover:underline">
              {invoice.invoice_number}
            </Link>{" "}
            / Investigation
          </>
        }
        title={`Investigate ${invoice.invoice_number}`}
        description={
          <span className="[overflow-wrap:anywhere]">
            {invoice.supplier_name} · PO <span className="num">{invoice.po_ref}</span> ·{" "}
            {exceptions.length} exception{exceptions.length === 1 ? "" : "s"} detected by matching
          </span>
        }
        actions={
          <Button asChild size="sm" variant="outline">
            <Link href={`/w/${ws}/invoices/${invoice.id}`}>
              <ArrowLeft aria-hidden /> Invoice
            </Link>
          </Button>
        }
      />
      <div className="space-y-4 p-6 [overflow-wrap:anywhere]">
        <HowItWorks overview={overview} />
        {!overview.investigable ? (
          <EmptyState
            title="This invoice cannot be investigated"
            action={
              <Button asChild variant="outline" size="sm">
                <Link href={`/w/${ws}/invoices/${invoice.id}`}>Back to the invoice</Link>
              </Button>
            }
          >
            {overview.reason}
          </EmptyState>
        ) : (
          <>
            {pinned ? (
              <div className="flex flex-wrap items-center gap-3 rounded-md border bg-surface px-4 py-3 text-sm">
                <span>
                  Reviewing {pinned.config} · run #{pinned.id}
                  {newer && " · A newer attempt exists. This review stays with the selected run."}
                </span>
                <Link className="text-primary hover:underline" href={`${pathname}?exception=${initialException}&config=${pinned.config}`}>
                  View latest attempts
                </Link>
                <Link className="ml-auto text-primary hover:underline" href={`/w/${ws}/review`}>Back to review queue</Link>
              </div>
            ) : (
              <RunControls invoiceId={invoice.id} overview={overview} latest={latest} onSelect={selectConfig} />
            )}
            <ExceptionTabs
              overview={overview}
              latest={latest}
              selected={selected}
              onSelect={selectException}
            />
            {ORDER.map((c) => queries[c].isError && (
              <ProblemAlert
                key={c}
                title={`Could not load the result for ${c}`}
                error={queries[c].error}
                onRetry={() => void queries[c].refetch()}
              />
            ))}
            {selected !== null && selectedException && (
              <>
                <Comparison
                  scenario={selectedException.scenario}
                  details={details}
                  latest={latest}
                  exceptionId={selected}
                  focusConfig={focusConfig}
                  onFocusConfig={selectConfig}
                />
                <RunFocus
                  config={focusConfig}
                  summary={latest[focusConfig]}
                  detail={details[focusConfig]}
                  exceptionId={selected}
                  focus={citation && citation.runId === latest[focusConfig]?.id ? citation.focus : null}
                  onFocus={(focus) => {
                    const run = latest[focusConfig];
                    if (!run) return;
                    // A slower run completing must not switch the record under the reader.
                    setChosen(focusConfig);
                    setCitation({ runId: run.id, focus });
                  }}
                />
              </>
            )}
          </>
        )}
      </div>
    </>
  );
}

/** What decides what, stated once at the top, with the recording in use. */
function HowItWorks({ overview }: { overview: InvestigationOverview }) {
  return (
    <section aria-label="How an investigation works" className="grid gap-px overflow-hidden rounded-md border bg-border text-[13px] md:grid-cols-3">
      <Principle icon={Cog} title="Code detects and decides">
        Matching found these exceptions. Code computes every amount, checks every citation and sets the final label.
      </Principle>
      <Principle icon={Sparkles} title="The model only proposes" ai>
        B and C give the model read-only tools. It proposes a label from a closed set, with a claim and a citation
        for each fact, or abstains.
      </Principle>
      <Principle icon={ShieldCheck} title="Nothing is executed">
        A recommendation pays, posts or rejects nothing.{" "}
        {overview.recording ? (
          <>
            Recorded B and C replay {overview.recording.model}&apos;s {overview.recording.date} outputs through
            today&apos;s tools and validator, with no API call.
          </>
        ) : (
          "No recording is available for this invoice: B and C need a recorded or live model."
        )}
      </Principle>
    </section>
  );
}

function Principle({ icon: Icon, title, children, ai }: { icon: typeof Cog; title: string; children: ReactNode; ai?: boolean }) {
  return (
    <div className={cn("space-y-1 px-4 py-3", ai ? "bg-ai-bg/40" : "bg-surface")}>
      <p className={cn("flex items-center gap-1.5 text-xs font-semibold", ai ? "text-ai" : "text-foreground")}>
        <Icon className="size-3.5" aria-hidden /> {title}
      </p>
      <p className="text-muted-foreground">{children}</p>
    </div>
  );
}

/** One card per configuration: what it does, the modes it can run in here, and its latest run. */
function RunControls({
  onSelect,
  invoiceId,
  overview,
  latest,
}: {
  onSelect: (config: ConfigName) => void;
  invoiceId: number;
  overview: InvestigationOverview;
  latest: Partial<Record<ConfigName, RunSummary>>;
}) {
  const start = useStartInvestigation(invoiceId);
  const offline = (config: ConfigName) =>
    overview.options
      .find((o) => o.config === config)
      ?.modes.find((m) => m.mode !== "live" && m.available) as { mode: "rules" | "recorded" } | undefined;
  const busy = (config: ConfigName) => {
    const run = latest[config];
    return run?.status === "queued" || run?.status === "running";
  };
  const runnable = ORDER.filter((c) => offline(c) && !busy(c) && latest[c]?.status !== "succeeded");
  function startRun(config: ConfigName) {
    const option = offline(config);
    if (option) start.mutate({ config, mode: option.mode });
  }
  return (
    <section aria-labelledby="configs-heading" className="space-y-2">
      <div className="flex flex-wrap items-center gap-2">
        <h2 id="configs-heading" className="text-sm font-semibold">
          Three ways to investigate
        </h2>
        <span className="text-xs text-muted-foreground">
          The same exceptions, tools and validator; only who chooses the evidence differs.
        </span>
        {runnable.length > 0 && (
          <Button size="sm" className="ml-auto" disabled={start.isPending} onClick={() => runnable.forEach(startRun)}>
            <Layers aria-hidden /> {runnable.length === ORDER.length ? "Run A, B and C" : `Run ${runnable.join(" and ")}`}
          </Button>
        )}
      </div>
      {start.error && <ProblemAlert error={start.error} title="The investigation could not start" />}
      <div className="grid gap-3 md:grid-cols-3">
        {ORDER.map((config) => {
          const option = overview.options.find((o) => o.config === config);
          const run = latest[config];
          const mode = offline(config);
          return (
            <article key={config} className={cn("flex flex-col rounded-md border bg-surface", config !== "A" && "border-t-2 border-t-ai/40")}>
              <header className="flex items-start gap-2 px-3 pt-3">
                <span className={cn("num flex size-6 items-center justify-center rounded text-xs font-semibold", config === "A" ? "bg-muted" : "bg-ai-bg text-ai")}>
                  {config}
                </span>
                <div className="min-w-0">
                  <h3 className="text-sm font-semibold">{CONFIGS[config].name}</h3>
                  <p className="text-xs text-muted-foreground">{CONFIGS[config].help}</p>
                </div>
              </header>
              <div className="flex flex-wrap gap-1.5 px-3 py-2">
                {option?.modes.map((m) => (
                  <Tooltip key={m.mode}>
                    <TooltipTrigger asChild>
                      <span
                        tabIndex={0}
                        className={cn(
                          "inline-flex items-center gap-1 rounded border px-1.5 py-0.5 text-[11px]",
                          m.available ? "bg-surface font-medium" : "border-dashed text-muted-foreground line-through decoration-muted-foreground/40",
                        )}
                      >
                        {m.mode === "rules" ? "Rules" : m.mode === "recorded" ? "Recorded" : "Live"}
                        <span className="sr-only">{m.available ? " available" : " unavailable"}</span>
                      </span>
                    </TooltipTrigger>
                    <TooltipContent className="max-w-64">
                      {m.mode === "live"
                        ? `Live runs call the paid model and are not started from this interface${m.reason ? `: ${m.reason}` : "."}`
                        : m.available
                          ? m.mode === "rules"
                            ? "Deterministic, no model, $0."
                            : "Replays the frozen run's model outputs, $0."
                          : (m.reason ?? "Unavailable")}
                    </TooltipContent>
                  </Tooltip>
                ))}
              </div>
              <footer className="mt-auto flex flex-wrap items-center gap-2 border-t px-3 py-2">
                {run ? (
                  <>
                    <JobStatusPill status={run.status} />
                    <span className="text-[11px] text-muted-foreground">
                      {run.mode} · attempt {run.attempt} · {formatDateTime(run.finished_at ?? run.created_at)}
                    </span>
                  </>
                ) : (
                  <span className="text-xs text-muted-foreground">Not run yet</span>
                )}
                <Button
                  size="xs"
                  variant={run?.status === "succeeded" ? "outline" : "default"}
                  className="ml-auto"
                  disabled={!mode || busy(config) || start.isPending}
                  onClick={() => {
                    if (run?.status === "succeeded" && run.mode === mode?.mode) {
                      onSelect(config);
                      document.getElementById("compare-heading")?.scrollIntoView({ block: "start" });
                    } else startRun(config);
                  }}
                >
                  {busy(config) ? <Loader2 className="animate-spin" aria-hidden /> : <Play aria-hidden />}
                  {run?.status === "succeeded" && run.mode === mode?.mode ? "View result" : run ? "Run again" : "Run"}
                </Button>
              </footer>
              {run?.error && (
                <p className="border-t px-3 py-2 text-xs text-danger">
                  <span className="num">{run.error.code}</span>: {run.error.detail}
                </p>
              )}
            </article>
          );
        })}
      </div>
    </section>
  );
}

/** The exceptions in investigation order (§6.2), with each configuration's final label. */
function ExceptionTabs({
  overview,
  latest,
  selected,
  onSelect,
}: {
  overview: InvestigationOverview;
  latest: Partial<Record<ConfigName, RunSummary>>;
  selected: number | null;
  onSelect: (id: number) => void;
}) {
  return (
    <div role="tablist" aria-label="Exceptions" className="flex flex-wrap gap-2">
      {overview.exceptions.map((exception, i) => {
        const on = exception.id === selected;
        return (
          <button
            key={exception.id}
            role="tab"
            type="button"
            aria-selected={on}
            onClick={() => onSelect(exception.id)}
            className={cn(
              "flex min-w-56 flex-col gap-1.5 rounded-md border bg-surface px-3 py-2 text-left hover:border-primary/50 focus-visible:outline-2 focus-visible:outline-ring",
              on && "border-primary ring-1 ring-primary",
            )}
          >
            <span className="flex items-center gap-2">
              <span className="num text-xs text-muted-foreground">{i + 1}</span>
              <ScenarioBadge scenario={exception.scenario} />
              <span className="num text-[11px] text-muted-foreground">#{exception.id}</span>
            </span>
            <span className="flex flex-wrap gap-1">
              {ORDER.map((config) => {
                const label = latest[config]?.labels.find((l) => l.exception_id === exception.id);
                return (
                  <span key={config} className="inline-flex items-center gap-1 text-[11px]">
                    <span className="num font-semibold text-muted-foreground">{config}</span>
                    {!label ? (
                      <span className="text-muted-foreground">—</span>
                    ) : label.superseded ? (
                      <span className="text-muted-foreground italic">superseded</span>
                    ) : label.final_label ? (
                      <LabelPill label={label.final_label} className="px-1 py-0 text-[11px]" />
                    ) : null}
                  </span>
                );
              })}
            </span>
          </button>
        );
      })}
    </div>
  );
}

function recOf(detail: RunDetail | undefined, exceptionId: number): RecommendationOut | undefined {
  return detail?.status === "succeeded" ? detail.recommendations.find((r) => r.exception_id === exceptionId) : undefined;
}

/** A, B and C side by side on one exception: outcome, evidence quality and cost. */
function Comparison({
  scenario,
  details,
  latest,
  exceptionId,
  focusConfig,
  onFocusConfig,
}: {
  scenario: InvestigationOverview["exceptions"][number]["scenario"];
  details: Record<ConfigName, RunDetail | undefined>;
  latest: Partial<Record<ConfigName, RunSummary>>;
  exceptionId: number;
  focusConfig: ConfigName;
  onFocusConfig: (config: ConfigName) => void;
}) {
  const recs = Object.fromEntries(ORDER.map((c) => [c, recOf(details[c], exceptionId)])) as Record<
    ConfigName,
    RecommendationOut | undefined
  >;
  if (ORDER.every((c) => !latest[c])) {
    return (
      <EmptyState title="No investigation has run yet">
        Run A, B and C above to compare a rules engine, fixed retrieval with one model call, and a tool-using agent on
        this exception.
      </EmptyState>
    );
  }
  const rows: { label: string; hint?: string; cell: (rec: RecommendationOut, config: ConfigName) => ReactNode }[] = [
    {
      label: "Final label",
      hint: "Decided by code",
      cell: (rec) =>
        rec.superseded ? (
          <span className="text-xs text-muted-foreground italic">Superseded by the duplicate decision (§6.2)</span>
        ) : rec.final_label ? (
          <LabelPill label={rec.final_label} />
        ) : null,
    },
    {
      label: "Proposed label",
      hint: "By the rules or the model",
      cell: (rec) => (rec.raw_label ? <LabelPill label={rec.raw_label} /> : <span className="text-xs text-muted-foreground">none</span>),
    },
    {
      label: "Claims that hold",
      hint: "Validator",
      cell: (rec) => {
        const ok = rec.claims.filter(claimPasses).length;
        return (
          <span className={cn("num", ok < rec.claims.length && "text-danger")}>
            {ok}/{rec.claims.length}
            {rec.validator_failures.length > 0 && (
              <span className="ml-1 text-xs">· {rec.validator_failures.length} failed check{rec.validator_failures.length === 1 ? "" : "s"}</span>
            )}
          </span>
        );
      },
    },
    {
      label: "Tool calls",
      hint: "Read-only",
      cell: (rec) => (
        <span className="num">
          {rec.trace.length}
          {rec.trace.some((s) => s.actor === "model") && (
            <span className="text-xs text-ai"> · {rec.trace.filter((s) => s.actor === "model").length} by the model</span>
          )}
        </span>
      ),
    },
    {
      label: "Model calls · tokens",
      cell: (rec) => (
        <span className="num text-xs">
          {rec.usage.model_calls} · {rec.usage.input_tokens.toLocaleString("en-IN")} in / {rec.usage.output_tokens.toLocaleString("en-IN")} out
        </span>
      ),
    },
    {
      label: "Cost",
      hint: "Recorded: what it cost then",
      cell: (rec, config) => {
        const run = details[config];
        if (run?.mode === "live") return <span className="num">${run.cost_usd} for the whole run</span>;
        if (rec.recorded)
          return (
            <span className="num text-xs">
              $0 now · ${rec.recorded.cost_usd} on {rec.recorded.date}
            </span>
          );
        return <span className="num">$0</span>;
      },
    },
    {
      label: "Human review",
      hint: "Simulated, no side effects",
      cell: (rec) => <ReviewState review={rec.review} compact />,
    },
    {
      label: "Latency",
      hint: "This run",
      cell: (rec) => <span className="num">{rec.usage.latency_s.toFixed(2)} s</span>,
    },
  ];
  return (
    <section aria-labelledby="compare-heading" className="rounded-md border bg-surface">
      <header className="flex flex-wrap items-baseline gap-2 border-b px-4 py-2.5">
        <h2 id="compare-heading" className="text-sm font-semibold">
          Compare A, B and C on {SCENARIO_LABELS[scenario].toLowerCase()}
        </h2>
        <span className="text-xs text-muted-foreground">Select a column to open its recommendation, evidence and trace.</span>
      </header>
      <div className="overflow-x-auto">
        <Table>
          <TableHeader>
            <TableRow>
              <TableHead className="w-44" />
              {ORDER.map((config) => (
                <TableHead key={config} className="p-1">
                  <button
                    type="button"
                    aria-pressed={focusConfig === config}
                    onClick={() => onFocusConfig(config)}
                    className={cn(
                      "flex w-full items-center gap-2 rounded px-2 py-1 text-left hover:bg-muted focus-visible:outline-2 focus-visible:outline-ring",
                      focusConfig === config && "bg-accent text-accent-foreground",
                    )}
                  >
                    <span className="num font-semibold">{config}</span>
                    <span>{CONFIGS[config].name}</span>
                    {latest[config] && <span className="ml-auto text-[11px] font-normal text-muted-foreground">{latest[config]?.mode}</span>}
                  </button>
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {rows.map((row) => (
              <TableRow key={row.label}>
                <TableCell className="align-top">
                  <div className="text-[13px] font-medium">{row.label}</div>
                  {row.hint && <div className="text-[11px] text-muted-foreground">{row.hint}</div>}
                </TableCell>
                {ORDER.map((config) => {
                  const rec = recs[config];
                  if (rec?.superseded && row !== rows[0]) return <TableCell key={config} className={cn(focusConfig === config && "bg-accent/40")} />;
                  return (
                    <TableCell key={config} className={cn("align-top", focusConfig === config && "bg-accent/40")}>
                      {rec ? row.cell(rec, config) : <RunState summary={latest[config]} />}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
    </section>
  );
}

function RunState({ summary }: { summary: RunSummary | undefined }) {
  if (!summary) return <span className="text-xs text-muted-foreground">Not run</span>;
  if (summary.status === "succeeded") return <Skeleton className="h-4 w-24" />;
  return <JobStatusPill status={summary.status} />;
}

/** The focused configuration's result on the selected exception. */
function RunFocus({
  config,
  summary,
  detail,
  exceptionId,
  focus,
  onFocus,
}: {
  config: ConfigName;
  summary: RunSummary | undefined;
  detail: RunDetail | undefined;
  exceptionId: number;
  focus: Focus | null;
  onFocus: (focus: Focus) => void;
}) {
  if (!summary) return null;
  if (summary.status === "queued" || summary.status === "running")
    return (
      <div aria-live="polite" className="flex items-center gap-2 rounded-md border bg-surface px-4 py-3 text-sm">
        <Loader2 className="size-4 animate-spin text-primary" aria-hidden />
        {CONFIGS[config].short} is {summary.status}…
      </div>
    );
  if (summary.status !== "succeeded")
    return (
      <div className="rounded-md border border-danger/30 bg-danger-bg/40 px-4 py-3 text-sm">
        <p className="font-medium">{CONFIGS[config].short} did not finish.</p>
        <p className="text-muted-foreground">
          {summary.error ? (
            <>
              <span className="num">{summary.error.code}</span>: {summary.error.detail}
            </>
          ) : (
            "No result was stored."
          )}{" "}
          Start it again above.
        </p>
      </div>
    );
  const rec = recOf(detail, exceptionId);
  if (!detail || !rec) return <Skeleton className="h-64 w-full" />;
  return <Result config={config} detail={detail} rec={rec} focus={focus} onFocus={onFocus} />;
}

function Result({
  config,
  detail,
  rec,
  focus,
  onFocus,
}: {
  config: ConfigName;
  detail: RunDetail;
  rec: RecommendationOut;
  focus: Focus | null;
  onFocus: (focus: Focus) => void;
}) {
  const evidence = useRef<HTMLDivElement>(null);
  // Below the lg breakpoint the evidence panel stacks under the trace: bring it into view.
  function open(next: Focus) {
    onFocus(next);
    if (window.matchMedia("(max-width: 1023px)").matches)
      requestAnimationFrame(() => evidence.current?.scrollIntoView({ block: "start", behavior: "smooth" }));
  }
  return (
    <section aria-label={`${CONFIGS[config].short} result`} className="space-y-3">
      <div className="flex flex-wrap items-center gap-2 border-b pb-2">
        <h2 className="text-base font-semibold">
          <span className="num mr-1.5">{config}</span>
          {CONFIGS[config].name}
        </h2>
        <ModeTag mode={detail.mode} config={config} />
        <span className="text-xs text-muted-foreground">
          {detail.model ? `${detail.model} · ` : ""}
          {detail.embedder} · protocol {detail.protocol}
          {detail.recorded_from && (
            <>
              {" "}· from <span className="num">{detail.recorded_from}</span>
            </>
          )}
        </span>
      </div>
      {rec.superseded ? (
        <Superseded />
      ) : (
        <>
          <DecisionPath rec={rec} config={config} mode={detail.mode} />
          <ReviewPanel key={rec.id} rec={rec} runId={detail.id} />
          <div className="grid items-start gap-3 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
            <div className="space-y-3">
              <ImpactPanel rec={rec} />
              <Rationale rec={rec} config={config} />
              <ClaimList rec={rec} focus={focus} onFocus={open} />
              <TraceTimeline rec={rec} config={config} focus={focus} onFocus={open} />
              <RawOutput rec={rec} />
            </div>
            <div ref={evidence} className="scroll-mt-4 lg:sticky lg:top-4">
              <EvidencePanel rec={rec} focus={focus} />
              {rec.usage.disclosures === 0 && (
                <p className="mt-2 flex items-center gap-1 text-xs text-muted-foreground">
                  <ShieldCheck className="size-3.5" aria-hidden /> No out-of-scope record was shown to the model.
                </p>
              )}
            </div>
          </div>
        </>
      )}
    </section>
  );
}

function Superseded() {
  return (
    <div className="flex gap-2 rounded-md border bg-surface px-4 py-3 text-sm">
      <Info className="mt-0.5 size-4 shrink-0 text-muted-foreground" aria-hidden />
      <p>
        <span className="font-medium">Superseded, so not investigated.</span> §6.2: once the invoice is rejected as a
        duplicate, its other exceptions are not decided separately. No tool or model was called for this one.
      </p>
    </div>
  );
}
