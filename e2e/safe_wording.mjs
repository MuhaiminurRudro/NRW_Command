// Responsible wording, checked on what the operator actually sees (Chrome, through :8080):
//  1. A work order of type `illegal_connection_review` (uploaded through the UI, synthetic fixture) is shown as
//     "Connection review (category only, not a finding)" and does not raise the area's priority (PDF §3, §15; trap T18).
//  2. No screen ever uses verdict words: queue, every DMA drawer tab, map, case list and every case page, at baseline
//     and after each scenario (A–E and the holdout). The word list matches the backend test (tests/test_fusion.py).
// Run from the repo:  cd e2e && npm run wording   (stack up; resets at the start and the end)
import path from "node:path";
import { BASE, OUT, api, check, launch, section, summary } from "./lib.mjs";

const BANNED = /\b(theft|stealing|fraud|illegal use|illegal|confirmed leak|definitely|proven|certain|dispatching automatically|auto-dispatch(?:ed|ing)?)\b/i;
const DMAS = ["DMA-GUL-014", "DMA-DHN-003", "DMA-MDP-007", "DMA-UTT-011", "DMA-JTR-002", "DMA-BRD-005", "DMA-MOT-012", "DMA-MDP-019"];

const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });

async function textOf(url, selector = "body") {
  await page.goto(`${BASE}${url}`, { waitUntil: "networkidle" });
  return page.locator(selector).first().innerText();
}

async function drawerTexts(dma) {
  await page.goto(`${BASE}/?dma=${dma}`, { waitUntil: "networkidle" });
  const drawer = page.locator("aside.drawer");
  await drawer.waitFor();
  const out = [];
  for (const tab of ["Summary", "Evidence", "Context"]) {
    await drawer.getByRole("tab", { name: new RegExp(tab) }).click();
    await page.waitForTimeout(150);
    if (tab === "Context") await drawer.locator("h3", { hasText: "Work orders" }).waitFor();
    out.push([tab, await drawer.innerText()]);
  }
  return out;
}

async function scan(state) {
  const seen = [];
  seen.push(["queue", await textOf("/", "main")]);
  for (const dma of DMAS) for (const [tab, t] of await drawerTexts(dma)) seen.push([`${dma} ${tab}`, t]);
  seen.push(["map", await textOf("/map", "main")]);
  seen.push(["cases", await textOf("/cases", "main")]);
  const cases = (await api(page, "GET", "/api/cases")).body;
  const list = Array.isArray(cases) ? cases : cases.items ?? cases.cases ?? [];
  for (const c of list) seen.push([c.case_id, await textOf(`/cases/${c.case_id}`, "main")]);
  const hits = seen.filter(([, t]) => BANNED.test(t)).map(([where, t]) => `${where}: "${t.match(BANNED)[0]}"`);
  check(`${state}: no verdict words on ${seen.length} screens (${list.length} case pages)`, hits.length === 0, hits.join("; "));
}

try {
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);

  section("Connection review work order: category only, not a finding");
  const before = (await api(page, "GET", "/api/queue")).body.items.find((i) => i.dma_id === "DMA-UTT-011");
  await page.goto(`${BASE}/data`, { waitUntil: "networkidle" });
  await page.selectOption("select[aria-label='Upload kind']", "work_orders");
  await page.setInputFiles("input[aria-label='Upload file']", path.resolve("fixtures/wo_connection_review.csv"));
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.locator(".notice-ok", { hasText: /1 of 1 rows accepted/ }).waitFor({ timeout: 30000 });
  check("upload accepted", true);
  const after = (await api(page, "GET", "/api/queue")).body.items.find((i) => i.dma_id === "DMA-UTT-011");
  check("priority unchanged by the review work order", after.priority_score === before.priority_score && after.rank === before.rank,
    `${before.rank}/${before.priority_score} -> ${after.rank}/${after.priority_score}`);
  check("not used as a pressure / work-order signal", !after.evidence.some((e) => /connection|illegal/i.test(e.text)),
    JSON.stringify(after.evidence.map((e) => e.text)));
  const ctx = (await drawerTexts("DMA-UTT-011")).find(([tab]) => tab === "Context")[1].replace(/\n/g, " ");
  check("drawer: 'Connection review (category only, not a finding)'",
    /WO-E2E-901\s+Connection review \(category only, not a finding\) · open/.test(ctx), ctx);
  check("drawer: raw type not shown", !/illegal/i.test(ctx), ctx);
  await page.screenshot({ path: path.join(OUT, "wording_connection_review.png") });
  const gul = (await drawerTexts("DMA-GUL-014")).find(([tab]) => tab === "Context")[1];
  check("drawer: other types in plain words (Suspected leak)", /WO-8831\s+Suspected leak/.test(gul), gul);

  section("No verdict words on any screen, at baseline and after every scenario");
  await scan("baseline + review WO");
  // Replays only move the clock forward: B and C share 1 Dec 18:30, A / E / holdout 2 Dec, D 3 Dec.
  for (const s of ["b", "c", "a", "e", "holdout", "d"]) {
    check(`replay ${s}`, (await api(page, "POST", `/api/scenarios/${s}/replay`)).status === 200);
    await scan(`after ${s.toUpperCase()}`);
  }
} catch (e) { check("no exception", false, e.stack); }
finally {
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  const ok = summary(consoleErrors); await browser.close(); process.exit(ok ? 0 : 1);
}
