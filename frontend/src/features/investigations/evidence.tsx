"use client";

import { FileSearch, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "cn";

import { CLAIM_FIELDS, EVIDENCE_KINDS, TOOLS } from "@/components/domain/labels";
import type { RecommendationOut } from "@/lib/api/hooks";

import { splitItemPrice } from "./text";

type Claim = RecommendationOut["claims"][number];
type Evidence = RecommendationOut["evidence"][number];

/** What the user pointed at: an evidence id, and the claim that cited it, if any. */
export type Focus = { evidenceId: string; claim: Claim | null };

/** A citation chip: an evidence id that opens its record in the evidence panel. */
export function EvidenceChip({
  id,
  active,
  onSelect,
  tone = "neutral",
}: {
  id: string;
  active: boolean;
  onSelect: () => void;
  tone?: "neutral" | "pass" | "fail";
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      title={`Open ${id}`}
      className={cn(
        "num inline-flex max-w-full items-center rounded border px-1.5 py-0.5 text-left text-[11px] [overflow-wrap:anywhere] hover:border-primary hover:text-primary focus-visible:outline-2 focus-visible:outline-ring",
        tone === "fail" ? "border-danger/30 bg-danger-bg/50" : "bg-surface",
        active && "border-highlight-outline bg-highlight text-foreground",
      )}
    >
      {id}
    </button>
  );
}

/**
 * The record behind a citation, as this investigation was shown it. The field a claim cites is
 * highlighted, and in a contract clause, the claimed value. The highlight is a reading aid: the
 * validator's verdict on the claim is beside it, and only that decides.
 */
export function EvidencePanel({ rec, focus }: { rec: RecommendationOut; focus: Focus | null }) {
  if (!focus) {
    return (
      <Panel>
        <div className="flex flex-col items-center gap-2 px-4 py-10 text-center text-sm text-muted-foreground">
          <FileSearch className="size-6" aria-hidden />
          <p className="font-medium text-foreground">Select a citation</p>
          <p>
            Click an evidence id in a claim or a tool call to see the record it points to and what the
            validator checked against.
          </p>
          <p className="text-xs">
            {rec.evidence.length} record{rec.evidence.length === 1 ? "" : "s"} returned to this
            investigation.
          </p>
        </div>
      </Panel>
    );
  }
  const record = rec.evidence.find((e) => e.evidence_id === focus.evidenceId);
  const steps = rec.trace.filter((s) => s.evidence_ids.includes(focus.evidenceId));
  const claim = focus.claim;
  const field = claim && record ? CLAIM_FIELDS[claim.field]?.sources[record.kind] : undefined;
  return (
    <Panel>
      <header className="space-y-1 border-b px-4 py-3">
        <p className="text-xs text-muted-foreground">
          {record ? (EVIDENCE_KINDS[record.kind] ?? record.kind) : "Citation"}
        </p>
        <p className="num text-sm font-medium [overflow-wrap:anywhere]">{focus.evidenceId}</p>
        {steps.length > 0 && (
          <p className="text-xs text-muted-foreground">
            Returned by{" "}
            {steps.map((s, i) => (
              <span key={s.step}>
                {i > 0 && ", "}step {s.step} ({TOOLS[s.tool] ?? s.tool})
              </span>
            ))}
          </p>
        )}
      </header>
      {!record ? (
        <div className="flex gap-2 p-4 text-sm">
          <ShieldAlert className="mt-0.5 size-4 shrink-0 text-danger" aria-hidden />
          <p>
            <span className="font-medium">No such record was returned to this investigation.</span> The
            citation is invented, stale or outside its scope, so the validator rejected it
            (unknown_evidence).
          </p>
        </div>
      ) : (
        <div className="space-y-3 p-4">
          {claim && (
            <ClaimContext claim={claim} field={field} />
          )}
          <Fields record={record} highlight={field ?? null} />
          {record.text !== null && (
            <ContractText record={record} claim={field === null ? claim : null} />
          )}
        </div>
      )}
    </Panel>
  );
}

function Panel({ children }: { children: ReactNode }) {
  return (
    <section aria-label="Evidence" aria-live="polite" className="rounded-md border bg-surface">
      {children}
    </section>
  );
}

function ClaimContext({ claim, field }: { claim: Claim; field: string | null | undefined }) {
  const label = CLAIM_FIELDS[claim.field]?.label ?? claim.field;
  const ok = claim.structural && claim.failures.length === 0;
  return (
    <div className={cn("rounded border px-3 py-2 text-[13px]", ok ? "border-success/30 bg-success-bg/40" : "border-danger/30 bg-danger-bg/40")}>
      <p>
        The claim: <span className="font-medium">{label}</span>
        {claim.item_code && (
          <>
            {" "}of <span className="num">{claim.item_code}</span>
          </>
        )}{" "}
        is <span className="num font-semibold">{claim.value}</span>
      </p>
      <p className="text-xs text-muted-foreground">
        {field === undefined
          ? "This kind of record cannot hold that field."
          : field === null
            ? "Checked against the prices the clause text states for the item."
            : (
                <>
                  Checked against the record&apos;s <span className="num">{field}</span> field.
                </>
              )}{" "}
        {ok ? "The validator found the value." : `The validator rejected it: ${claim.failures.join(", ")}.`}
      </p>
    </div>
  );
}

function Fields({ record, highlight }: { record: Evidence; highlight: string | null }) {
  const entries = Object.entries(record.fields);
  const meta: [string, string][] = [
    ...(record.item_code ? ([["item", record.item_code]] as [string, string][]) : []),
    ...(record.contract_id ? ([["contract", record.contract_id]] as [string, string][]) : []),
    ...(record.version ? ([["version", record.version]] as [string, string][]) : []),
  ];
  if (entries.length === 0 && meta.length === 0) return null;
  return (
    <dl className="grid grid-cols-[minmax(8rem,auto)_1fr] overflow-hidden rounded border text-[13px]">
      {[...meta, ...entries].map(([key, value]) => {
        const on = key === highlight;
        return (
          <div key={key} className={cn("contents", on && "[&>*]:bg-highlight")}>
            <dt className={cn("num border-b px-2 py-1 text-xs text-muted-foreground", on && "font-semibold text-foreground")}>
              {key}
            </dt>
            <dd className={cn("num border-b px-2 py-1 [overflow-wrap:anywhere]", on && "font-semibold")}>
              {value}
              {on && <span className="sr-only"> (the cited field)</span>}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

function ContractText({ record, claim }: { record: Evidence; claim: Claim | null }) {
  const text = record.text ?? "";
  const parts = claim ? splitItemPrice(text, claim.value, claim.item_code) : [text];
  return (
    <figure className="space-y-1">
      <figcaption className="text-xs text-muted-foreground">
        Contract text, as retrieved. Untrusted: shown as text, never followed.
      </figcaption>
      <blockquote className="max-h-72 overflow-auto rounded border bg-background px-3 py-2 text-[13px] leading-relaxed whitespace-pre-wrap">
        {parts.map((part, i) =>
          i % 2 === 1 ? (
            <mark key={i} className="rounded-sm bg-highlight px-0.5 font-semibold text-foreground outline outline-1 outline-highlight-outline">
              {part}
            </mark>
          ) : (
            <span key={i}>{part}</span>
          ),
        )}
      </blockquote>
    </figure>
  );
}
