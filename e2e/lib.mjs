// Shared helpers for the end-to-end checks: real Chrome, API calls through the UI's nginx proxy, assertions.
import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { chromium } from "playwright-core";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..");

export const BASE = process.env.BASE_URL || "http://localhost:8080";
export const API_DIRECT = process.env.API_URL || "http://localhost:8000"; // only for /metrics (not proxied)
export const OUT = process.env.E2E_OUT || path.join(HERE, "results");
const CHROME_CANDIDATES = [
  process.env.CHROME_PATH,
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
].filter(Boolean);

export const ACTORS = {
  coordinator: { "X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator" },
  crew_lead: { "X-Actor": "Crew lead N1", "X-Actor-Role": "crew_lead" },
  analyst: { "X-Actor": "NRW analyst-A", "X-Actor-Role": "nrw_analyst" },
};

const results = { pass: 0, fail: 0, failures: [] };

export function check(name, cond, info = "") {
  if (cond) {
    results.pass++;
    console.log(`  PASS  ${name}`);
  } else {
    results.fail++;
    results.failures.push(`${name} ${info}`);
    console.log(`  FAIL  ${name} ${info}`);
  }
  return !!cond;
}

export function section(title) {
  console.log(`\n== ${title}`);
}

export async function launch() {
  fs.mkdirSync(OUT, { recursive: true });
  const executablePath = CHROME_CANDIDATES.find((p) => fs.existsSync(p));
  const browser = await chromium.launch(
    // HEADED=1 shows the window; SLOWMO=<ms> slows every action so a person can follow it live.
    { ...(executablePath ? { executablePath } : { channel: "chrome" }), headless: !process.env.HEADED, slowMo: Number(process.env.SLOWMO || 0) },
  );
  const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, acceptDownloads: true });
  const page = await context.newPage();
  const consoleErrors = [];
  page.on("pageerror", (e) => consoleErrors.push(`pageerror: ${e.message}`));
  // The resource URL is kept so a failed load says which request failed (and on which page).
  page.on("console", (m) => m.type() === "error" && consoleErrors.push(`console: ${m.text()} [${m.location()?.url ?? "?"} on ${page.url()}]`));
  console.log(`browser: Chrome ${browser.version()}`);
  return { browser, page, consoleErrors };
}

/** JSON API call through the proxy. Returns {status, body}. */
export async function api(page, method, url, { headers = {}, body } = {}) {
  const r = await page.request.fetch(BASE + url, {
    method,
    headers: { ...headers, ...(body !== undefined ? { "Content-Type": "application/json" } : {}) },
    data: body !== undefined ? JSON.stringify(body) : undefined,
  });
  let json = null;
  try {
    json = await r.json();
  } catch {
    /* non-JSON body */
  }
  return { status: r.status(), body: json };
}

/** Text of one cell of the queue row for `dma` (column index from 0), as the operator sees it. */
export async function cellText(page, dma, col) {
  return page.evaluate(
    ([d, c]) => {
      const tr = [...document.querySelectorAll("table.queue tbody tr")].find(
        (r) => r.querySelector(".dma-id")?.textContent === d,
      );
      return tr ? tr.children[c].innerText.replace(/\s+/g, " ").trim() : null;
    },
    [dma, col],
  );
}

/** Wait (no reload) until the UI's own 5 s poll shows text matching `re` in that cell. */
export async function waitCell(page, dma, col, re, label, timeoutMs = 15000) {
  const t0 = Date.now();
  let txt = null;
  while (Date.now() - t0 < timeoutMs) {
    txt = await cellText(page, dma, col);
    if (txt && re.test(txt)) break;
    await page.waitForTimeout(400);
  }
  check(`UI ${label}`, txt && re.test(txt), `-> got "${txt}"`);
  return txt;
}

/** Click a same-origin link with the download attribute in the page; return the saved file. */
export async function download(page, url) {
  const [dl] = await Promise.all([
    page.waitForEvent("download", { timeout: 15000 }),
    page.evaluate((u) => {
      const a = document.createElement("a");
      a.href = u;
      a.download = "";
      document.body.appendChild(a);
      a.click();
      a.remove();
    }, url),
  ]);
  const file = path.join(OUT, dl.suggestedFilename());
  await dl.saveAs(file);
  return { name: dl.suggestedFilename(), file, text: fs.readFileSync(file, "utf8") };
}

/** Minimal RFC 4180 CSV parser (quoted fields, embedded commas, quotes and newlines). */
export function parseCsv(text) {
  const rows = [];
  let row = [], field = "", q = false;
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (q) {
      if (ch === '"' && text[i + 1] === '"') { field += '"'; i++; }
      else if (ch === '"') q = false;
      else field += ch;
    } else if (ch === '"') q = true;
    else if (ch === ",") { row.push(field); field = ""; }
    else if (ch === "\n" || ch === "\r") {
      if (ch === "\r" && text[i + 1] === "\n") i++;
      row.push(field); rows.push(row); row = []; field = "";
    } else field += ch;
  }
  if (field || row.length) { row.push(field); rows.push(row); }
  const [head, ...rest] = rows.filter((r) => r.length > 1);
  return rest.map((r) => Object.fromEntries(head.map((h, i) => [h, r[i]])));
}

export function compose(args) {
  execSync(`docker compose ${args}`, { cwd: REPO, stdio: "ignore" });
}

export async function waitReady(page, timeoutMs = 120000) {
  const t0 = Date.now();
  while (Date.now() - t0 < timeoutMs) {
    try {
      const r = await page.request.get(`${BASE}/readyz`, { timeout: 3000 });
      if (r.ok()) return Date.now() - t0;
    } catch {
      /* not up yet */
    }
    await new Promise((res) => setTimeout(res, 1000));
  }
  throw new Error("api did not become ready");
}

export function summary(consoleErrors) {
  console.log(`\n== Browser console errors: ${consoleErrors.length}`);
  consoleErrors.forEach((e) => console.log(`  ${e}`));
  console.log(`\nRESULT: ${results.pass} passed, ${results.fail} failed`);
  results.failures.forEach((f) => console.log(`  FAILED: ${f}`));
  return results.fail === 0 && consoleErrors.length === 0;
}
