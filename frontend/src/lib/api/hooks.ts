"use client";

/**
 * Thin TanStack Query hooks over the generated client: one per operation the M7.1 screens use.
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

