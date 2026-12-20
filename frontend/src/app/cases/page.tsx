import type { Metadata } from "next";

import { CasesView } from "@/features/cases/cases-view";

export const metadata: Metadata = { title: "Cases" };

export default function CasesPage() {
  return <CasesView />;
}
