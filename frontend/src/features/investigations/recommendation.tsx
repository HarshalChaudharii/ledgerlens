"use client";

import { ArrowRight, Check, CheckCircle2, CircleHelp, Cog, ShieldCheck, Sparkles, X } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "cn";

import { Amount } from "@/components/domain/amount";
import { ABSTAIN_REASONS, CAUSES, CLAIM_FIELDS, LABELS } from "@/components/domain/labels";
import { LabelPill, StatusPill } from "@/components/domain/status";
import type { ConfigName, InvestigationMode, RecommendationOut } from "@/lib/api/hooks";

import { EvidenceChip, type Focus } from "./evidence";
import { describeFailure } from "./text";

export function claimPasses(claim: RecommendationOut["claims"][number]): boolean {
  return claim.structural && claim.failures.length === 0;
}

/**
 * How the label was reached, in three steps a reviewer can check: what was proposed (by the
 * model, or the rules), what the deterministic validator found, and the label code decided.
 */
export function DecisionPath({
  rec,
  config,
  mode,
}: {
  rec: RecommendationOut;
  config: ConfigName;
  mode: InvestigationMode;
}) {
  const passing = rec.claims.filter(claimPasses).length;
  const proposer = config === "A" ? "The rules proposed" : "The model proposed";
  const operational = rec.cause === "budget" || rec.cause === "schema" || rec.cause === "provider";
  return (
    <section aria-labelledby="decision-heading" className="rounded-md border bg-surface">
      <header className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <h3 id="decision-heading" className="text-sm font-semibold">
          Recommendation
        </h3>
        <ModeTag mode={mode} config={config} />
        <span className="num ml-auto text-[11px] text-muted-foreground">
          {rec.exception_key} · {rec.validator_version}
        </span>
      </header>
      <div className="grid gap-px bg-border md:grid-cols-[1fr_auto_1fr_auto_1fr]">
        <Step
          icon={config === "A" ? Cog : Sparkles}
          tone={config === "A" ? "code" : "ai"}
          title={proposer}
        >
          {rec.raw_label ? <LabelPill label={rec.raw_label} /> : <span className="text-sm text-muted-foreground">No valid proposal</span>}
          {rec.confidence && (
            <p className="text-xs text-muted-foreground">
              Stated confidence: <span className="font-medium text-foreground">{rec.confidence}</span> (the model&apos;s own; not used)
            </p>
          )}
          {rec.raw_label === "abstain" && rec.abstain_reason && (
            <p className="text-xs text-muted-foreground">Reason: {ABSTAIN_REASONS[rec.abstain_reason]}</p>
          )}
        </Step>
        <Arrow />
        <Step icon={ShieldCheck} tone="code" title="The validator checked">
          <p className="text-sm">
            <span className={cn("num font-semibold", passing === rec.claims.length ? "text-success" : "text-danger")}>
              {passing}/{rec.claims.length}
            </span>{" "}
            claims hold against their cited records
          </p>
          {rec.validator_failures.length === 0 ? (
            <p className="flex items-center gap-1 text-xs text-success">
              <Check className="size-3.5" aria-hidden /> Every required citation is present
            </p>
          ) : (
            <ul className="space-y-0.5 text-xs text-danger">
              {rec.validator_failures.map((code) => {
                const { text, detail } = describeFailure(code);
                return (
                  <li key={code} className="flex gap-1">
                    <X className="mt-0.5 size-3.5 shrink-0" aria-hidden />
                    <span>
                      {text} <span className="num text-[11px] text-muted-foreground [overflow-wrap:anywhere]">{detail}</span>
                    </span>
                  </li>
                );
              })}
            </ul>
          )}
          {rec.abstain_support && (
            <p className="text-xs text-muted-foreground">
              Abstention{" "}
              {rec.abstain_support.supported ? (
                <span className="font-medium text-success">supported</span>
              ) : (
                <span className="font-medium text-danger">not supported</span>
              )}{" "}
              by the cited evidence (rule <span className="num">{String(rec.abstain_support.rule)}</span>)
            </p>
          )}
        </Step>
        <Arrow />
        <Step icon={CheckCircle2} tone="code" title="Code decided">
          {rec.final_label ? <LabelPill label={rec.final_label} className="text-sm" /> : null}
          <p className="text-xs text-muted-foreground">{whyFinal(rec, operational)}</p>
        </Step>
      </div>
      {(rec.rule_check || rec.recorded) && (
        <footer className="flex flex-wrap gap-x-6 gap-y-1 border-t px-4 py-2 text-xs text-muted-foreground">
          {rec.rule_check && config !== "A" && (
            <p className="flex gap-1">
              {rec.rule_check.agrees ? (
                <Check className="mt-0.5 size-3.5 shrink-0 text-success" aria-hidden />
              ) : (
                <CircleHelp className="mt-0.5 size-3.5 shrink-0" aria-hidden />
              )}
              <span>
                Rules (config A) would say{" "}
                <span className="font-medium text-foreground">
                  {LABELS[rec.rule_check.rule_label]}
                  {rec.rule_check.rule_abstain_reason && ` (${ABSTAIN_REASONS[rec.rule_check.rule_abstain_reason].toLowerCase()})`}
                </span>
                {rec.rule_check.agrees ? ": they agree." : ": they differ."} A diagnostic: it never decides.
              </span>
            </p>
          )}
          {rec.recorded && (
            <p className="flex gap-1">
              {rec.recorded.final_label === rec.final_label ? (
                <Check className="mt-0.5 size-3.5 shrink-0 text-success" aria-hidden />
              ) : (
                <X className="mt-0.5 size-3.5 shrink-0 text-danger" aria-hidden />
              )}
              <span>
                The frozen {rec.recorded.date} run ({rec.recorded.model}) ended with{" "}
                <span className="font-medium text-foreground">
                  {rec.recorded.final_label ? LABELS[rec.recorded.final_label] : "no label"}
                </span>
                {rec.recorded.final_label === rec.final_label ? ": this replay matches it." : ": this replay differs."}
              </span>
            </p>
          )}
        </footer>
      )}
    </section>
  );
}

function whyFinal(rec: RecommendationOut, operational: boolean): string {
  if (rec.override) return "§6.4: a missing authorization is always escalated, whatever was proposed.";
  if (operational && rec.cause) return `${CAUSES[rec.cause]}: an operational failure, not a judgement on the invoice.`;
  if (rec.cause === "validator") return "The proposal failed validation, so code abstains instead of passing it on.";
  if (rec.final_label === "abstain")
    return `${rec.abstain_reason ? ABSTAIN_REASONS[rec.abstain_reason] : "Abstained"}: the case goes to a person without a recommendation.`;
  return "The proposal passed validation, so its label stands. It is a recommendation: nothing is paid or posted.";
}

function Step({
  icon: Icon,
  tone,
  title,
  children,
}: {
  icon: typeof Cog;
  tone: "ai" | "code";
  title: string;
  children: ReactNode;
}) {
  return (
    <div className={cn("space-y-1.5 px-4 py-3", tone === "ai" ? "bg-ai-bg/40" : "bg-surface")}>
      <p className={cn("flex items-center gap-1.5 text-xs font-medium", tone === "ai" ? "text-ai" : "text-muted-foreground")}>
        <Icon className="size-3.5" aria-hidden /> {title}
      </p>
      {children}
    </div>
  );
}

function Arrow() {
  return (
    <div className="hidden items-center bg-surface px-1 md:flex" aria-hidden>
      <ArrowRight className="size-4 text-muted-foreground" />
    </div>
  );
}

/** Rules, recorded or live: always stated beside a result, never implied. */
export function ModeTag({ mode, config }: { mode: InvestigationMode; config: ConfigName }) {
  if (mode === "rules") return <StatusPill tone="neutral" icon={Cog} label="Rules · deterministic · no model" />;
  if (mode === "recorded")
    return (
      <span className="inline-flex items-center gap-1 rounded-md border border-ai/30 bg-ai-bg px-1.5 py-0.5 text-xs font-medium text-ai">
        <Sparkles className="size-3.5" aria-hidden /> Recorded {config} · replayed, no API call
      </span>
    );
  return (
    <span className="inline-flex items-center gap-1 rounded-md border border-danger/30 bg-danger-bg px-1.5 py-0.5 text-xs font-medium text-danger">
      <Sparkles className="size-3.5" aria-hidden /> Live · paid model call
    </span>
  );
}

/** §6.1: the credit-note amounts, computed by code from the records with Decimal. */
export function ImpactPanel({ rec }: { rec: RecommendationOut }) {
  return (
    <section aria-labelledby="impact-heading" className="rounded-md border bg-surface">
      <header className="border-b px-4 py-2.5">
        <h3 id="impact-heading" className="text-sm font-semibold">
          Financial impact
        </h3>
        <p className="text-xs text-muted-foreground">
          Computed by code from the invoice and PO lines in exact decimals. The model never supplies an amount.
        </p>
      </header>
      {rec.impact ? (
        <dl className="grid grid-cols-3 divide-x text-center">
          <Figure label="Net overbilled" value={rec.impact.net_difference} />
          <Figure label="Tax on it" value={rec.impact.tax_difference} />
          <Figure label="Credit note (gross)" value={rec.impact.gross_difference} strong />
        </dl>
      ) : (
        <p className="px-4 py-3 text-sm text-muted-foreground">
          {rec.impact_suppressed === "no_overbill"
            ? "No credit note amount: the lines are not actually overbilled."
            : rec.final_label === "hold_for_credit_note"
              ? "No amount could be computed."
              : `No credit note applies to ${rec.final_label ? `“${LABELS[rec.final_label]}”` : "this result"}.`}
        </p>
      )}
    </section>
  );
}

function Figure({ label, value, strong }: { label: string; value: string; strong?: boolean }) {
  return (
    <div className="px-3 py-3">
      <dt className="text-xs text-muted-foreground">{label}</dt>
      <dd className={cn("mt-0.5 text-base", strong && "font-semibold text-discrepancy")}>
        <Amount value={value} />
      </dd>
    </div>
  );
}

/** The model's rationale: untrusted text, shown verbatim as text. */
export function Rationale({ rec, config }: { rec: RecommendationOut; config: ConfigName }) {
  if (!rec.rationale) return null;
  return (
    <section aria-labelledby="rationale-heading" className="rounded-md border border-ai/25 bg-ai-bg/30">
      <header className="flex items-center gap-1.5 px-4 pt-2.5 text-xs font-medium text-ai">
        <Sparkles className="size-3.5" aria-hidden />
        <h3 id="rationale-heading">{config === "A" ? "Rules' explanation" : "The model's rationale"}</h3>
        <span className="font-normal text-muted-foreground">
          · {config === "A" ? "generated from a template" : "untrusted: the claims below are what was checked"}
        </span>
      </header>
      <p className="px-4 pt-1 pb-3 text-[13px] leading-relaxed whitespace-pre-wrap [overflow-wrap:anywhere]">{rec.rationale}</p>
    </section>
  );
}

/** Each claim with its citation and the validator's verdict on it. */
export function ClaimList({
  rec,
  focus,
  onFocus,
}: {
  rec: RecommendationOut;
  focus: Focus | null;
  onFocus: (focus: Focus) => void;
}) {
  return (
    <section aria-labelledby="claims-heading" className="rounded-md border bg-surface">
      <header className="border-b px-4 py-2.5">
        <h3 id="claims-heading" className="text-sm font-semibold">
          Claims and citations
        </h3>
        <p className="text-xs text-muted-foreground">
          Each claim states one value and cites the record it came from. Click a citation to open the record.
        </p>
      </header>
      {rec.claims.length === 0 ? (
        <p className="px-4 py-3 text-sm text-muted-foreground">No claims were made.</p>
      ) : (
        <ul className="divide-y">
          {rec.claims.map((claim) => {
            const ok = claimPasses(claim);
            const active = focus?.claim?.index === claim.index && focus.evidenceId === claim.evidence_id;
            return (
              <li key={claim.index} className={cn("flex gap-2 px-4 py-2 text-[13px]", active && "bg-highlight/40")}>
                {ok ? (
                  <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-label="Holds" role="img" />
                ) : (
                  <X className="mt-0.5 size-4 shrink-0 text-danger" aria-label="Rejected" role="img" />
                )}
                <div className="min-w-0 flex-1 space-y-1">
                  <p>
                    <span className="font-medium">{CLAIM_FIELDS[claim.field]?.label ?? claim.field}</span>
                    {claim.item_code && <span className="num text-xs text-muted-foreground"> · {claim.item_code}</span>}{" "}
                    = <span className="num font-semibold [overflow-wrap:anywhere]">{claim.value}</span>
                  </p>
                  <div className="flex flex-wrap items-center gap-1.5">
                    <EvidenceChip
                      id={claim.evidence_id}
                      active={active}
                      tone={ok ? "pass" : "fail"}
                      onSelect={() => onFocus({ evidenceId: claim.evidence_id, claim })}
                    />
                    {!ok && (
                      <span className="text-xs text-danger">
                        {claim.failures.map((f) => describeFailure(f).text).join("; ")}
                      </span>
                    )}
                  </div>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

/** The final output exactly as produced: for auditing, never interpreted here. */
export function RawOutput({ rec }: { rec: RecommendationOut }) {
  if (!rec.raw_output) return null;
  return (
    <details className="rounded-md border bg-surface text-xs">
      <summary className="cursor-pointer px-4 py-2.5 text-sm font-medium">Raw final output (verbatim, untrusted)</summary>
      <pre className="num max-h-80 overflow-auto border-t bg-background p-3 text-[11px] leading-snug whitespace-pre-wrap [overflow-wrap:anywhere]">
        {pretty(rec.raw_output)}
      </pre>
    </details>
  );
}

function pretty(text: string): string {
  try {
    return JSON.stringify(JSON.parse(text), null, 2);
  } catch {
    return text;
  }
}
