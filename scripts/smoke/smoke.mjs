// Browser smoke test of the offline demo journey (`pnpm run smoke`).
//
// Needs the backend and frontend running and the demo seeded (`pnpm run demo:seed`). Opens each
// screen of the README journey in headless Chrome, waits for its real content, and fails on a
// missing screen, a console error, an uncaught exception, or horizontal page overflow at desktop
// and phone widths. Read-only: it records no review and starts no job.
//
//   pnpm run smoke [-- --app http://localhost:3000 --api http://localhost:8000 --shots dir]
import { parseArgs } from "node:util";

import { launch, sleep } from "./cdp.mjs";

const argv = process.argv.slice(2);
const { values } = parseArgs({
  args: argv[0] === "--" ? argv.slice(1) : argv, // `pnpm run smoke -- ...` passes the separator
  options: {
    app: { type: "string", default: "http://localhost:3000" },
    api: { type: "string", default: "http://localhost:8000" },
    shots: { type: "string" }, // save a full-page PNG of each screen here
  },
});
const CASE = "dev-investigation-v1/inv-001";
const WIDTHS = [1440, 390];

async function api(path) {
  const response = await fetch(values.api + path);
  if (!response.ok) throw new Error(`${path}: HTTP ${response.status}`);
  return response.json();
}

async function seeded() {
  const workspaces = await api("/api/workspaces");
  for (const ws of workspaces.filter((w) => w.demo_case_id === CASE)) {
    const sample = ws.documents.find((doc) => doc.origin === "rendered");
    if (!sample) continue;
    const invoices = await api(`/api/workspaces/${ws.id}/invoices?route=exceptions`);
    const invoice = invoices.items.find((i) => i.document_id === sample.id);
    if (!invoice) continue;
    const overview = await api(`/api/invoices/${invoice.id}/investigations`);
    if (!overview.runs.length) continue;
    // The seed always runs A. B and C are optional on a server without the pinned model.
    for (const config of ["A", "B", "C"]) {
      const mode = config === "A" ? "rules" : "recorded";
      const run = overview.runs.find((r) => r.config === config && r.mode === mode);
      const option = overview.options.find((o) => o.config === config);
      if (!run && mode === "recorded" && !option?.modes.some((m) => m.mode === mode && m.available)) continue;
      if (run?.status !== "succeeded") {
        throw new Error(`${CASE} workspace ${ws.id}: ${config} ${mode} ${run?.status ?? "missing"}`);
      }
    }
    return { ws: ws.id, invoice: invoice.id, document: invoice.document_id };
  }
  throw new Error(`No seeded ${CASE} invoice found. Run pnpm run demo:seed first.`);
}

const target = await seeded();
const SCREENS = [
  { name: "01-cases", path: "/cases", ready: "Cases", selector: '[aria-labelledby="library-title"] tbody tr' },
  { name: "02-workspace", path: `/w/${target.ws}`, ready: "Documents", selector: `main a[href="/w/${target.ws}/documents/${target.document}"]` },
  { name: "03-playground", path: `/w/${target.ws}/documents/${target.document}`, ready: "Validation", canvas: true },
  { name: "04-invoices", path: `/w/${target.ws}/invoices`, ready: "Invoice history", selector: `tbody a[href="/w/${target.ws}/invoices/${target.invoice}"]` },
  { name: "05-invoice-detail", path: `/w/${target.ws}/invoices/${target.invoice}`, ready: "Matching", selector: '[role="tabpanel"] tbody tr' },
  {
    name: "06-investigation",
    path: `/w/${target.ws}/invoices/${target.invoice}/investigation`,
    ready: "Investigation trace",
  },
  { name: "07-review-queue", path: `/w/${target.ws}/review`, ready: "Review queue", queue: true },
  { name: "08-about", path: "/about", ready: "How LedgerLens works" },
];

const browser = await launch();
const failures = [];
try {
  for (const width of WIDTHS) {
    await browser.viewport(width, 900);
    for (const screen of SCREENS) {
      const label = `${screen.name} @${width}px`;
      try {
        await browser.goto(values.app + screen.path);
        await browser.waitFor(browser.hasText(screen.ready), `${label}: "${screen.ready}"`);
        await browser.waitFor("!document.querySelector('[role=status][aria-label=Loading]')", `${label}: loaded`);
        if (screen.selector) await browser.waitFor(`document.querySelector(${JSON.stringify(screen.selector)})`, `${label}: content`);
        if (screen.queue) await browser.waitFor(`document.querySelector('tbody tr') || ${browser.hasText("Nothing pending")}`, `${label}: queue`);
        if (screen.canvas) await browser.waitFor("document.querySelector('canvas')?.width > 0 && !document.querySelector('[aria-label=\"Invoice PDF\"] .animate-spin')", `${label}: PDF rendered`);
        await sleep(400);
        const overflow = await browser.evaluate(
          "document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth",
        );
        if (overflow > 1) throw new Error(`${label}: page overflows horizontally by ${overflow}px`);
        if (values.shots) await browser.shot(values.shots, `${screen.name}-${width}`, width);
        console.log(`ok   ${label}`);
      } catch (error) {
        failures.push(error.message);
        console.log(`FAIL ${label}: ${error.message}`);
      }
    }
  }
  failures.push(...browser.problems);
} finally {
  browser.close();
}
if (failures.length) {
  console.error(`\n${failures.length} problem(s):\n${failures.join("\n")}`);
  process.exitCode = 1;
} else {
  console.log(`\nAll ${SCREENS.length * WIDTHS.length} screen checks passed, no console errors.`);
}
