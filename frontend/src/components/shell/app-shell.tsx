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
    <>
      <a
        href="#main"
        className="sr-only z-50 rounded-md bg-primary px-3 py-2 text-sm text-primary-foreground focus:not-sr-only focus:fixed focus:top-2 focus:left-2"
      >
        Skip to content
      </a>
      <div className="grid min-h-svh grid-cols-1 grid-rows-[auto_auto_1fr] md:grid-cols-[208px_minmax(0,1fr)] md:grid-rows-[48px_1fr]">
        <div className="row-span-2 hidden flex-col border-r bg-surface md:flex">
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
        <header className="flex min-h-12 flex-wrap items-center gap-2 border-b bg-surface px-3 py-1 md:gap-3 md:px-4">
          <Link href="/cases" className="inline-flex items-center gap-1 text-sm font-medium md:hidden">
            <ScanSearch className="size-4 text-primary" aria-hidden /> LedgerLens
          </Link>
          <Suspense fallback={<WorkspaceSwitcherFallback />}>
            <WorkspaceSwitcher />
          </Suspense>
          <div className="ml-auto flex items-center gap-4">
            <ModeBadge />
            <BackendStatus />
          </div>
        </header>
        <nav aria-label="Main" className="border-b bg-surface px-2 py-1 md:hidden">
          <Suspense fallback={<SidebarNavFallback row />}>
            <SidebarNav row />
          </Suspense>
        </nav>
        <main id="main" tabIndex={-1} className="min-w-0 outline-none">
          {children}
        </main>
      </div>
    </>
  );
}
