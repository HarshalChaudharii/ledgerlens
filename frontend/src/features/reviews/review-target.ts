import type { ConfigName, RunSummary } from "@/lib/api/hooks";

type Candidate = Pick<RunSummary, "id" | "config" | "status"> & { labels: Readonly<RunSummary["labels"]> };

/** Only search the current invoice's runs. A stale URL must never silently select another result. */
export function reviewTarget<T extends Candidate>(
  runs: readonly T[],
  runId: number,
  config: ConfigName | null,
  exceptionId: number | null,
): T | undefined {
  return runs.find(
    (run) =>
      run.id === runId &&
      run.config === config &&
      run.status === "succeeded" &&
      run.labels.some((l) => l.exception_id === exceptionId && !l.superseded && l.final_label !== null),
  );
}
