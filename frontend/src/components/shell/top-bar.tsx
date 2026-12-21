"use client";

import { Check, ChevronDown, Circle, FolderOpen, PlugZap, WifiOff } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";

import { cn } from "cn";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { API_BASE_URL } from "@/lib/api/client";
import { useHealth, useMeta, useWorkspace, useWorkspaces } from "@/lib/api/hooks";
import { formatUsd } from "@/lib/format";

/** Switch between loaded workspaces. Reads the URL, so it renders inside a Suspense boundary. */
export function WorkspaceSwitcher() {
  const params = useParams<{ ws?: string }>();
  const current = params.ws ? Number(params.ws) : null;
  const { data: workspaces } = useWorkspaces();
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button variant="outline" size="sm" className="max-w-60 justify-between bg-surface lg:max-w-80">
          <FolderOpen aria-hidden />
          <span className="truncate">
            {current === null ? "No workspace open" : <CurrentWorkspace id={current} />}
          </span>
          <ChevronDown className="opacity-60" aria-hidden />
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="w-80">
        <DropdownMenuLabel>Loaded workspaces</DropdownMenuLabel>
        {workspaces?.length ? (
          workspaces.slice(0, 12).map((w) => (
            <DropdownMenuItem key={w.id} asChild>
              <Link href={`/w/${w.id}`}>
                <Check className={cn(w.id !== current && "invisible")} aria-hidden />
                <span className="truncate">{w.title}</span>
              </Link>
            </DropdownMenuItem>
          ))
        ) : (
          <DropdownMenuItem disabled>None yet: load a case</DropdownMenuItem>
        )}
        <DropdownMenuSeparator />
        <DropdownMenuItem asChild>
          <Link href="/cases">All cases and workspaces</Link>
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** The open workspace's title, from the request its page already makes (the list is slower). */
function CurrentWorkspace({ id }: { id: number }) {
  const { data, isPending } = useWorkspace(id);
  return <>{data?.title ?? (isPending ? "Loading workspace…" : `Workspace ${id}`)}</>;
}

export function WorkspaceSwitcherFallback() {
  return (
    <Button variant="outline" size="sm" disabled className="bg-surface">
      <FolderOpen aria-hidden /> Workspaces
    </Button>
  );
}

/** The AI mode the server is in. M7.1 sends offline requests only, whatever this says. */
export function ModeBadge() {
  const { data: meta } = useMeta();
  const live = meta?.live_ai;
  const armed = live?.armed ?? false;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          tabIndex={0}
          className={cn(
            "inline-flex h-7 items-center gap-1.5 rounded-md border px-2 text-xs font-medium",
            armed ? "border-ai/30 bg-ai-bg text-ai" : "bg-surface text-foreground/80",
          )}
        >
          {armed ? <PlugZap className="size-3.5" aria-hidden /> : <WifiOff className="size-3.5" aria-hidden />}
          {armed && live ? `Live armed · ${formatUsd(live.remaining_usd)} left` : "Offline"}
        </span>
      </TooltipTrigger>
      <TooltipContent className="max-w-72">
        {armed
          ? "The server is armed for live AI, but this interface only runs offline modes in M7.1."
          : "Offline: rules-v2 and verified recorded runs only. No paid AI request is ever made."}
      </TooltipContent>
    </Tooltip>
  );
}

export function BackendStatus() {
  const { data, isError, isPending } = useHealth();
  const state = isPending ? "checking" : isError ? "down" : "up";
  const label =
    state === "up" ? `API v${data?.version}` : state === "down" ? "API unreachable" : "Checking API…";
  return (
    <span
      role="status"
      title={API_BASE_URL}
      className="inline-flex items-center gap-1.5 text-xs text-muted-foreground"
    >
      <Circle
        className={cn(
          "size-2.5",
          state === "up" && "fill-success text-success",
          state === "down" && "fill-danger text-danger",
          state === "checking" && "fill-muted-foreground/40 text-muted-foreground/40",
        )}
        aria-hidden
      />
      {label}
    </span>
  );
}
