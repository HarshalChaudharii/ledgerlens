"use client";

import { CheckCircle2, Clock, History, Loader2, PenLine, UserRound } from "lucide-react";
import { useId, useState, useSyncExternalStore, type FormEvent } from "react";

import { cn } from "cn";

import { LABELS } from "@/components/domain/labels";
import { ProblemAlert } from "@/components/domain/problem-alert";
import { LabelPill, StatusPill } from "@/components/domain/status";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import {
  useRecordReview,
  useReviews,
  type OverrideLabel,
  type RecommendationOut,
  type ReviewOut,
} from "@/lib/api/hooks";
import { formatDateTime } from "@/lib/format";

const REVIEWER_KEY = "ledgerlens.reviewer";

/** The reviewer's name is remembered in this browser only: there is no login (ADR-0004). */
function useReviewerName(): [string, (name: string) => void] {
  const stored = useSyncExternalStore(
    (notify) => {
      window.addEventListener("storage", notify);
      return () => window.removeEventListener("storage", notify);
    },
    () => {
      try {
        return window.localStorage.getItem(REVIEWER_KEY) ?? "";
      } catch {
        return "";
      }
    },
    () => "",
  );
  const [typed, setTyped] = useState<string | null>(null);
  return [
    typed ?? stored,
    (name) => {
      setTyped(name);
      try {
        window.localStorage.setItem(REVIEWER_KEY, name.trim());
      } catch {
        // Storage is optional. The current form retains the typed name.
      }
    },
  ];
}

/** The current human decision on a recommendation, in one line with its icon. */
export function ReviewState({ review, compact = false }: { review: ReviewOut | null; compact?: boolean }) {
  if (!review) return <StatusPill tone="neutral" icon={Clock} label="Pending review" />;
  const who = compact ? "" : ` · ${review.reviewer_name}`;
  const wrap = "max-w-full whitespace-normal [overflow-wrap:anywhere]";
  return review.decision === "accept" ? (
    <StatusPill tone="success" icon={CheckCircle2} className={wrap} label={`Accepted${who}`} />
  ) : (
    <StatusPill
      tone="warning"
      className={wrap}
      icon={PenLine}
      label={`Overridden to ${review.override_label ? LABELS[review.override_label] : "—"}${who}`}
    />
  );
}

/**
 * Simulated review (PRODUCT-SPEC §9): accept the recommendation, or override it with another
 * label and a reason. Each review is appended beside the recommendation, which never changes;
 * nothing is paid, posted or rejected.
 */
export function ReviewPanel({ rec, runId }: { rec: RecommendationOut; runId: number }) {
  const history = useReviews(rec.id);
  const record = useRecordReview(rec.id, runId);
  const [decision, setDecision] = useState<"accept" | "override">("accept");
  const [label, setLabel] = useState<OverrideLabel | "">("");
  const [reason, setReason] = useState("");
  const [reviewer, setReviewer] = useReviewerName();
  const ids = { label: useId(), reason: useId(), reviewer: useId() };

  const allowed = history.data?.allowed_overrides ?? [];
  const reviews = history.data?.reviews ?? [];
  const override = decision === "override";
  const ready =
    history.isSuccess && !history.isFetching && history.data.reviewable &&
    history.data.recommendation_id === rec.id && history.data.final_label === rec.final_label;
  const complete = ready && reviewer.trim() !== "" &&
    (!override || (label !== "" && allowed.includes(label) && reason.trim() !== ""));

  function submit(event: FormEvent) {
    event.preventDefault();
    if (!complete || record.isPending) return;
    record.mutate(
      {
        decision,
        override_label: override && label !== "" ? label : null,
        reason: reason.trim() || null,
        reviewer_name: reviewer.trim(),
      },
      {
        onSuccess: () => {
          setReason("");
          setLabel("");
          setDecision("accept");
        },
      },
    );
  }

  return (
    <section aria-labelledby="review-heading" className="rounded-md border bg-surface">
      <header className="flex flex-wrap items-center gap-2 border-b px-4 py-2.5">
        <h3 id="review-heading" className="text-sm font-semibold">
          Human review
        </h3>
        <ReviewState review={history.isSuccess ? reviews[0] ?? null : rec.review} />
        <span className="ml-auto text-xs text-muted-foreground">
          Simulated: recorded beside the recommendation, never applied to the invoice
        </span>
      </header>
      <div className="grid min-w-0 grid-cols-1 gap-px bg-border md:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
        <form onSubmit={submit} className="space-y-3 bg-surface px-4 py-3" aria-describedby="review-note">
          <div role="radiogroup" aria-label="Decision" className="inline-flex rounded-md border bg-surface p-0.5">
            {(
              [
                ["accept", `Accept ${rec.final_label ? `“${LABELS[rec.final_label]}”` : ""}`],
                ["override", "Override"],
              ] as const
            ).map(([value, text]) => (
              <button
                key={value}
                type="button"
                role="radio"
                aria-checked={decision === value}
                onClick={() => setDecision(value)}
                className="rounded px-2.5 py-1 text-xs font-medium text-muted-foreground aria-checked:bg-accent aria-checked:text-accent-foreground"
              >
                {text}
              </button>
            ))}
          </div>
          {override && (
            <div className="grid gap-3 sm:grid-cols-2">
              <label htmlFor={ids.label} className="flex flex-col gap-1 text-xs font-medium">
                <span>Your label</span>
                <select
                  id={ids.label}
                  required
                  value={label}
                  onChange={(e) => setLabel(e.target.value as OverrideLabel | "")}
                  className="h-8 w-full rounded-md border bg-surface px-2 text-[13px] font-normal"
                >
                  <option value="">Choose a label…</option>
                  {allowed.map((option) => (
                    <option key={option} value={option}>
                      {LABELS[option]}
                    </option>
                  ))}
                </select>
              </label>
              <p className="self-end text-xs text-muted-foreground">
                From the closed set. Abstain is not offered: a reviewer decides.
              </p>
            </div>
          )}
          <label htmlFor={ids.reason} className="block space-y-1 text-xs font-medium">
            <span>
              Reason {override ? <span className="text-danger">(required)</span> : <span className="font-normal text-muted-foreground">(optional)</span>}
            </span>
            <Textarea
              id={ids.reason}
              value={reason}
              maxLength={2000}
              required={override}
              rows={2}
              onChange={(e) => setReason(e.target.value)}
              placeholder={override ? "Why the recommendation is wrong, citing the evidence" : "A note for the audit trail"}
              className="text-[13px]"
            />
          </label>
          <div className="flex flex-wrap items-end gap-3">
            <label htmlFor={ids.reviewer} className="flex flex-col gap-1 text-xs font-medium">
              <span>Reviewer</span>
              <Input
                id={ids.reviewer}
                value={reviewer}
                maxLength={200}
                required
                onChange={(e) => setReviewer(e.target.value)}
                placeholder="Your name"
                className="h-8 w-56 text-[13px]"
              />
            </label>
            <Button type="submit" size="sm" disabled={!complete || record.isPending}>
              {record.isPending && <Loader2 className="animate-spin" aria-hidden />}
              Record review
            </Button>
          </div>
          <p id="review-note" className="text-xs text-muted-foreground">
            Reviews are append-only: a new one becomes the current decision and earlier ones stay in the history. The
            recommendation, its evidence and the validator&apos;s outcome above never change, and reviews feed no metric.
          </p>
          {record.error && <ProblemAlert error={record.error} title="The review was not recorded" />}
        </form>
        <div className="bg-surface px-4 py-3">
          <p className="mb-2 flex items-center gap-1.5 text-xs font-medium text-muted-foreground">
            <History className="size-3.5" aria-hidden /> History
            {reviews.length > 0 && <span className="num">· {reviews.length}</span>}
          </p>
          {history.error ? (
            <ProblemAlert error={history.error} title="Could not load the history" onRetry={() => void history.refetch()} />
          ) : history.isPending ? (
            <div className="h-16 animate-pulse rounded bg-muted" aria-label="Loading reviews" />
          ) : reviews.length === 0 ? (
            <p className="text-sm text-muted-foreground">No review yet.</p>
          ) : (
            <ol className="space-y-2" aria-live="polite">
              {reviews.map((review, i) => (
                <ReviewEntry key={review.id} review={review} current={i === 0} />
              ))}
            </ol>
          )}
        </div>
      </div>
    </section>
  );
}

function ReviewEntry({ review, current }: { review: ReviewOut; current: boolean }) {
  return (
    <li className={cn("space-y-1 rounded border px-3 py-2 text-[13px]", !current && "opacity-75")}>
      <div className="flex flex-wrap items-center gap-2">
        <ReviewState review={review} compact />
        {current && <span className="text-[11px] font-medium text-primary">current</span>}
        <span className="ml-auto text-[11px] text-muted-foreground">{formatDateTime(review.created_at)}</span>
      </div>
      {review.decision === "override" && (
        <p className="flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
          <LabelPill label={review.reviewed_label} className="px-1 py-0 text-[11px]" /> →
          {review.override_label && <LabelPill label={review.override_label} className="px-1 py-0 text-[11px]" />}
        </p>
      )}
      {review.reason && <p className="whitespace-pre-wrap [overflow-wrap:anywhere]">{review.reason}</p>}
      <p className="flex min-w-0 items-center gap-1 text-xs text-muted-foreground">
        <UserRound className="size-3.5 shrink-0" aria-hidden />
        <span className="min-w-0 [overflow-wrap:anywhere]">{review.reviewer_name}</span>
      </p>
    </li>
  );
}
