import type { Metadata } from "next";
import { Suspense } from "react";

import { InvalidRoute, PageSkeleton } from "@/components/domain/route-states";
import { InvestigationView } from "@/features/investigations/investigation-view";
import { routeId } from "@/lib/ids";

export const metadata: Metadata = { title: "Investigation" };

export default function InvestigationPage({
  params,
  searchParams,
}: PageProps<"/w/[ws]/invoices/[inv]/investigation">) {
  return (
    <Suspense fallback={<PageSkeleton />}>
      {Promise.all([params, searchParams]).then(([{ ws, inv }, search]) => {
        const workspaceId = routeId(ws);
        const invoiceId = routeId(inv);
        const exception = typeof search.exception === "string" ? routeId(search.exception) : null;
        const config = search.config === "A" || search.config === "B" || search.config === "C" ? search.config : null;
        const run = typeof search.run === "string" ? routeId(search.run) : null;
        if (search.run !== undefined && (!run || !config || !exception))
          return <InvalidRoute what="review item" />;
        return workspaceId === null || invoiceId === null ? (
          <InvalidRoute what="invoice" />
        ) : (
          <InvestigationView workspaceId={workspaceId} invoiceId={invoiceId} exceptionId={exception} config={config} runId={run} />
        );
      })}
    </Suspense>
  );
}
