"use client"; // error boundaries are Client Components

import { OctagonX } from "lucide-react";
import Link from "next/link";
import { useEffect } from "react";

import { Button } from "@/components/ui/button";

/** An unexpected rendering error. API failures are shown in place as problem panels instead. */
export default function ErrorPage({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  return (
    <div className="p-6">
      <div role="alert" className="mx-auto flex max-w-lg flex-col items-center gap-2 rounded-md border bg-surface px-6 py-10 text-center">
        <OctagonX className="size-6 text-danger" aria-hidden />
        <p className="text-base font-medium">This screen failed to render</p>
        <p className="text-sm text-muted-foreground">
          Check the latest state before repeating an action, or go back to the case library.
        </p>
        <div className="mt-2 flex gap-2">
          <Button size="sm" onClick={() => retry()}>
            Try again
          </Button>
          <Button asChild size="sm" variant="outline">
            <Link href="/cases">Back to cases</Link>
          </Button>
        </div>
      </div>
    </div>
  );
}
