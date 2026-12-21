import type { Metadata } from "next";
import { Suspense } from "react";

import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { ReviewQueueView } from "@/features/reviews/review-queue";
import { routeId } from "@/lib/ids";

export const metadata: Metadata = { title: "Review" };

export default function ReviewPage({ params }: PageProps<"/w/[ws]/review">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      {params.then(({ ws }) => {
        const id = routeId(ws);
        return id === null ? <InvalidRoute what="workspace" /> : <ReviewQueueView workspaceId={id} />;
      })}
    </Suspense>
  );
}
