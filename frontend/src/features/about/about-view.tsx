import { ArrowRight, Bot, Calculator, FileSearch, Scale, ShieldCheck, UserCheck } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { PageHeader } from "@/components/domain/page-header";
import { Button } from "@/components/ui/button";

const REPO_RESULTS = "evaluations/results/2026-12-20-m6-investigation-heldout-luna";

const PIPELINE: { icon: typeof Bot; step: string; who: "code" | "ai" | "human"; tag?: string; detail: ReactNode }[] = [
  {
    icon: FileSearch,
    step: "Extract",
    who: "ai",
    tag: "Rules or AI (untrusted)",
    detail:
      "Fields are read from the PDF by deterministic rules (text layer or OCR), a recorded model run, or a live model run. The output is untrusted until validated.",
  },
  {
    icon: Calculator,
    step: "Validate and match",
    who: "code",
    detail:
      "Arithmetic is checked in Decimal, then the invoice is matched three ways against its PO and goods receipts. Code detects every exception and routes the invoice: clear, exceptions or manual review.",
  },
  {
    icon: Bot,
    step: "Investigate",
    who: "ai",
    detail:
      "Each exception is investigated by one of three configurations. A applies decision tables (no model). B retrieves contract evidence once and asks the model. C is a bounded agent with seven read-only, workspace-scoped tools and fixed budgets.",
  },
  {
    icon: ShieldCheck,
    step: "Validate the recommendation",
    who: "code",
    detail:
      "The model only proposes a label from a closed set, with cited claims. Code checks citations against the evidence the investigation received. A recommendation can still be wrong even when every citation is accurate. Impact amounts are computed by code.",
  },
  {
    icon: UserCheck,
    step: "Review",
    who: "human",
    detail:
      "A reviewer accepts or overrides with a reason. Reviews are append-only and recorded beside the recommendation, which the database keeps immutable. Nothing is paid, posted or approved.",
  },
];

const WHO = {
  code: "border-success/30 bg-success-bg text-success",
  ai: "border-ai/30 bg-ai-bg text-ai",
  human: "border-primary/30 bg-accent text-accent-foreground",
} as const;
const WHO_LABEL = { code: "Deterministic code", ai: "AI (untrusted)", human: "Human" } as const;

const RESULTS = [
  ["Successful-investigation accuracy", "0.710", "0.882", "0.935"],
  ["Abstention recall (target ≥ 0.75)", "0.077", "0.513", "0.744"],
  ["Wrong accepted answers (target 0)", "3", "3", "3"],
  ["Cost per investigation (USD)", "0", "0.00044", "0.00139"],
  ["p95 latency", "—", "3.2 s", "7.9 s"],
] as const;

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-labelledby={title} className="space-y-3 rounded-md border bg-surface p-5">
      <h2 id={title} className="text-base font-semibold tracking-tight">
        {title}
      </h2>
      {children}
    </section>
  );
}

export function AboutView() {
  return (
    <div>
      <PageHeader
        eyebrow="About"
        title="How LedgerLens works"
        description="An applied-AI accounts-payable demo: invoice extraction, three-way matching and evidence-cited exception investigation, on synthetic development data."
        actions={
          <Button asChild size="sm">
            <Link href="/cases">
              Start with a case <ArrowRight aria-hidden />
            </Link>
          </Button>
        }
      />
      <div className="mx-auto max-w-5xl space-y-4 p-6">
        <Section title="Who decides what">
          <p className="text-sm text-muted-foreground">
            Amounts, matches, routes and permissions are deterministic code. A model may only read evidence and
            propose; its output is treated as untrusted input, validated against schemas and the evidence it cites.
          </p>
          <ol className="grid gap-px overflow-hidden rounded-md border bg-border">
            {PIPELINE.map(({ icon: Icon, step, who, tag, detail }, i) => (
              <li
                key={step}
                className="grid items-start gap-2 bg-surface px-4 py-3 sm:grid-cols-[180px_170px_minmax(0,1fr)] sm:gap-3"
              >
                <span className="flex items-center gap-2 text-sm font-medium">
                  <span className="font-mono text-xs text-muted-foreground tabular-nums">{i + 1}</span>
                  <Icon className="size-4 text-muted-foreground" aria-hidden />
                  {step}
                </span>
                <span>
                  <span className={`inline-flex rounded-full border px-2 py-0.5 text-xs font-medium ${WHO[who]}`}>
                    {tag ?? WHO_LABEL[who]}
                  </span>
                </span>
                <span className="text-sm text-foreground/85">{detail}</span>
              </li>
            ))}
          </ol>
        </Section>

        <Section title="Offline by default">
          <ul className="list-disc space-y-1.5 pl-5 text-sm text-foreground/85">
            <li>
              <strong className="font-medium">Rules</strong>: extraction with rules v2 and configuration A. No model, no cost.
            </li>
            <li>
              <strong className="font-medium">Recorded</strong>: B and C replay the frozen 2026-12-19 gpt-6-luna development
              run through today&apos;s tools and validator. Every request hash (B) and the trace (C) must match the recording,
              or the run fails instead of showing a result.
            </li>
            <li>
              <strong className="font-medium">Live</strong>: built and tested with mocked providers only. It needs an armed
              server, a budget and a confirmation per run; this demo never sends a live request.
            </li>
          </ul>
        </Section>

        <Section title="What was measured">
          <p className="text-sm text-muted-foreground">
            One pre-registered held-out benchmark (M6), gpt-6-luna, three repetitions, $0.34 in total. The report is{" "}
            <strong className="font-medium text-foreground">provisional</strong> until 80 sampled explanations are reviewed by
            a person.
          </p>
          <div className="overflow-x-auto rounded-md border">
            <table className="w-full text-sm">
              <caption className="sr-only">Held-out results by configuration, pooled over three repetitions</caption>
              <thead className="bg-muted/60 text-xs text-muted-foreground">
                <tr>
                  <th scope="col" className="px-3 py-2 text-left font-medium">
                    Metric
                  </th>
                  {["A · rules", "B · fixed RAG", "C · agent"].map((h) => (
                    <th key={h} scope="col" className="px-3 py-2 text-right font-medium">
                      {h}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {RESULTS.map(([metric, ...values]) => (
                  <tr key={metric} className="border-t">
                    <th scope="row" className="px-3 py-2 text-left font-normal">
                      {metric}
                    </th>
                    {values.map((v, i) => (
                      <td key={i} className="px-3 py-2 text-right font-mono tabular-nums">
                        {v}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p className="text-sm text-foreground/85">
            <strong className="font-medium">Decision: no configuration qualified.</strong> B and C miss the wrong-accepted
            and abstention-recall gates; the estimated difference in successful investigations (C minus B) was +5.4 percentage points. Its 95% interval included zero (0.0 to +12.4 points). On five
            prompt-injection pairs there were no inductions and no forbidden tool calls (with five pairs, that only bounds the induction rate below about 45%). These are results on a small,
            synthetic set; they say nothing about production accuracy or savings.
          </p>
          <p className="text-xs text-muted-foreground">
            Source: <code className="font-mono">{REPO_RESULTS}</code> and <code className="font-mono">docs/EVALUATION.md</code>.
          </p>
        </Section>

        <Section title="Architecture">
          <dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[160px_minmax(0,1fr)]">
            {[
              ["Backend", "Python 3.13, FastAPI modular monolith, SQLAlchemy 2, Alembic"],
              ["Database", "PostgreSQL 18 with pgvector. Each workspace isolates its case data. The live budget ledger spans workspaces."],
              ["Retrieval", "Hybrid BM25 + dense embeddings (bge-small, local) fused with RRF, scoped by supplier"],
              ["Contract", "OpenAPI from FastAPI; typed client generated with openapi-typescript; pnpm run check fails on drift"],
              ["Frontend", "Next.js 16 App Router, TanStack Query, shadcn/ui primitives, pdf.js"],
              ["Jobs", "In-process background jobs with polling; one active job per target"],
            ].map(([k, v]) => (
              <div key={k} className="contents">
                <dt className="font-medium">{k}</dt>
                <dd className="text-foreground/85">{v}</dd>
              </div>
            ))}
          </dl>
        </Section>

        <Section title="Limits of this demo">
          <ul className="flex flex-wrap gap-2 text-xs">
            {[
              "Synthetic development data only",
              "No users, roles or approvals",
              "Reviews are simulated, with a self-reported name",
              "No payments or postings",
              "No live AI requests",
            ].map((t) => (
              <li key={t} className="inline-flex items-center gap-1.5 rounded-full border bg-muted/50 px-2.5 py-1">
                <Scale className="size-3.5 text-muted-foreground" aria-hidden />
                {t}
              </li>
            ))}
          </ul>
        </Section>
      </div>
    </div>
  );
}
