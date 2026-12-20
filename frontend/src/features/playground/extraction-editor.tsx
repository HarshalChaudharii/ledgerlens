"use client";

import { AlertTriangle, CheckCircle2, Loader2, Lock, Send, Undo2 } from "lucide-react";
import Link from "next/link";
import { useEffect, useMemo, useState } from "react";

import { ProblemAlert } from "@/components/domain/problem-alert";
import { RoutePill, StatusPill, ValidationStatus } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { useAccept, useValidation, type AcceptOut, type Extraction, type Validation } from "@/lib/api/hooks";
import { formatUsd } from "@/lib/format";

import { asInvoice, draftOf, editedPaths, issuePath, payloadOf, type Draft } from "./draft";
import { FieldPanel, type FieldMarks } from "./field-panel";

const DEBOUNCE_MS = 300;

function useDebounced<T>(value: T, delay: number): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delay);
    return () => clearTimeout(timer);
  }, [value, delay]);
  return debounced;
}

const BASIS = {
  none: "Offline · no cost",
  recorded: "Recorded run · historical cost",
  live: "Live · charged",
} as const;

/**
 * One extraction, as an editable invoice. Every edit is re-validated by the API (offline,
 * stateless); accepting stores the invoice and matches it in this workspace, once.
 */
export function ExtractionEditor({
  extraction,
  active,
  onSelect,
}: {
  extraction: Extraction;
  active: string | null;
  onSelect: (path: string, label: string) => void;
}) {
  const original = useMemo(() => draftOf(extraction), [extraction]);
  const [draft, setDraft] = useState<Draft>(original);
  const accepted = extraction.accepted_invoice_id !== null;

  const payload = useMemo(() => payloadOf(draft), [draft]);
  const debounced = useDebounced(payload, DEBOUNCE_MS);
  const edited = useMemo(() => editedPaths(original, draft), [original, draft]);
  const dirty = edited.size > 0;

  // Unedited, the stored validation is the answer; an edit asks the API again.
  const live = useValidation(dirty ? debounced : null);
  const fresh = !dirty || (debounced === payload && !live.isPlaceholderData && live.isSuccess);
  const validation: Validation | undefined = dirty ? live.data : extraction.validation;

  const marks: FieldMarks = useMemo(() => {
    const issues = new Map<string, string[]>();
    for (const issue of validation?.issues ?? []) {
      const path = issuePath(issue);
      if (path) issues.set(path, [...(issues.get(path) ?? []), issue.message]);
    }
    return { located: new Set(Object.keys(extraction.locations)), edited: edited, issues };
  }, [validation, extraction.locations, edited]);

  const accept = useAccept(extraction.id, extraction.document_id, extraction.workspace_id);
  const schemaValid = validation?.recomputed !== null && validation !== undefined;
  const canAccept = !accepted && fresh && schemaValid && !accept.isPending;

  return (
    <div className="flex min-h-full flex-col">
      <ExtractionMeta extraction={extraction} />
      <div className="flex-1">
        <FieldPanel
          draft={draft}
          onChange={setDraft}
          marks={marks}
          active={active}
          onSelect={onSelect}
          recomputed={validation?.recomputed}
          readOnly={accepted}
        />
      </div>
      <ValidationPanel validation={validation} checking={dirty && !fresh} />
      <div className="sticky bottom-0 space-y-2 border-t bg-surface px-4 py-3">
        {accept.error && <ProblemAlert error={accept.error} title="Not accepted" />}
        {accept.data && <AcceptResult result={accept.data} />}
        {accepted && !accept.data ? (
          <p className="text-[13px] text-muted-foreground">
            <Lock className="mr-1.5 inline size-3.5 align-[-2px]" aria-hidden />
            Accepted as invoice <span className="num">#{extraction.accepted_invoice_id}</span>
            {extraction.edited_fields.length > 0 && ` with ${extraction.edited_fields.length} edited field(s)`}.
            Matching results appear in the invoice history (M7.2).
          </p>
        ) : (
          !accepted && (
            <div className="flex flex-wrap items-center gap-2">
              <Button onClick={() => accept.mutate(dirty ? asInvoice(payload) : null)} disabled={!canAccept}>
                {accept.isPending ? <Loader2 className="animate-spin" aria-hidden /> : <Send aria-hidden />}
                Accept and match
              </Button>
              {dirty && (
                <Button variant="ghost" size="sm" onClick={() => setDraft(original)}>
                  <Undo2 aria-hidden /> Discard {edited.size} edit{edited.size === 1 ? "" : "s"}
                </Button>
              )}
              <span className="text-xs text-muted-foreground">
                {!schemaValid
                  ? "Correct the schema issues to accept."
                  : validation?.status === "invalid"
                    ? "An invalid invoice can be accepted: it routes to manual review."
                    : "Stores the invoice and runs three-way matching in this workspace."}
              </span>
            </div>
          )
        )}
      </div>
    </div>
  );
}

function ExtractionMeta({ extraction }: { extraction: Extraction }) {
  const usage = extraction.usage;
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 border-b px-4 py-3 text-xs sm:grid-cols-4">
      <div>
        <dt className="text-muted-foreground">Extractor</dt>
        <dd className="num font-medium">{extraction.extractor}</dd>
      </div>
      <div>
        <dt className="text-muted-foreground">Source</dt>
        <dd>
          {extraction.mode === "recorded"
            ? "Recorded M2 run"
            : extraction.text_source === "ocr"
              ? "OCR (Tesseract)"
              : "PDF text layer"}
        </dd>
      </div>
      <div>
        <dt className="text-muted-foreground">{BASIS[usage.cost_basis]}</dt>
        <dd className="num">
          {formatUsd(usage.cost_usd)}
          {usage.cost_basis === "recorded" && <span className="text-muted-foreground"> (not charged)</span>}
        </dd>
      </div>
      <div>
        <dt className="text-muted-foreground">Stored validation</dt>
        <dd>
          <ValidationStatus status={extraction.validation.status} />
        </dd>
      </div>
      {extraction.recorded_from && (
        <div className="col-span-full">
          <dt className="sr-only">Recorded from</dt>
          <dd className="num truncate text-muted-foreground" title={extraction.recorded_from}>
            {extraction.recorded_from}
          </dd>
        </div>
      )}
    </dl>
  );
}

function ValidationPanel({ validation, checking }: { validation: Validation | undefined; checking: boolean }) {
  return (
    <section aria-labelledby="validation-title" className="border-t px-4 py-3" aria-live="polite">
      <div className="mb-2 flex items-center gap-2">
        <h3 id="validation-title" className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Validation (PRODUCT-SPEC §5)
        </h3>
        {validation && <ValidationStatus status={validation.status} />}
        {checking && (
          <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
            <Loader2 className="size-3 animate-spin" aria-hidden /> re-validating
          </span>
        )}
      </div>
      {!validation ? null : validation.issues.length === 0 ? (
        <p className="flex items-center gap-1.5 text-[13px] text-success">
          <CheckCircle2 className="size-3.5" aria-hidden />
          Line nets, taxes, subtotal and total agree with the printed quantities, prices and rates.
        </p>
      ) : (
        <ul className="space-y-1">
          {validation.issues.map((issue, i) => (
            <li key={i} className="flex items-start gap-2 text-[13px]">
              <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-danger" aria-hidden />
              <span>
                <span className="num text-xs text-muted-foreground">
                  {issue.code}
                  {issue.line_index !== null && issue.line_index !== undefined && ` · line ${issue.line_index + 1}`}
                </span>{" "}
                {issue.message}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

const STATUS_LABELS: Record<AcceptOut["status"], string> = {
  matched: "Matched",
  invalid_arithmetic: "Invalid arithmetic",
  unknown_supplier: "Unknown supplier",
  supplier_conflict: "Supplier conflict",
  unmatched_po: "Unmatched PO",
};

function AcceptResult({ result }: { result: AcceptOut }) {
  return (
    <div className="space-y-2 rounded-md border bg-background p-3 text-[13px]" role="status">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">
          Accepted as invoice <span className="num">#{result.invoice_id}</span>
        </span>
        <StatusPill
          tone={result.status === "matched" ? "success" : "danger"}
          icon={result.status === "matched" ? CheckCircle2 : AlertTriangle}
          label={STATUS_LABELS[result.status]}
        />
        <RoutePill route={result.route} />
      </div>
      {result.exceptions.length > 0 && (
        <p>
          Exceptions:{" "}
          {result.exceptions.map((e) => (
            <span key={e.id} className="num mr-2 rounded-md bg-discrepancy-bg px-1.5 py-0.5 text-xs text-discrepancy">
              {e.scenario} #{e.id}
            </span>
          ))}
        </p>
      )}
      {result.reasons.length > 0 && <p className="text-muted-foreground">Reasons: {result.reasons.join(", ")}</p>}
      {result.unmatched_items.length > 0 && (
        <p className="text-muted-foreground">Unmatched items: {result.unmatched_items.join(", ")}</p>
      )}
      {result.edited_fields.length > 0 && (
        <p className="text-muted-foreground">Your edits: {result.edited_fields.join(", ")}</p>
      )}
      <p className="text-xs text-muted-foreground">
        Routing is decided by deterministic matching. The invoice detail and investigation screens
        arrive in M7.2 and M7.3;{" "}
        <Link href={`/w/${result.workspace_id}`} className="text-primary hover:underline">
          back to the workspace
        </Link>
        .
      </p>
    </div>
  );
}
