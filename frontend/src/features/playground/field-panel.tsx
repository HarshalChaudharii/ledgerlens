"use client";

import { AlertTriangle, MapPin, PencilLine, Plus, Trash2 } from "lucide-react";
import type { ReactNode } from "react";

import { cn } from "cn";

import { Amount } from "@/components/domain/amount";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import type { Validation } from "@/lib/api/hooks";

import {
  HEADER_FIELDS,
  LINE_FIELDS,
  TOTAL_FIELDS,
  withLine,
  withoutLine,
  type Draft,
  type DraftLine,
} from "./draft";

export type FieldMarks = {
  located: ReadonlyMap<string, string>;
  edited: ReadonlySet<string>;
  issues: ReadonlyMap<string, string[]>;
};

type Props = {
  draft: Draft;
  onChange: (draft: Draft) => void;
  marks: FieldMarks;
  active: string | null;
  onSelect: (path: string, label: string) => void;
  recomputed: Validation["recomputed"] | undefined;
  readOnly: boolean;
};

function Markers({ path, marks }: { path: string; marks: FieldMarks }) {
  const issues = marks.issues.get(path);
  return (
    <span className="flex shrink-0 items-center gap-0.5">
      {marks.located.has(path) && (
        <MapPin className="size-3.5 text-primary" aria-label="Located in the PDF" role="img" />
      )}
      {marks.edited.has(path) && (
        <PencilLine className="size-3.5 text-ai" aria-label="Edited by you" role="img" />
      )}
      {issues && (
        <AlertTriangle
          className="size-3.5 text-danger"
          aria-label={`Issue: ${issues.join("; ")}`}
          role="img"
        />
      )}
    </span>
  );
}

function fieldClass(path: string, marks: FieldMarks, active: string | null, numeric = false) {
  return cn(
    "h-7 bg-surface px-2 text-[13px]",
    numeric && "num text-right",
    marks.edited.has(path) && "border-ai/50 bg-ai-bg/40",
    marks.issues.has(path) && "border-danger/60 bg-danger-bg/40",
    active === path && "ring-2 ring-highlight-outline/40",
  );
}

function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="space-y-2 border-b px-4 py-3 last:border-b-0">
      <div className="flex items-center justify-between">
        <h3 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">{title}</h3>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function FieldPanel({ draft, onChange, marks, active, onSelect, recomputed, readOnly }: Props) {
  const set = (key: keyof Omit<Draft, "lines">, value: string) => onChange({ ...draft, [key]: value });
  const setLine = (index: number, key: LineField["key"], value: string) =>
    onChange({
      ...draft,
      lines: draft.lines.map((line, i) => (i === index ? { ...line, [key]: value } : line)),
    });

  return (
    <div>
      <Section title="Header">
        <div className="grid grid-cols-[9rem_1fr] items-center gap-x-3 gap-y-1.5">
          {HEADER_FIELDS.map((field) => {
            const id = `field-${field.key}`;
            return (
              <FieldRow key={field.key} id={id} label={field.label} optional={"optional" in field}>
                <Input
                  id={id}
                  value={draft[field.key]}
                  readOnly={readOnly}
                  placeholder={"hint" in field ? field.hint : undefined}
                  aria-invalid={marks.issues.has(field.key) || undefined}
                  onFocus={() => onSelect(field.key, field.label)}
                  onChange={(e) => set(field.key, e.target.value)}
                  className={fieldClass(field.key, marks, active, field.key === "invoice_date")}
                />
                <Markers path={field.key} marks={marks} />
              </FieldRow>
            );
          })}
          <FieldRow id="field-notes" label="Notes" optional>
            <Textarea
              id="field-notes"
              value={draft.notes}
              readOnly={readOnly}
              rows={2}
              onFocus={() => onSelect("notes", "Notes")}
              onChange={(e) => set("notes", e.target.value)}
              className="min-h-14 bg-surface px-2 py-1 text-[13px]"
            />
            <span className="w-4" />
          </FieldRow>
        </div>
        <p className="text-xs text-muted-foreground">
          Notes are untrusted invoice text: shown as plain text and never followed as instructions.
        </p>
      </Section>

      <Section
        title={`Line items (${draft.lines.length})`}
        aside={
          !readOnly && (
            <Button variant="ghost" size="xs" onClick={() => onChange(withLine(draft))}>
              <Plus aria-hidden /> Add line
            </Button>
          )
        }
      >
        <ol className="space-y-2">
          {draft.lines.map((line, index) => (
            <li key={index} className="rounded-md border bg-background/60 p-2">
              <div className="mb-1.5 flex items-center gap-2">
                <span className="num text-xs font-medium text-muted-foreground">Line {index + 1}</span>
                {!readOnly && draft.lines.length > 1 && (
                  <Button
                    variant="ghost"
                    size="icon-xs"
                    className="ml-auto"
                    aria-label={`Remove line ${index + 1}`}
                    onClick={() => onChange(withoutLine(draft, index))}
                  >
                    <Trash2 aria-hidden />
                  </Button>
                )}
              </div>
              <div className="grid grid-cols-[7rem_minmax(0,1fr)] gap-x-2 gap-y-2">
                {LINE_FIELDS.slice(0, 2).map((f) => (
                  <LineCell key={f.key} {...{ f, index, line, marks, active, onSelect, readOnly, setLine, recomputed }} />
                ))}
              </div>
              <div className="mt-2 grid grid-cols-3 gap-2 @min-[27rem]:grid-cols-[4rem_minmax(0,1fr)_3.5rem_minmax(0,1.2fr)_minmax(0,1fr)]">
                {LINE_FIELDS.slice(2).map((f) => (
                  <LineCell key={f.key} {...{ f, index, line, marks, active, onSelect, readOnly, setLine, recomputed }} />
                ))}
              </div>
            </li>
          ))}
        </ol>
      </Section>

      <Section title="Totals">
        <div className="ml-auto grid max-w-sm grid-cols-[7rem_1fr] items-center gap-x-3 gap-y-1.5">
          {TOTAL_FIELDS.map((field) => {
            const id = `field-${field.key}`;
            const expected = recomputed?.[field.key];
            return (
              <FieldRow key={field.key} id={id} label={field.label}>
                <div className="flex-1">
                  <Input
                    id={id}
                    value={draft[field.key]}
                    readOnly={readOnly}
                    aria-invalid={marks.issues.has(field.key) || undefined}
                    onFocus={() => onSelect(field.key, field.label)}
                    onChange={(e) => set(field.key, e.target.value)}
                    className={fieldClass(field.key, marks, active, true)}
                  />
                  {expected !== undefined && marks.issues.has(field.key) && (
                    <div className="num mt-0.5 text-right text-xs text-danger">
                      recomputed <Amount value={expected} />
                    </div>
                  )}
                </div>
                <Markers path={field.key} marks={marks} />
              </FieldRow>
            );
          })}
        </div>
      </Section>
    </div>
  );
}

type LineField = (typeof LINE_FIELDS)[number];

function LineCell({
  f,
  index,
  line,
  marks,
  active,
  onSelect,
  readOnly,
  setLine,
  recomputed,
}: {
  f: LineField;
  index: number;
  line: DraftLine;
  marks: FieldMarks;
  active: string | null;
  onSelect: (path: string, label: string) => void;
  readOnly: boolean;
  setLine: (index: number, key: LineField["key"], value: string) => void;
  recomputed: Validation["recomputed"] | undefined;
}) {
  const path = `lines[${index}].${f.key}`;
  const label = `Line ${index + 1} ${f.label.toLowerCase()}`;
  const id = `field-lines-${index}-${f.key}`;
  const numeric = "numeric" in f;
  const expected =
    f.key === "line_net" || f.key === "line_tax" ? recomputed?.lines[index]?.[f.key] : undefined;
  return (
    <div className="min-w-0">
      <div className="mb-0.5 flex items-center gap-1">
        <label htmlFor={id} className="text-[11px] text-muted-foreground">
          {f.label}
          <span className="sr-only"> of line {index + 1}</span>
        </label>
        <Markers path={path} marks={marks} />
      </div>
      <Input
        id={id}
        value={line[f.key]}
        readOnly={readOnly}
        aria-label={label}
        aria-invalid={marks.issues.has(path) || undefined}
        onFocus={() => onSelect(path, label)}
        onChange={(e) => setLine(index, f.key, e.target.value)}
        className={fieldClass(path, marks, active, numeric)}
      />
      {expected !== undefined && marks.issues.has(path) && (
        <div className="num mt-0.5 text-right text-[11px] text-danger">
          expected <Amount value={expected} />
        </div>
      )}
    </div>
  );
}

function FieldRow({
  id,
  label,
  optional = false,
  children,
}: {
  id: string;
  label: string;
  optional?: boolean;
  children: ReactNode;
}) {
  return (
    <>
      <label htmlFor={id} className="text-[13px] text-muted-foreground">
        {label}
        {optional && <span className="sr-only"> (optional)</span>}
      </label>
      <div className="flex items-start gap-1">{children}</div>
    </>
  );
}
