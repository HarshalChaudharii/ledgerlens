import {
  AlertTriangle,
  Ban,
  CheckCircle2,
  CircleDashed,
  CircleHelp,
  Clock,
  FilePenLine,
  Loader2,
  OctagonX,
  PauseCircle,
  ShieldAlert,
  XCircle,
} from "lucide-react";
import type { ComponentType } from "react";

import { cn } from "cn";

import { LABELS, MATCH_STATUS_LABELS, SCENARIO_LABELS, type Scenario } from "./labels";

/** A state shown with an icon and its text, never by colour alone (WCAG 1.4.1). */
type Tone = "success" | "warning" | "danger" | "neutral" | "progress";

const TONES: Record<Tone, string> = {
  success: "bg-success-bg text-success border-success/20",
  warning: "bg-discrepancy-bg text-discrepancy border-discrepancy/20",
  danger: "bg-danger-bg text-danger border-danger/20",
  neutral: "bg-muted text-muted-foreground border-border",
  progress: "bg-accent text-accent-foreground border-primary/20",
};

type Icon = ComponentType<{ className?: string; "aria-hidden"?: boolean }>;

export function StatusPill({
  tone,
  icon: IconComponent,
  label,
  spin = false,
  className,
}: {
  tone: Tone;
  icon: Icon;
  label: string;
  spin?: boolean;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1 rounded-md border px-1.5 py-0.5 text-xs font-medium whitespace-nowrap",
        TONES[tone],
        className,
      )}
    >
      <IconComponent className={cn("size-3.5", spin && "animate-spin")} aria-hidden />
      {label}
    </span>
  );
}

export function ValidationStatus({ status }: { status: "valid" | "rounding_warning" | "invalid" }) {
  if (status === "valid") return <StatusPill tone="success" icon={CheckCircle2} label="Arithmetic valid" />;
  if (status === "rounding_warning")
    return <StatusPill tone="warning" icon={AlertTriangle} label="Rounding warning" />;
  return <StatusPill tone="danger" icon={XCircle} label="Invalid" />;
}

export function JobStatusPill({
  status,
}: {
  status: "queued" | "running" | "succeeded" | "failed" | "interrupted";
}) {
  switch (status) {
    case "queued":
      return <StatusPill tone="progress" icon={Clock} label="Queued" />;
    case "running":
      return <StatusPill tone="progress" icon={Loader2} label="Running" spin />;
    case "succeeded":
      return <StatusPill tone="success" icon={CheckCircle2} label="Succeeded" />;
    case "failed":
      return <StatusPill tone="danger" icon={OctagonX} label="Failed" />;
    case "interrupted":
      return <StatusPill tone="warning" icon={CircleDashed} label="Interrupted" />;
  }
}

const ROUTE_LABELS = {
  clear: { tone: "success", icon: CheckCircle2, label: "Clear" },
  exceptions: { tone: "warning", icon: AlertTriangle, label: "Exceptions" },
  manual_review: { tone: "danger", icon: OctagonX, label: "Manual review" },
} as const;

export function RoutePill({ route }: { route: keyof typeof ROUTE_LABELS }) {
  const { tone, icon, label } = ROUTE_LABELS[route];
  return <StatusPill tone={tone} icon={icon} label={label} />;
}

export function MatchStatusPill({ status }: { status: keyof typeof MATCH_STATUS_LABELS }) {
  return status === "matched" ? (
    <StatusPill tone="success" icon={CheckCircle2} label={MATCH_STATUS_LABELS.matched} />
  ) : (
    <StatusPill tone="danger" icon={AlertTriangle} label={MATCH_STATUS_LABELS[status]} />
  );
}

/** A detected exception's scenario: amber, with an icon and its name. */
export function ScenarioBadge({ scenario }: { scenario: Scenario }) {
  return <StatusPill tone="warning" icon={AlertTriangle} label={SCENARIO_LABELS[scenario]} />;
}

const LABEL_STYLES: Record<keyof typeof LABELS, { tone: Tone; icon: Icon }> = {
  approve: { tone: "success", icon: CheckCircle2 },
  hold_for_credit_note: { tone: "warning", icon: PauseCircle },
  hold_pending_receipt: { tone: "warning", icon: PauseCircle },
  reject_duplicate: { tone: "danger", icon: Ban },
  escalate_missing_authorization: { tone: "danger", icon: ShieldAlert },
  request_po_amendment: { tone: "progress", icon: FilePenLine },
  abstain: { tone: "neutral", icon: CircleHelp },
};

/** A recommendation label from the closed set, with its icon and name. */
export function LabelPill({ label, className }: { label: keyof typeof LABELS; className?: string }) {
  const { tone, icon } = LABEL_STYLES[label];
  return <StatusPill tone={tone} icon={icon} label={LABELS[label]} className={className} />;
}
