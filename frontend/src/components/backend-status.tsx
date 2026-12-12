"use client";

import { useEffect, useState } from "react";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";

type Status =
  | { state: "checking" }
  | { state: "ok"; version: string }
  | { state: "error"; message: string };

function isHealthResponse(body: unknown): body is { status: "ok"; version: string } {
  return (
    typeof body === "object" &&
    body !== null &&
    "status" in body &&
    body.status === "ok" &&
    "version" in body &&
    typeof body.version === "string"
  );
}

export function BackendStatus() {
  const [status, setStatus] = useState<Status>({ state: "checking" });

  useEffect(() => {
    const controller = new AbortController();
    fetch(`${API_BASE_URL}/api/health`, { signal: controller.signal, cache: "no-store" })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const body: unknown = await res.json();
        // Only report success for a response matching the LedgerLens health contract.
        if (!isHealthResponse(body)) throw new Error("unexpected health response");
        setStatus({ state: "ok", version: body.version });
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setStatus({ state: "error", message: err instanceof Error ? err.message : String(err) });
      });
    return () => controller.abort();
  }, []);

  const label = {
    checking: "Checking backend…",
    ok: status.state === "ok" ? `Backend reachable (API v${status.version})` : "",
    error: status.state === "error" ? `Backend unreachable: ${status.message}` : "",
  }[status.state];

  const dot = { checking: "bg-zinc-400", ok: "bg-emerald-500", error: "bg-red-500" }[status.state];

  return (
    <div
      role="status"
      className="flex items-center gap-3 rounded-lg border border-zinc-200 px-4 py-3 text-sm dark:border-zinc-800"
    >
      <span className={`h-2.5 w-2.5 rounded-full ${dot}`} aria-hidden />
      <span>{label}</span>
      <code className="ml-auto text-xs text-zinc-500">{API_BASE_URL}</code>
    </div>
  );
}
