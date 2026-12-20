import { AlertCircle, RotateCw } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api/client";

/**
 * An API error as an alert. The problem's text is rendered as plain text (never HTML). Retry,
 * where offered, only re-sends on an explicit click.
 */
export function ProblemAlert({
  error,
  title,
  onRetry,
}: {
  error: unknown;
  title?: string;
  onRetry?: () => void;
}) {
  const problem = error instanceof ApiError ? error.problem : null;
  return (
    <Alert variant="destructive" aria-live="polite">
      <AlertCircle aria-hidden />
      <AlertTitle>{title ?? problem?.title ?? "Something went wrong"}</AlertTitle>
      <AlertDescription>
        <p>{problem?.detail ?? (error instanceof Error ? error.message : "Unknown error")}</p>
        {problem && (
          <p className="num text-xs text-muted-foreground">
            {problem.code} · HTTP {problem.status || "—"}
          </p>
        )}
        {onRetry && (
          <Button variant="outline" size="xs" className="mt-2" onClick={onRetry}>
            <RotateCw aria-hidden /> Retry
          </Button>
        )}
      </AlertDescription>
    </Alert>
  );
}
