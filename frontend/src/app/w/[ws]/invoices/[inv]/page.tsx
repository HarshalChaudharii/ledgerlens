import type { Metadata } from "next";
import { Suspense } from "react";

import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { InvoiceDetailView } from "@/features/invoices/invoice-detail";
import { routeId } from "@/lib/ids";

export const metadata: Metadata = { title: "Invoice" };

export default function InvoicePage({ params }: PageProps<"/w/[ws]/invoices/[inv]">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      {params.then(({ ws, inv }) => {
        const workspaceId = routeId(ws);
        const invoiceId = routeId(inv);
        return workspaceId === null || invoiceId === null ? (
          <InvalidRoute what="invoice" />
        ) : (
          <InvoiceDetailView workspaceId={workspaceId} invoiceId={invoiceId} />
        );
      })}
    </Suspense>
  );
}
