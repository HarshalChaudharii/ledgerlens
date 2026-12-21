"use client";

/**
 * Thin TanStack Query hooks over the generated client: one per operation the screens use.
 * No wrapper layer beyond these. Mutations invalidate exactly the queries they change.
 */
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, ApiError, unwrap, type Schemas } from "./client";

export type DemoCase = Schemas["DemoCaseOut"];
export type Workspace = Schemas["WorkspaceOut"];
export type DocumentRecord = Schemas["DocumentOut"];
export type Job = Schemas["JobOut"];
export type Extraction = Schemas["ExtractionOut"];
export type InvoiceData = Schemas["InvoiceData"];
export type Validation = Schemas["Validation"];
export type AcceptOut = Schemas["AcceptOut"];
export type Meta = Schemas["MetaOut"];
export type ExtractionMode = Job["mode"];
export type InvoiceSummary = Schemas["InvoiceSummary"];
export type InvoiceDetail = Schemas["InvoiceDetail"];
export type Comparison = Schemas["Comparison"];
export type ExceptionOut = InvoiceDetail["exceptions"][number];
export type Route = Schemas["OutcomeSummary"]["route"];
export type InvoiceFilters = { route?: Route; scenario?: ExceptionOut["scenario"] };

export const keys = {
  health: ["health"] as const,
  meta: ["meta"] as const,
  demoCases: ["demo-cases"] as const,
  workspaces: ["workspaces"] as const,
  workspace: (id: number) => ["workspace", id] as const,
  document: (id: number) => ["document", id] as const,
  job: (id: number) => ["job", id] as const,
  extraction: (id: number) => ["extraction", id] as const,
  invoices: (workspaceId: number) => ["invoices", workspaceId] as const,
  invoice: (id: number) => ["invoice", id] as const,
  comparison: (id: number) => ["comparison", id] as const,
  investigations: (invoiceId: number) => ["investigations", invoiceId] as const,
  investigation: (runId: number) => ["investigation", runId] as const,
  reviews: (recommendationId: number) => ["reviews", recommendationId] as const,
  reviewQueues: ["review-queue"] as const,
  reviewQueue: (workspaceId: number, state: string) => ["review-queue", workspaceId, state] as const,
};

const TERMINAL: ReadonlySet<Job["status"]> = new Set(["succeeded", "failed", "interrupted"]);

export function isTerminal(job: Job): boolean {
  return TERMINAL.has(job.status);
}

export function useHealth() {
  return useQuery({
    queryKey: keys.health,
    queryFn: () => unwrap(api.GET("/api/health")),
    refetchInterval: 30_000,
    retry: false,
  });
}

export function useMeta() {
  return useQuery({ queryKey: keys.meta, queryFn: () => unwrap(api.GET("/api/meta")) });
}

export function useDemoCases() {
  return useQuery({
    queryKey: keys.demoCases,
    queryFn: () => unwrap(api.GET("/api/demo-cases")),
    staleTime: Infinity, // the catalogue is frozen development data
  });
}

export function useWorkspaces() {
  return useQuery({
    queryKey: keys.workspaces,
    queryFn: () => unwrap(api.GET("/api/workspaces")),
  });
}

export function useWorkspace(id: number) {
  return useQuery({
    queryKey: keys.workspace(id),
    queryFn: () =>
      unwrap(api.GET("/api/workspaces/{workspace_id}", { params: { path: { workspace_id: id } } })),
  });
}

export function useDocument(id: number) {
  return useQuery({
    queryKey: keys.document(id),
    queryFn: () =>
      unwrap(api.GET("/api/documents/{document_id}", { params: { path: { document_id: id } } })),
  });
}

export function useExtraction(id: number | null) {
  return useQuery({
    queryKey: keys.extraction(id ?? 0),
    queryFn: () =>
      unwrap(
        api.GET("/api/extractions/{extraction_id}", {
          params: { path: { extraction_id: id ?? 0 } },
        }),
      ),
    enabled: id !== null,
  });
}

/** A job, polled every second until it reaches a terminal state, then no more. */
export function useJob(id: number | null) {
  return useQuery({
    queryKey: keys.job(id ?? 0),
    queryFn: () =>
      unwrap(api.GET("/api/jobs/{job_id}", { params: { path: { job_id: id ?? 0 } } })),
    enabled: id !== null,
    refetchInterval: (query) => (query.state.data && isTerminal(query.state.data) ? false : 1000),
  });
}

/**
 * Stateless, offline validation of the invoice being edited (PRODUCT-SPEC §5). Keyed by the
 * invoice's JSON. Only show results for the exact draft being validated.
 */
export function useValidation(invoice: Record<string, unknown> | null) {
  const body = invoice === null ? "" : JSON.stringify(invoice);
  return useQuery({
    queryKey: ["validate", body],
    queryFn: () =>
      unwrap(api.POST("/api/validate", { body: { invoice: invoice as never } })),
    enabled: invoice !== null,
    retry: false,
    staleTime: Infinity,
  });
}

export function useCreateWorkspace() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (demoCaseId: string) =>
      unwrap(api.POST("/api/workspaces", { body: { demo_case_id: demoCaseId } })),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.workspaces }),
  });
}

export function useDeleteWorkspace() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) =>
      unwrap(
        api.DELETE("/api/workspaces/{workspace_id}", { params: { path: { workspace_id: id } } }),
      ),
    onSuccess: (_, id) => {
      client.removeQueries({ queryKey: keys.workspace(id) });
      return client.invalidateQueries({ queryKey: keys.workspaces });
    },
  });
}

function invalidateWorkspace(client: ReturnType<typeof useQueryClient>, id: number) {
  return Promise.all([
    client.invalidateQueries({ queryKey: keys.workspace(id) }),
    client.invalidateQueries({ queryKey: keys.workspaces }),
  ]);
}

export function useAddSample(workspaceId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: () =>
      unwrap(
        api.POST("/api/workspaces/{workspace_id}/documents/sample", {
          params: { path: { workspace_id: workspaceId } },
        }),
      ),
    onSuccess: () => invalidateWorkspace(client, workspaceId),
  });
}

export function useUpload(workspaceId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return unwrap(
        api.POST("/api/workspaces/{workspace_id}/documents", {
          params: { path: { workspace_id: workspaceId } },
          body: form as never, // multipart: sent as-is, the browser sets the boundary
          bodySerializer: (value) => value as unknown as FormData,
        }),
      );
    },
    onSuccess: () => invalidateWorkspace(client, workspaceId),
  });
}

/** Offline modes only in M7.1: the interface never sends a live (paid) request. */
export function useStartExtraction(documentId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (mode: "rules" | "recorded") =>
      unwrap(
        api.POST("/api/documents/{document_id}/extractions", {
          params: { path: { document_id: documentId } },
          body: { mode, confirm_live: false, repeat_live: false },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: keys.document(documentId) }),
  });
}

export function useAccept(documentId: number, workspaceId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ extractionId, invoice }: { extractionId: number; invoice: InvoiceData | null }) =>
      unwrap(
        api.POST("/api/extractions/{extraction_id}/accept", {
          params: { path: { extraction_id: extractionId } },
          body: invoice === null ? {} : { invoice },
        }),
      ),
    // A different tab may have accepted another run of this document.
    onSettled: (_result, error, { extractionId }) => {
      if (error && !(error instanceof ApiError && error.code === "already_accepted")) return;
      void client.invalidateQueries({ queryKey: keys.extraction(extractionId) });
      void client.invalidateQueries({ queryKey: keys.document(documentId) });
      void invalidateWorkspace(client, workspaceId);
      void client.invalidateQueries({ queryKey: keys.invoices(workspaceId) });
    },
  });
}
export function useInvoices(workspaceId: number, filters: InvoiceFilters) {
  return useInfiniteQuery({
    queryKey: [...keys.invoices(workspaceId), filters],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/api/workspaces/{workspace_id}/invoices", {
          params: {
            path: { workspace_id: workspaceId },
            query: { ...filters, cursor: pageParam ?? undefined },
          },
        }),
      ),
    initialPageParam: null as number | null,
    getNextPageParam: (page) => page.next_cursor,
  });
}

export function useInvoice(id: number) {
  return useQuery({
    queryKey: keys.invoice(id),
    queryFn: () =>
      unwrap(api.GET("/api/invoices/{invoice_id}", { params: { path: { invoice_id: id } } })),
  });
}

/** The three-way comparison of a matched invoice (case history has none). */
export function useComparison(id: number) {
  return useQuery({
    queryKey: keys.comparison(id),
    queryFn: () =>
      unwrap(
        api.GET("/api/invoices/{invoice_id}/comparison", { params: { path: { invoice_id: id } } }),
      ),
  });
}


// --- investigations (M7.3) -------------------------------------------------------------------

export type InvestigationOverview = Schemas["InvestigationOverview"];
export type RunSummary = Schemas["RunSummary"];
export type RunDetail = Schemas["RunDetail"];
export type RecommendationOut = Schemas["RecommendationOut"];
export type ConfigName = RunSummary["config"];
export type InvestigationMode = RunSummary["mode"];
export type Label = NonNullable<RecommendationOut["final_label"]>;

function runActive(run: RunSummary): boolean {
  return run.status === "queued" || run.status === "running";
}

/** What can run on an invoice, and its runs: polled while one of them is still running. */
export function useInvestigations(invoiceId: number) {
  return useQuery({
    queryKey: keys.investigations(invoiceId),
    staleTime: 0,
    queryFn: () =>
      unwrap(
        api.GET("/api/invoices/{invoice_id}/investigations", {
          params: { path: { invoice_id: invoiceId } },
        }),
      ),
    refetchInterval: (query) => (query.state.data?.runs.some(runActive) ? 1000 : false),
  });
}

/** One run with its recommendations, polled until it finishes. */
export function useInvestigation(runId: number | null) {
  return useQuery({
    queryKey: keys.investigation(runId ?? 0),
    queryFn: () =>
      unwrap(
        api.GET("/api/investigations/{run_id}", { params: { path: { run_id: runId ?? 0 } } }),
      ),
    enabled: runId !== null,
    refetchInterval: (query) => (query.state.status === "error" || (query.state.data && !runActive(query.state.data)) ? false : 1000),
  });
}

/** Offline modes only: this interface never starts a paid live run. */
export function useStartInvestigation(invoiceId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ config, mode }: { config: ConfigName; mode: "rules" | "recorded" }) =>
      unwrap(
        api.POST("/api/invoices/{invoice_id}/investigations", {
          params: { path: { invoice_id: invoiceId } },
          body: { config, mode, confirm_live: false, repeat_live: false },
        }),
      ),
    onSettled: () => client.invalidateQueries({ queryKey: keys.investigations(invoiceId) }),
  });
}

// --- reviews (M7.4) --------------------------------------------------------------------------

export type ReviewOut = Schemas["ReviewOut"];
export type ReviewHistory = Schemas["ReviewHistory"];
export type ReviewQueue = Schemas["ReviewQueue"];
export type QueueItem = Schemas["QueueItem"];
export type OverrideLabel = Schemas["ReviewHistory"]["allowed_overrides"][number];
export type ReviewState = ReviewQueue["state"];
export type RecordReview = Schemas["RecordReview"];

/** A recommendation's reviews, newest first, and what a review may choose. */
export function useReviews(recommendationId: number | null) {
  return useQuery({
    queryKey: keys.reviews(recommendationId ?? 0),
    staleTime: 0,
    refetchOnWindowFocus: true,
    queryFn: () =>
      unwrap(
        api.GET("/api/recommendations/{recommendation_id}/reviews", {
          params: { path: { recommendation_id: recommendationId ?? 0 } },
        }),
      ),
    enabled: recommendationId !== null,
  });
}

/** Appends a review. It changes nothing else: the recommendation and the invoice stay as they are. */
export function useRecordReview(recommendationId: number, runId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RecordReview) =>
      unwrap(
        api.POST("/api/recommendations/{recommendation_id}/reviews", {
          params: { path: { recommendation_id: recommendationId } },
          body,
        }),
      ),
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: keys.reviews(recommendationId) }),
        client.invalidateQueries({ queryKey: keys.investigation(runId) }),
        client.invalidateQueries({ queryKey: keys.reviewQueues }),
      ]),
  });
}

export function useReviewQueue(workspaceId: number, state: ReviewState) {
  return useQuery({
    queryKey: keys.reviewQueue(workspaceId, state),
    // Background investigations can finish while the queue is closed.
    staleTime: 0,
    refetchOnWindowFocus: true,
    queryFn: () =>
      unwrap(
        api.GET("/api/workspaces/{workspace_id}/review-queue", {
          params: { path: { workspace_id: workspaceId }, query: { state } },
        }),
      ),
  });
}
