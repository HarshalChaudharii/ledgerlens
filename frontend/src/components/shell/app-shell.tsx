import { ScanSearch } from "lucide-react";
import Link from "next/link";
import { Suspense, type ReactNode } from "react";

import { SidebarNav, SidebarNavFallback } from "./sidebar";
import {
  BackendStatus,
  ModeBadge,
  WorkspaceSwitcher,
  WorkspaceSwitcherFallback,
} from "./top-bar";

export function AppShell({ children }: { children: ReactNode }) {
  return (
    <div className="grid min-h-svh grid-cols-[208px_1fr] grid-rows-[48px_1fr]">
      <div className="row-span-2 flex flex-col border-r bg-surface">
        <Link
          href="/cases"
          className="flex h-12 items-center gap-2 border-b px-4 text-[15px] font-semibold tracking-tight"
        >
          <ScanSearch className="size-5 text-primary" aria-hidden />
          LedgerLens
        </Link>
        <nav aria-label="Main" className="flex-1 p-2">
          <Suspense fallback={<SidebarNavFallback />}>
            <SidebarNav />
          </Suspense>
        </nav>
        <p className="border-t px-4 py-3 text-xs text-muted-foreground">
          Demo on synthetic development data. Recommendations only; nothing is paid or posted.
        </p>
      </div>
      <header className="flex items-center gap-3 border-b bg-surface px-4">
        <Suspense fallback={<WorkspaceSwitcherFallback />}>
          <WorkspaceSwitcher />
        </Suspense>
        <div className="ml-auto flex items-center gap-4">
          <ModeBadge />
          <BackendStatus />
        </div>
      </header>
      <main className="min-w-0">{children}</main>
    </div>
  );
}
