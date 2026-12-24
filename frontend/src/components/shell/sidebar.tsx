"use client";

import { FileStack, Info, LibraryBig, ListChecks, type LucideIcon } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";

import { cn } from "cn";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";

import { workspaceOf } from "./workspace-path";

type Item = { label: string; icon: LucideIcon } & (
  | { href: string; match: (path: string) => boolean }
  | { workspace: (id: number) => string; match: (path: string) => boolean; none: string }
);

const INVOICES = /^\/w\/\d+\/invoices(\/|$)/;
const REVIEW = /^\/w\/\d+\/review(\/|$)/;

const ITEMS: Item[] = [
  {
    label: "Cases",
    icon: LibraryBig,
    href: "/cases",
    match: (path) =>
      path === "/cases" || (path.startsWith("/w/") && !INVOICES.test(path) && !REVIEW.test(path)),
  },
  {
    label: "Invoices",
    icon: FileStack,
    workspace: (id) => `/w/${id}/invoices`,
    match: (path) => INVOICES.test(path),
    none: "Open a workspace to see its invoices",
  },
  {
    label: "Review",
    icon: ListChecks,
    workspace: (id) => `/w/${id}/review`,
    match: (path) => REVIEW.test(path),
    none: "Open a workspace to see its review queue",
  },
  { label: "About", icon: Info, href: "/about", match: (path) => path === "/about" },
];

const ROW = "flex h-8 items-center gap-2.5 rounded-md px-2.5 text-[13px] font-medium";

/** The navigation rail (a row on small screens). Reads the URL, so it renders inside a Suspense
 * boundary. */
export function SidebarNav({ row = false }: { row?: boolean }) {
  const pathname = usePathname();
  const workspace = workspaceOf(pathname);
  return (
    <ul className={row ? "flex gap-1 overflow-x-auto" : "space-y-0.5"}>
      {ITEMS.map((item) => {
        const href =
          "href" in item
            ? item.href
            : "workspace" in item && workspace !== null
              ? item.workspace(workspace)
              : null;
        const later = "none" in item ? item.none : "";
        return (
          <li key={item.label}>
            {href !== null && "match" in item ? (
              <Link
                href={href}
                aria-current={item.match(pathname) ? "page" : undefined}
                className={cn(
                  ROW,
                  "text-foreground/80 hover:bg-muted hover:text-foreground",
                  "aria-[current=page]:bg-accent aria-[current=page]:text-accent-foreground",
                )}
              >
                <item.icon className="size-4" aria-hidden />
                {item.label}
              </Link>
            ) : (
              <Tooltip>
                <TooltipTrigger asChild>
                  <span
                    role="link"
                    aria-disabled="true"
                    tabIndex={0}
                    className={cn(ROW, "cursor-not-allowed text-muted-foreground/70")}
                  >
                    <item.icon className="size-4" aria-hidden />
                    {item.label}
                    <span className="sr-only">: {later}</span>
                  </span>
                </TooltipTrigger>
                <TooltipContent side="right">{later}</TooltipContent>
              </Tooltip>
            )}
          </li>
        );
      })}
    </ul>
  );
}

export function SidebarNavFallback({ row = false }: { row?: boolean }) {
  return (
    <ul className={row ? "flex gap-1" : "space-y-0.5"} aria-hidden>
      {ITEMS.map((item) => (
        <li key={item.label} className={cn(ROW, "text-muted-foreground")}>
          <item.icon className="size-4" />
          {item.label}
        </li>
      ))}
    </ul>
  );
}
