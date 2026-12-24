import type { Metadata } from "next";
import { Suspense } from "react";

import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { WorkspaceView } from "@/features/workspace/workspace-view";
import { routeId } from "@/lib/ids";

export const metadata: Metadata = { title: "Workspace" };

export default function WorkspacePage({ params }: PageProps<"/w/[ws]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      {params.then(({ ws }) => {
        const id = routeId(ws);
        return id === null ? <InvalidRoute what="workspace" /> : <WorkspaceView workspaceId={id} />;
      })}
    </Suspense>
  );
}
