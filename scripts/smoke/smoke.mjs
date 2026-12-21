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
  const ws = workspaces.find((w) => w.demo_case_id === CASE);
  if (!ws) throw new Error(`${CASE} is not loaded: run \`pnpm run demo:seed\` first`);
  const invoices = await api(`/api/workspaces/${ws.id}/invoices`);
  const invoice = invoices.items.find((i) => i.outcome?.route === "exceptions");
  if (!invoice) throw new Error(`${CASE}: no accepted invoice with exceptions`);
  const document = ws.documents[0];
  return { ws: ws.id, invoice: invoice.id, document: document?.id };
}

const target = await seeded();
const SCREENS = [
  { name: "01-cases", path: "/cases", ready: "Cases", rows: "tbody tr" },
  { name: "02-workspace", path: `/w/${target.ws}`, ready: "Documents" },
  { name: "03-playground", path: `/w/${target.ws}/documents/${target.document}`, ready: "Validation", canvas: true },
  { name: "04-invoices", path: `/w/${target.ws}/invoices`, ready: "Invoice history", rows: "tbody tr" },
  { name: "05-invoice-detail", path: `/w/${target.ws}/invoices/${target.invoice}`, ready: "Matching" },
  {
    name: "06-investigation",
    path: `/w/${target.ws}/invoices/${target.invoice}/investigation`,
    ready: "Investigation trace",
  },
  { name: "07-review-queue", path: `/w/${target.ws}/review`, ready: "Review queue", rows: "tbody tr" },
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
        if (screen.rows) await browser.waitFor(`document.querySelectorAll(${JSON.stringify(screen.rows)}).length > 0`, `${label}: rows`);
        if (screen.canvas) await browser.waitFor("document.querySelector('canvas')?.width > 0 && !document.querySelector('[aria-label=\"Invoice PDF\"] .animate-spin')", `${label}: PDF rendered`);
        await sleep(400);
        const overflow = await browser.evaluate(
          "document.scrollingElement.scrollWidth - document.scrollingElement.clientWidth",
        );
        if (overflow > 1) failures.push(`${label}: page overflows horizontally by ${overflow}px`);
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
