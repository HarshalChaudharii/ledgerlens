import type { Metadata } from "next";
import { Suspense } from "react";

import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { Playground } from "@/features/playground/playground";
import { routeId } from "@/lib/ids";

export const metadata: Metadata = { title: "Extraction playground" };

export default function DocumentPage({ params }: PageProps<"/w/[ws]/documents/[doc]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      {params.then(({ ws, doc }) => {
        const workspaceId = routeId(ws);
        const documentId = routeId(doc);
        return workspaceId === null || documentId === null ? (
          <InvalidRoute what="document" />
        ) : (
          <Playground workspaceId={workspaceId} documentId={documentId} />
        );
      })}
    </Suspense>
  );
}
