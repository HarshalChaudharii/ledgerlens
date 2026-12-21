"use client";

import { Loader2, Minus, Plus } from "lucide-react";
import type { PDFDocumentProxy } from "pdfjs-dist";
import { useEffect, useRef, useState } from "react";

import { ProblemAlert } from "@/components/domain/problem-alert";
import { Button } from "@/components/ui/button";
import { apiUrl } from "@/lib/api/client";

import { fitZoom, ZOOMS, type Zoom } from "./zoom";

export type Box = { page: number; bbox: number[] }; // [x0, y0, x1, y1], PDF points, top-left

let workerStarted = false;

/** pdf.js, loaded in the browser only (it needs the DOM), with its worker bundled by Turbopack. */
async function loadPdfJs() {
  const pdfjs = await import("pdfjs-dist");
  if (!workerStarted) {
    pdfjs.GlobalWorkerOptions.workerPort = new Worker(
      new URL("pdfjs-dist/build/pdf.worker.min.mjs", import.meta.url),
      { type: "module" },
    );
    workerStarted = true;
  }
  return pdfjs;
}

/**
 * The stored PDF, rendered page by page, with the selected field's boxes highlighted. The page
 * sizes come from the API, so the layout is final before any page has rendered.
 */
export function PdfViewer({
  fileUrl,
  pageSizes,
  highlights,
  label,
  hint = "Select a field to see where it is printed",
}: {
  fileUrl: string;
  pageSizes: { width: number; height: number }[];
  highlights: Box[];
  label: string | null;
  hint?: string;
}) {
  const [pdf, setPdf] = useState<PDFDocumentProxy | null>(null);
  const [error, setError] = useState<Error | null>(null);
  const [zoom, setZoom] = useState<Zoom>(1);
  const scroller = useRef<HTMLDivElement>(null);
  const fitted = useRef(false);
  // On first layout, fit the page to a narrow panel (a phone); the zoom buttons then take over.
  const measure = (element: HTMLDivElement | null) => {
    scroller.current = element;
    if (!element || fitted.current) return;
    fitted.current = true;
    const padding = 32; // p-4 on both sides
    const fit = fitZoom(element.clientWidth - padding, pageSizes[0]?.width);
    if (fit !== 1) setZoom(fit);
  };

  useEffect(() => {
    let cancelled = false;
    let task: { destroy: () => Promise<void> } | null = null;
    (async () => {
      try {
        const response = await fetch(apiUrl(fileUrl));
        if (!response.ok) throw new Error(`The PDF could not be loaded (HTTP ${response.status})`);
        const data = new Uint8Array(await response.arrayBuffer());
        const pdfjs = await loadPdfJs();
        if (cancelled) return;
        const loading = pdfjs.getDocument({ data });
        task = loading;
        const loaded = await loading.promise;
        if (!cancelled) setPdf(loaded);
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause : new Error(String(cause)));
      }
    })();
    return () => {
      cancelled = true;
      void task?.destroy(); // releases the document and its worker-side resources
    };
  }, [fileUrl]);

  // Bring the first highlighted box into view when the selection changes.
  useEffect(() => {
    const first = highlights[0];
    const container = scroller.current;
    if (!first || !container) return;
    const target = container.querySelector<HTMLElement>(`[data-box="${first.page}-0"]`);
    target?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [highlights, zoom]);

  const index = ZOOMS.indexOf(zoom);

  return (
    <section aria-label="Invoice PDF" className="flex h-full min-h-0 flex-col">
      <div className="flex h-10 items-center gap-2 border-b bg-surface px-3 text-xs text-muted-foreground">
        <span>
          {pageSizes.length} page{pageSizes.length === 1 ? "" : "s"}
        </span>
        <span className="truncate" aria-live="polite">
          {label ? (
            <>
              · Showing <span className="font-medium text-foreground">{label}</span>
              {highlights.length === 0 && " (no PDF highlight available)"}
            </>
          ) : (
            `· ${hint}`
          )}
        </span>
        <div className="ml-auto flex items-center gap-1">
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Zoom out"
            disabled={index <= 0}
            onClick={() => setZoom(ZOOMS[index - 1])}
          >
            <Minus aria-hidden />
          </Button>
          <span className="num w-10 text-center">{Math.round(zoom * 100)}%</span>
          <Button
            variant="ghost"
            size="icon-xs"
            aria-label="Zoom in"
            disabled={index >= ZOOMS.length - 1}
            onClick={() => setZoom(ZOOMS[index + 1])}
          >
            <Plus aria-hidden />
          </Button>
        </div>
      </div>
      <div ref={measure} className="min-h-0 flex-1 overflow-auto bg-muted p-4">
        {error ? (
          <ProblemAlert error={error} title="The PDF could not be shown" />
        ) : (
          <div className="flex w-max min-w-full flex-col items-center gap-4">
            {pageSizes.map((size, i) => (
              <PdfPage
                key={i}
                pdf={pdf}
                number={i + 1}
                size={size}
                zoom={zoom}
                boxes={highlights.filter((b) => b.page === i + 1)}
              />
            ))}
          </div>
        )}
      </div>
    </section>
  );
}

function PdfPage({
  pdf,
  number,
  size,
  zoom,
  boxes,
}: {
  pdf: PDFDocumentProxy | null;
  number: number;
  size: { width: number; height: number };
  zoom: number;
  boxes: Box[];
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [rendered, setRendered] = useState(false);
  const [failure, setFailure] = useState<Error | null>(null);

  useEffect(() => {
    const element = canvas.current;
    if (!pdf || !element) return;
    let task: { cancel: () => void; promise: Promise<void> } | null = null;
    let cancelled = false;
    (async () => {
      const page = await pdf.getPage(number);
      if (cancelled) return;
      const ratio = window.devicePixelRatio || 1;
      const viewport = page.getViewport({ scale: zoom * ratio });
      element.width = Math.floor(viewport.width);
      element.height = Math.floor(viewport.height);
      task = page.render({ canvas: element, viewport });
      await task.promise;
      if (!cancelled) {
        setFailure(null);
        setRendered(true);
      }
    })().catch((cause: unknown) => {
      if (!cancelled) setFailure(cause instanceof Error ? cause : new Error(String(cause)));
    });
    return () => {
      cancelled = true;
      task?.cancel();
    };
  }, [pdf, number, zoom]);

  const width = size.width * zoom;
  const height = size.height * zoom;
  return (
    <div
      className="relative shrink-0 border bg-white"
      style={{ width, height }}
      aria-label={`Page ${number}`}
      role="img"
    >
      <canvas ref={canvas} className="absolute inset-0 h-full w-full" aria-hidden />
      {failure && (
        <div className="absolute inset-x-0 top-0 p-2">
          <ProblemAlert error={failure} title={`Page ${number} could not be rendered`} />
        </div>
      )}
      {!failure && !rendered && (
        <div className="absolute inset-0 flex items-center justify-center text-muted-foreground">
          <Loader2 className="size-5 animate-spin" aria-hidden />
        </div>
      )}
      {!failure && boxes.map((box, i) => {
        const [x0, y0, x1, y1] = box.bbox;
        return (
          <div
            key={i}
            data-box={`${box.page}-${i}`}
            className="pointer-events-none absolute rounded-[2px] bg-highlight outline-[1.5px] outline-highlight-outline outline-solid"
            style={{
              left: x0 * zoom - 2,
              top: y0 * zoom - 2,
              width: (x1 - x0) * zoom + 4,
              height: (y1 - y0) * zoom + 4,
            }}
          />
        );
      })}
    </div>
  );
}
