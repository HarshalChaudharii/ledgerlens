import Link from "next/link";

import { EmptyState } from "@/components/domain/empty-state";
import { Button } from "@/components/ui/button";

export default function NotFound() {
  return (
    <div className="p-6">
      <EmptyState
        title="Page not found"
        action={
          <Button asChild variant="outline" size="sm">
            <Link href="/cases">Back to cases</Link>
          </Button>
        }
      >
        This address is not part of the demo. Start from the case library.
      </EmptyState>
    </div>
  );
}
