"use client";

import { CheckCircle2, Cog, Flag, ShieldX, Sparkles } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "cn";

import { StatusPill } from "@/components/domain/status";
import { TOOLS } from "@/components/domain/labels";
import type { ConfigName, RecommendationOut } from "@/lib/api/hooks";

import { EvidenceChip, type Focus } from "./evidence";

type Step = RecommendationOut["trace"][number];

const STATUS: Record<Step["status"], { tone: "success" | "danger" | "warning"; label: string }> = {
  ok: { tone: "success", label: "ok" },
  out_of_scope: { tone: "danger", label: "refused: out of scope" },
  invalid_arguments: { tone: "warning", label: "refused: invalid arguments" },
  unknown_tool: { tone: "danger", label: "refused: unknown tool" },
};

/**
 * Every tool call of the investigation in order: who chose it (the fixed workflow, or the
 * model), its arguments, whether the tool layer allowed it, and the evidence it returned. It
 * ends with the final proposal and what the validator did with it.
 */
export function TraceTimeline({
  rec,
  config,
  focus,
  onFocus,
}: {
  rec: RecommendationOut;
  config: ConfigName;
  focus: Focus | null;
  onFocus: (focus: Focus) => void;
}) {
  const modelChosen = rec.trace.filter((s) => s.actor === "model").length;
  return (
    <section aria-labelledby="trace-heading" className="rounded-md border bg-surface">
      <header className="flex flex-wrap items-baseline gap-x-3 gap-y-1 border-b px-4 py-2.5">
        <h3 id="trace-heading" className="text-sm font-semibold">
          Investigation trace
        </h3>
        <p className="text-xs text-muted-foreground">
          {rec.trace.length} tool call{rec.trace.length === 1 ? "" : "s"}
          {config === "C" ? ` · ${modelChosen} chosen by the model` : " · all fixed by the workflow"} ·{" "}
          {rec.usage.model_calls} model call{rec.usage.model_calls === 1 ? "" : "s"} · every tool is
          read-only and scoped to this exception
        </p>
      </header>
      <ol className="relative px-4 py-3">
        {rec.trace.map((step) => (
          <TraceItem key={step.step} step={step} focus={focus} onFocus={onFocus} />
        ))}
        <li className="relative flex gap-3 pt-1">
          <Node className="border-foreground/30 bg-foreground text-background">
            <Flag className="size-3.5" aria-hidden />
          </Node>
          <div className="min-w-0 pb-1 text-[13px]">
            <p className="font-medium">
              {config === "A" ? "Decision tables applied" : "Final proposal submitted"}
            </p>
            <p className="text-xs text-muted-foreground">
              {config === "A"
                ? "The rules read the records above and propose a label with claims, like a model would."
                : "The model's last turn: a label, claims with citations and a rationale, checked against the schema."}{" "}
              The validator then checked {rec.claims.length} claim{rec.claims.length === 1 ? "" : "s"}
              {rec.validator_failures.length
                ? ` and failed ${rec.validator_failures.length} check${rec.validator_failures.length === 1 ? "" : "s"}.`
                : " and found every required citation."}
              {rec.usage.schema_failures > 0 && ` ${rec.usage.schema_failures} schema retry used.`}
            </p>
          </div>
        </li>
      </ol>
    </section>
  );
}

function TraceItem({ step, focus, onFocus }: { step: Step; focus: Focus | null; onFocus: (f: Focus) => void }) {
  const model = step.actor === "model";
  const status = STATUS[step.status];
  const args = Object.entries(step.arguments);
  return (
    <li className="relative flex gap-3 pb-3 before:absolute before:top-7 before:bottom-0 before:left-[13px] before:w-px before:bg-border">
      <Node className={model ? "border-ai/40 bg-ai-bg text-ai" : "bg-muted text-muted-foreground"}>
        {model ? <Sparkles className="size-3.5" aria-hidden /> : <Cog className="size-3.5" aria-hidden />}
      </Node>
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px]">
          <span className="num text-xs text-muted-foreground">{step.step}</span>
          <span className="font-medium">{TOOLS[step.tool] ?? step.tool}</span>
          <span className="num text-xs text-muted-foreground">{step.tool}</span>
          <span className={cn("text-[11px]", model ? "text-ai" : "text-muted-foreground")}>
            {model ? "chosen by the model" : "fixed workflow"}
          </span>
          <StatusPill tone={status.tone} icon={status.tone === "success" ? CheckCircle2 : ShieldX} label={status.label} className="ml-auto" />
          <span className="num text-[11px] text-muted-foreground">{step.elapsed_s.toFixed(2)} s</span>
        </div>
        {args.length > 0 && (
          <p className="num text-xs [overflow-wrap:anywhere] text-muted-foreground">
            {args.map(([k, v], i) => (
              <span key={k}>
                {i > 0 && "  "}
                {k}=<span className="text-foreground">{JSON.stringify(v)}</span>
              </span>
            ))}
          </p>
        )}
        {step.evidence_ids.length > 0 && (
          <div className="flex flex-wrap gap-1">
            {step.evidence_ids.map((id) => (
              <EvidenceChip
                key={id}
                id={id}
                active={focus?.evidenceId === id}
                onSelect={() => onFocus({ evidenceId: id, claim: null })}
              />
            ))}
          </div>
        )}
        {step.result !== null && (
          <details className="group text-xs">
            <summary className="cursor-pointer text-muted-foreground hover:text-foreground">
              What the tool returned
            </summary>
            <pre className="num mt-1 max-h-64 overflow-auto rounded border bg-background p-2 text-[11px] leading-snug whitespace-pre-wrap">
              {JSON.stringify(step.result, null, 2)}
            </pre>
          </details>
        )}
      </div>
    </li>
  );
}

function Node({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span className={cn("relative z-10 mt-0.5 flex size-7 shrink-0 items-center justify-center rounded-full border", className)}>
      {children}
    </span>
  );
}
