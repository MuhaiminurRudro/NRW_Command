// Real-time check from the user's side: does a screen that nobody touches update by itself?
// Two separate browser users (own cookies and storage) in real Chrome:
//   VIEWER   opens the queue and never clicks, scrolls or reloads.
//   OPERATOR replays a scenario, assigns a case and switches a fault, all by clicks in the UI.
// A third change comes from the command line (docker compose exec api python -m app.cli), outside any browser.
// For each change we measure the time until the viewer's screen shows it, and we prove the viewer never reloaded.
// Run from the repo:  cd e2e && npm run realtime     (HEADED=1 shows both windows, VIDEO=1 records the viewer;
// the stack ends at baseline)
import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";
import { BASE, OUT, api, check, section, summary } from "./lib.mjs";

const LIMIT_S = Number(process.env.LIMIT_S || 10); // UI polls every 5 s; allow one poll + the recompute
const CHROME = [process.env.CHROME_PATH, "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome"].filter(Boolean).find((p) => fs.existsSync(p));
const REPO = path.resolve(OUT, "../..");
const VIDEO_DIR = path.join(OUT, "realtime_video");
fs.rmSync(VIDEO_DIR, { recursive: true, force: true });

const browser = await chromium.launch({ executablePath: CHROME, headless: !process.env.HEADED, slowMo: Number(process.env.SLOWMO || 0) });
console.log(`browser: Chrome ${browser.version()}`);
const size = { width: 1366, height: 768 };
// VIDEO=1 records the viewer window (needs Playwright's ffmpeg once: npx playwright-core install ffmpeg).
const viewerCtx = await browser.newContext({ viewport: size, ...(process.env.VIDEO ? { recordVideo: { dir: VIDEO_DIR, size } } : {}) });
const operatorCtx = await browser.newContext({ viewport: size });
const viewer = await viewerCtx.newPage();
const operator = await operatorCtx.newPage();
const consoleErrors = [];
for (const [who, p] of [["viewer", viewer], ["operator", operator]]) {
  p.on("pageerror", (e) => consoleErrors.push(`${who} pageerror: ${e.message}`));
  p.on("console", (m) => m.type() === "error" && consoleErrors.push(`${who} console: ${m.text()}`));
}
let navigations = 0;
viewer.on("framenavigated", (f) => f === viewer.mainFrame() && navigations++);

const latencies = [];
const vshot = (name) => viewer.screenshot({ path: path.join(OUT, `realtime_${name}.png`) });
// Text the viewer sees in the queue row for a DMA, cell by cell (rank, area, what we see, confidence, next step).
const row = (dma) => viewer.evaluate((d) => {
  const tr = [...document.querySelectorAll("table.queue tbody tr")].find((r) => r.querySelector(".dma-id")?.textContent === d);
  return tr ? [...tr.children].map((c) => c.innerText.replace(/\s+/g, " ").trim()) : null;
}, dma);
const pill = () => viewer.locator(".health-btn").innerText();
const body = () => viewer.locator("body").innerText();

/** Start the clock, make the change, then watch the untouched viewer until `seen()` is true. */
async function measure(label, change, seen) {
  const t0 = Date.now();
  await change();
  const tChange = (Date.now() - t0) / 1000;
  let ok = false;
  while (Date.now() - t0 < (LIMIT_S + 20) * 1000) {
    if (await seen().catch(() => false)) { ok = true; break; }
    await viewer.waitForTimeout(200);
  }
  const s = (Date.now() - t0) / 1000;
  latencies.push({ label, s, tChange });
  // The limit applies to the wait after the change is saved (the CLI alone spends ~5 s starting Python in the container).
  const lag = Math.max(0, s - tChange);
  check(`${label}: on the viewer ${lag.toFixed(1)} s after the change was saved (total ${s.toFixed(1)} s, limit ${LIMIT_S} s)`, ok && lag <= LIMIT_S);
  await vshot(label.replace(/\W+/g, "_").toLowerCase());
}
const opTab = async (name) => {
  await operator.getByRole("navigation", { name: "Sections" }).getByRole("link", { name, exact: true }).click();
  await operator.waitForTimeout(200);
};
const opNotice = (re) => operator.locator(".notice-ok", { hasText: re }).first().waitFor({ timeout: 30000 });
const cli = (args) => execSync(`docker compose exec -T api python -m app.cli ${args}`, { cwd: REPO, stdio: "pipe", encoding: "utf8" });

try {
  section("Setup: reset, both users open the app");
  check("reset", (await api(operator, "POST", "/api/admin/reset")).status === 200);
  await viewer.goto(BASE, { waitUntil: "networkidle" });
  await viewer.waitForSelector("table.queue tbody tr");
  await operator.goto(BASE, { waitUntil: "networkidle" });
  // A marker in the viewer's page: it survives only if the page is never reloaded.
  await viewer.evaluate(() => { window.__untouched = "same-page"; });
  navigations = 0;
  const b0 = await row("DMA-DHN-003");
  check("viewer baseline: MDP #1, GUL #2, DHN #4 Monitor",
    (await row("DMA-MDP-007"))[0] === "1" && (await row("DMA-GUL-014"))[0] === "2" && b0[0] === "4" && /Monitor/.test(b0[4]));
  await vshot("0_baseline");

  section("1. Operator replays scenario B in the Data tab (another user, another browser profile)");
  await opTab("Data");
  await measure("B replay -> DHN #3 verify reports on the viewer", async () => {
    await operator.getByRole("button", { name: "Replay scenario b" }).click();
    await opNotice(/Scenario B replayed/);
  }, async () => { const r = await row("DMA-DHN-003"); return r?.[0] === "3" && /Verify reports/i.test(r[4]) && /Needs review/i.test(r[3]); });

  section("2. Operator assigns GUL-014 to CREW-N1 on the case page");
  const gulCase = (await api(operator, "GET", "/api/cases?dma_id=DMA-GUL-014")).body.cases[0].case_id;
  await opTab("Cases");
  await operator.locator("table.cases a", { hasText: gulCase }).click();
  await operator.locator(".case-head h2", { hasText: gulCase }).waitFor();
  await operator.locator(".action-buttons").getByRole("button", { name: "Assign crew", exact: true }).click();
  await operator.waitForFunction(() => document.querySelector("select[aria-label='Crew']")?.value === "CREW-N1");
  await measure("Case assign -> viewer row says Assigned to CREW-N1", async () => {
    await operator.locator(".action-form button[type=submit]").click();
    await opNotice(/case is now assigned/);
  }, async () => /Assigned to CREW-N1/.test((await row("DMA-GUL-014"))[4]));

  section("3. Scenario C from the command line (no browser involved)");
  await measure("CLI scenario c -> viewer pill R2 degraded, MDP Low", async () => {
    const out = cli("scenario c");
    check("CLI ran", /c|accepted|replayed/i.test(out), out.slice(0, 200));
  }, async () => /R2 degraded/.test(await pill()) && /Low/.test((await row("DMA-MDP-007"))[3]));

  section("4. Operator switches the ranker off in Admin, then clears it");
  await opTab("Admin");
  await measure("Ranker off -> viewer shows the fallback banner", async () => {
    await operator.selectOption("select[aria-label='Fault ranker']", "down");
    await operator.locator(".notice-ok", { hasText: /Faults now: ranker\. Queue recomputed/ }).first().waitFor({ timeout: 30000 });
  }, async () => /Fallback ranker in use/.test(await body()));
  await measure("Faults cleared -> banner gone on the viewer", async () => {
    await operator.getByRole("button", { name: "Clear runtime faults" }).click();
    await operator.locator(".notice-ok", { hasText: /Faults now: none/ }).first().waitFor({ timeout: 30000 });
  }, async () => !/Fallback ranker in use/.test(await body()));

  section("5. Reset from the command line");
  await measure("CLI reset -> viewer back to baseline", async () => { cli("reset"); },
    async () => {
      const d = await row("DMA-DHN-003"), g = await row("DMA-GUL-014");
      return d?.[0] === "4" && /Monitor/.test(d[4]) && /All systems normal/.test(await pill()) && !/Assigned/.test(g[4]);
    });

  section("The viewer was never touched");
  check("no page reload or navigation in the viewer", navigations === 0, `${navigations} navigations`);
  check("page marker still there (same page instance throughout)", (await viewer.evaluate(() => window.__untouched)) === "same-page");
} catch (e) {
  check("no exception", false, e.stack);
} finally {
  await api(operator, "POST", "/api/admin/reset").catch(() => {});
  await viewerCtx.close(); // writes the video
  await operatorCtx.close();
  const vids = fs.existsSync(VIDEO_DIR) ? fs.readdirSync(VIDEO_DIR).filter((f) => f.endsWith(".webm")) : [];
  if (vids.length) {
    const dest = path.join(OUT, "realtime_viewer.webm");
    fs.copyFileSync(path.join(VIDEO_DIR, vids[0]), dest);
    console.log(`\nviewer video: ${dest}`);
  }
  console.log("\n== Time until the untouched viewer showed each change");
  for (const l of latencies) console.log(`  ${Math.max(0, l.s - l.tChange).toFixed(1).padStart(5)} s after saving (${l.s.toFixed(1)} s total)  ${l.label}`);
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
