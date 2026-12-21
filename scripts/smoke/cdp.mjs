// A minimal headless Chrome driver over the DevTools protocol, for the browser smoke test.
// Uses Node's built-in fetch and WebSocket and a locally installed Chrome or Edge, so the repo
// needs no browser-automation dependency (Playwright would download its own browsers).
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

const CANDIDATES = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
];

export function findChrome() {
  const found = CANDIDATES.find((path) => path && existsSync(path));
  if (!found) throw new Error("No Chrome or Edge found: set CHROME_PATH to a Chromium-based browser");
  return found;
}

export async function launch() {
  const executable = findChrome();
  const profile = mkdtempSync(join(tmpdir(), "ledgerlens-smoke-"));
  const chrome = spawn(executable, [
    "--headless=new",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "--no-first-run",
    "--no-default-browser-check",
    "about:blank",
  ]);
  // Only connect to the browser we launched. A fixed port can belong to another session.
  let startError;
  chrome.once("error", (error) => { startError = error; });
  let url;
  for (let i = 0; i < 75 && !url && !startError && chrome.exitCode === null; i++) {
    try {
      const port = Number(readFileSync(join(profile, "DevToolsActivePort"), "utf8").split("\n")[0]);
      if (!port) throw new Error("Waiting for DevTools");
      const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`, {
        signal: AbortSignal.timeout(1000),
      })).json();
      url = targets.find((t) => t.type === "page")?.webSocketDebuggerUrl;
    } catch {
      // not listening yet
    }
    if (!url) await sleep(200);
  }
  if (!url) {
    chrome.kill();
    rmSync(profile, { recursive: true, force: true, maxRetries: 5 });
    throw startError ?? new Error("Chrome did not start");
  }
  const ws = new WebSocket(url);
  await new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve);
    ws.addEventListener("error", reject);
  });
  let seq = 0;
  const pending = new Map();
  const problems = [];
  ws.addEventListener("message", (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    } else if (msg.method === "Network.responseReceived") {
      // React Query can display a partial page after an HTTP error without throwing in JS.
      const { type, response } = msg.params;
      if (response.status >= 400 && ["Document", "Fetch", "XHR"].includes(type)) {
        problems.push(`HTTP ${response.status}: ${new URL(response.url).pathname}`);
      }
    } else if (msg.method === "Runtime.exceptionThrown") {
      const d = msg.params.exceptionDetails;
      problems.push(`exception: ${d.exception?.description ?? d.text}`);
    } else if (msg.method === "Runtime.consoleAPICalled" && msg.params.type === "error") {
      problems.push(`console.error: ${msg.params.args.map((a) => a.value ?? a.description).join(" ")}`);
    }
  });
  const send = (method, params = {}) => {
    const id = ++seq;
    ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  };
  await send("Network.enable");
  await send("Runtime.enable");
  await send("Page.enable");
  await send("Emulation.setFocusEmulationEnabled", { enabled: true }); // focus events in headless mode

  const evaluate = async (expression) => {
    const r = await send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (r.exceptionDetails) {
      throw new Error(`evaluate failed: ${r.exceptionDetails.exception?.description ?? r.exceptionDetails.text}`);
    }
    return r.result.value;
  };
  const waitFor = async (expression, label, timeout = 30000) => {
    const start = Date.now();
    while (Date.now() - start < timeout) {
      const state = await evaluate(`({
        problem: document.querySelector('main [role="alert"]')?.innerText,
        ready: Boolean(${expression})
      })`);
      if (state.problem) throw new Error(`${label}: ${state.problem}`);
      if (state.ready) return;
      await sleep(200);
    }
    throw new Error(`timed out waiting for: ${label}`);
  };
  const viewport = (width, height) =>
    send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: 1, mobile: false });
  return {
    problems,
    evaluate,
    waitFor,
    viewport,
    /** Case-insensitive: `innerText` applies CSS text-transform. */
    hasText: (s) => `document.body.innerText.toLowerCase().includes(${JSON.stringify(s.toLowerCase())})`,
    goto: async (href) => {
      const { errorText } = await send("Page.navigate", { url: href });
      if (errorText) throw new Error(`${href}: ${errorText}`);
      await sleep(300);
      await waitFor("document.readyState === 'complete'", `load ${href}`);
    },
    /** A PNG of the whole page at ``width`` (height capped), then the viewport is restored; with
     * ``fullPage: false``, just the current viewport at its scroll position. */
    shot: async (dir, name, width = 1440, height = 900, { fullPage = true } = {}) => {
      mkdirSync(dir, { recursive: true });
      if (fullPage) {
        const full = await evaluate("document.scrollingElement.scrollHeight");
        await viewport(width, Math.min(full, 3200));
        await sleep(300);
      }
      const { data } = await send("Page.captureScreenshot", { format: "png" });
      writeFileSync(join(dir, `${name}.png`), Buffer.from(data, "base64"));
      await viewport(width, height);
    },
    close: () => {
      try {
        ws.close();
      } catch {
        // already closed
      }
      chrome.kill();
      setTimeout(() => {
        try {
          rmSync(profile, { recursive: true, force: true });
        } catch {
          // Chrome may still hold the profile; it is in the temp directory
        }
      }, 500);
    },
  };
}
