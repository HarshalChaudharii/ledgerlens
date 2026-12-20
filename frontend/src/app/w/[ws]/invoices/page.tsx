import type { Metadata } from "next";
import { Suspense } from "react";

import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { InvoiceHistory } from "@/features/invoices/invoice-history";
import { routeId } from "@/lib/ids";

export const metadata: Metadata = { title: "Invoices" };

export default function InvoicesPage({ params }: PageProps<"/w/[ws]/invoices">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      {params.then(({ ws }) => {
        const id = routeId(ws);
        return id === null ? <InvalidRoute what="workspace" /> : <InvoiceHistory workspaceId={id} />;
      })}
    </Suspense>
  );
}
