import Link from "next/link";

import { EmptyState } from "@/components/domain/empty-state";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";

/** The loading shell of a page: the final layout, without data. */
export function PageSkeleton() {
  return (
    <div role="status" aria-label="Loading">
      <div className="space-y-2 border-b bg-surface px-6 py-4">
        <Skeleton className="h-3 w-40" />
        <Skeleton className="h-6 w-80" />
      </div>
      <div className="grid gap-4 p-6 lg:grid-cols-[3fr_2fr]">
        <Skeleton className="h-96 w-full" />
        <Skeleton className="h-96 w-full" />
      </div>
    </div>
  );
}

export function InvalidRoute({ what }: { what: string }) {
  return (
    <div className="p-6">
      <EmptyState
        title={`No such ${what}`}
        action={
          <Button asChild variant="outline" size="sm">
            <Link href="/cases">Back to cases</Link>
          </Button>
        }
      >
        The address does not name a {what}.
      </EmptyState>
    </div>
  );
}
