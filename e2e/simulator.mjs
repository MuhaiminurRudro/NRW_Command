// What-if simulator in real Chrome: sliders, presets and system switches re-rank the areas through the real engine,
// the explanation says what changed and why, and the live queue is never touched.
// Run from the repo:  cd e2e && npm run simulator   (the stack must be up, at baseline)
import path from "node:path";
import { BASE, OUT, api, check, launch, section, summary } from "./lib.mjs";

const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });

const shot = (name) => page.screenshot({ path: path.join(OUT, `sim_${name}.png`), fullPage: true });
const text = (sel) => page.locator(sel).first().innerText();
const waitFor = async (fn, label, timeout = 15000) => {
  const t0 = Date.now();
  let v;
  while (Date.now() - t0 < timeout) {
    v = await fn().catch(() => false);
    if (v) return check(label, true);
    await page.waitForTimeout(250);
  }
  return check(label, false, `-> last ${JSON.stringify(v)}`);
};
const rowLoc = (dma) => page.locator("table.sim-table tbody tr", { has: page.locator(".dma-id", { hasText: dma }) });
const row = async (dma) => (await rowLoc(dma).locator("td").allInnerTexts()).map((t) => t.replace(/\s+/g, " ").trim());
const order = async () => page.locator("table.sim-table tbody tr .dma-id").allInnerTexts();
const settled = () => page.locator(".sim-status", { hasText: /ms/ }).waitFor({ timeout: 15000 });
const why = () => text(".sim-detail .panel");
const alertText = () => text(".sim-detail pre.card-text");
const slider = (label) => page.getByLabel(label, { exact: true });

let liveBefore = null;
try {
  liveBefore = (await api(page, "GET", "/api/queue")).body;
  const statusBefore = (await api(page, "GET", "/api/system/status")).body;
  await page.goto(BASE, { waitUntil: "networkidle" });

  section("1. Opening the simulator");
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name: "Simulator", exact: true }).click();
  await page.locator("table.sim-table tbody tr").nth(7).waitFor();
  await settled();
  check("URL is /simulate", new URL(page.url()).pathname === "/simulate", page.url());
  check("labelled as a simulation, not live data", /Simulation · not live data/.test(await text(".page-head")));
  check("says nothing is saved", /Nothing is saved; the live queue is not affected/.test(await text(".page-head")));
  check("starts from the live ranking", JSON.stringify(await order()) === JSON.stringify(liveBefore.items.map((i) => i.dma_id)), JSON.stringify(await order()));
  check("status: live data, nothing changed yet", /Live data, nothing changed yet · ranked by learned-hgb-1\.0/.test(await text(".sim-status")));
  check("Jatrabari selected by default", (await page.locator("#sim-area").inputValue()) === "DMA-JTR-002");
  check("sliders start at the live values", (await slider("Night flow vs normal").inputValue()) === "-1" && /live: -1%/.test(await text(".sim-field")));
  check("nothing changed explanation", /Nothing changed for this area yet/.test(await why()));
  await shot("1_start");

  section("2. A leak in Jatrabari (slider)");
  await slider("Night flow vs normal").fill("60");
  await waitFor(async () => (await order())[0] === "DMA-JTR-002", "JTR moves to #1 after the slider change");
  await settled();
  let r = await row("DMA-JTR-002");
  check("JTR row: #1 ▲2, Suspected physical loss, acoustic survey", /^1 ▲2$/.test(r[0]) && /Suspected physical loss/.test(r[3]) && /Acoustic survey/.test(r[5]), JSON.stringify(r));
  check("JTR priority shows the old value", /was 2\.4/.test(r[2]), r[2]);
  check("MDP and GUL each move down one place", /▼1/.test((await row("DMA-MDP-007"))[0]) && /▼1/.test((await row("DMA-GUL-014"))[0]));
  const w = await why();
  check("why: rank, pattern, flow score, rule F1", /Rank #3 → #1/.test(w) && /No unusual pattern → Suspected physical loss/.test(w) &&
    /Flow anomalies score 0\.00 → /.test(w) && /Rule F1 now applies\. Corroboration/.test(w), w.slice(0, 400));
  check("why: other areas moved, with the reason", /Mirpur-10 Block A: #1 → #2 \(its own score is unchanged; others moved past it\)/.test(w), w);
  check("alert (EN) states the simulated night flow", /Night flow in Jatrabari Kadamtali \(DMA-JTR-002\) is 60% above normal/.test(await alertText()));
  const newEv = await page.locator("ul.sim-evidence li.ev-new").allInnerTexts();
  check("evidence marks new items (suspected-loss band)", newEv.some((t) => /Suspected loss ~/.test(t)), JSON.stringify(newEv));
  check("changed field is highlighted with a reset link", (await page.locator(".sim-field.changed").count()) === 1 &&
    (await page.locator(".sim-field.changed .link-btn", { hasText: "reset" }).count()) === 1);
  check("area list marks the changed area", /● Jatrabari Kadamtali/.test(await page.locator("#sim-area option:checked").innerText()));
  check("status names the new rank", /Jatrabari Kadamtali is now #1/.test(await text(".sim-status")));
  await shot("2_leak");

  section("3. Keyboard: arrow keys move a slider");
  const days = slider("…for how many days");
  const d0 = Number(await days.inputValue());
  await days.focus();
  await page.keyboard.press("ArrowRight");
  await page.keyboard.press("ArrowRight");
  check("days slider +2 by keyboard", Number(await days.inputValue()) === d0 + 2, `${d0} -> ${await days.inputValue()}`);
  await settled();

  section("4. Reset one field");
  await page.locator(".sim-field.changed .link-btn", { hasText: "reset" }).first().click();
  await page.locator(".sim-field.changed .link-btn", { hasText: "reset" }).first().click();
  await waitFor(async () => (await order())[2] === "DMA-JTR-002" && (await page.locator(".sim-field.changed").count()) === 0, "reset: JTR back to #3, no changed fields");

  section("5. Preset: viral rumour (Dhanmondi)");
  await page.getByRole("button", { name: "Viral rumour" }).click();
  await waitFor(async () => /Report-driven suspicion/.test((await row("DMA-DHN-003"))[3] ?? ""), "DHN: report-driven suspicion");
  await settled();
  check("preset selects the area and tells the story", (await page.locator("#sim-area").inputValue()) === "DMA-DHN-003" && /mostly shares on social media/.test(await text(".sim-story")));
  r = await row("DMA-DHN-003");
  check("DHN: needs review, verify reports, rule F2, still below the measured leaks", /Needs review/.test(r[4]) && /Verify reports/.test(r[5]) && /F2/.test(r[5]) && !/^[12] /.test(r[0]), JSON.stringify(r));
  check("why: rule F2 and the viral discount", /Rule F2 now applies\. Reports only/.test(await why()) && /viral discount applied/.test(await why()));
  check("report sliders show the preset", (await slider("New reports").inputValue()) === "12" && (await slider("Share from social media").inputValue()) === "85");
  check("EN alert: 12 reports, 6 repeat, needs verification", /12 reports came in from the Dhanmondi 27 area, but 6 of them repeat an earlier complaint \(6 unique\)/.test(await alertText()) && /needs verification/.test(await alertText()), await alertText());
  await page.locator(".sim-detail").getByRole("tab", { name: "বাংলা" }).click();
  const bn = await alertText();
  check("Bangla alert in Bengali script", (bn.match(/[ঀ-৿]/g) ?? []).length > 100 && /যাচাই/.test(bn), bn.slice(0, 60));
  await page.locator(".sim-detail").getByRole("tab", { name: "EN" }).click();
  await shot("5_rumour");

  section("6. Preset: billing glitch, sensor offline, leak repaired");
  await page.getByRole("button", { name: "Billing glitch" }).click();
  await waitFor(async () => /Possible billing artifact/.test((await row("DMA-BRD-005"))[3] ?? "") && /Data review/.test((await row("DMA-BRD-005"))[5] ?? ""), "BRD: billing artifact -> data review (no field team)");
  await page.getByRole("button", { name: "Sensor offline" }).click();
  await waitFor(async () => /Check sensor feed/.test((await row("DMA-GUL-014"))[5] ?? "") && /F5/.test((await row("DMA-GUL-014"))[5] ?? ""), "GUL: sensor offline -> F5, check sensor feed");
  await settled();
  check("offline: the delay slider appears", (await slider("Offline for").count()) === 1);
  check("EN alert says the sensor is offline", /The pressure sensor is offline/.test(await alertText()));
  await page.getByRole("button", { name: "Leak repaired" }).click();
  await waitFor(async () => {
    const g = await row("DMA-GUL-014");
    // its two live citizen reports remain, so the row still shows a report cluster, but no physical loss
    return !/Suspected physical loss/.test(g[3] ?? "") && /Report cluster/.test(g[3] ?? "") && /Monitor/.test(g[5] ?? "") && (await order())[0] === "DMA-MDP-007";
  }, "GUL: leak repaired -> no physical loss (live reports remain), monitor, below MDP");
  await settled();
  check("repaired: work order evidence shown as gone", (await page.locator("ul.sim-evidence li.ev-gone", { hasText: "WO-8831" }).count()) >= 1);

  section("7. Area without a sensor gets a simulated one");
  await page.getByRole("button", { name: "Reset to live data" }).click();
  await page.locator("#sim-area").selectOption("DMA-UTT-011");
  check("UTT: says it has no sensor", /no pressure sensor/.test(await text(".sim-controls")));
  await page.getByLabel("Pressure sensor", { exact: true }).selectOption("live");
  await page.getByLabel("Low-pressure event now", { exact: true }).selectOption("high");
  await waitFor(async () => /Pressure & work orders score 0\.\d\d → 0\.\d\d/.test(await why()), "UTT: the pressure role score rises with the simulated sensor and event");
  await waitFor(async () => (await page.locator("ul.sim-evidence li.ev-new", { hasText: "PE-SIM-UTT-011" }).count()) === 1, "UTT: the simulated pressure event is listed as new evidence");

  section("8. System switches");
  await page.getByRole("button", { name: "Reset to live data" }).click();
  await page.getByLabel("Switch off Learned ranker").check();
  await waitFor(async () => /ranked by fallback-mcda-1\.0/.test(await text(".sim-status")), "ranker off: fallback ranker used");
  await waitFor(async () => (await page.locator("table.sim-table .badge.review").count()) === 8, "ranker off: every area needs review (F10)");
  await page.getByLabel("Switch off Learned ranker").uncheck();
  await page.getByRole("button", { name: "Flow analysis down" }).click();
  await waitFor(async () => (await order())[0] === "DMA-GUL-014", "R1 off: GUL (reports + pressure) leads; MDP falls without flow evidence");
  await settled();
  check("R1 off: why says the role is unavailable and F7 applies", /Flow anomalies is unavailable/.test(await why()) && /Rule F7 now applies/.test(await why()));
  check("R1 off: every row says 'R1 unavailable' (not just 'No unusual pattern')", (await page.locator("table.sim-table .age-bad", { hasText: "R1 unavailable" }).count()) === 8);
  await shot("8_r1_off");

  section("9. The live queue was never touched");
  const liveAfter = (await api(page, "GET", "/api/queue")).body;
  const statusAfter = (await api(page, "GET", "/api/system/status")).body;
  check("same live snapshot", liveAfter.snapshot_id === liveBefore.snapshot_id && statusAfter.snapshot.id === statusBefore.snapshot.id);
  check("same live ranking and ranker", JSON.stringify(liveAfter.items.map((i) => [i.dma_id, i.priority_score])) ===
    JSON.stringify(liveBefore.items.map((i) => [i.dma_id, i.priority_score])) && statusAfter.ranker === "learned-hgb-1.0");
  check("no live faults or breaker trips", statusAfter.faults.length === 0 && Object.values(statusAfter.roles).every((s) => s === "ok"), JSON.stringify(statusAfter.roles));
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name: "Queue", exact: true }).click();
  await page.locator("table.queue tbody tr").nth(7).waitFor();
  check("Queue tab: live order unchanged, no fallback banner", (await page.locator("table.queue tbody tr .dma-id").first().innerText()) === "DMA-MDP-007" &&
    (await page.locator(".banner-error").count()) === 0);

  section("10. Reset to live data");
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name: "Simulator", exact: true }).click();
  await page.locator("table.sim-table tbody tr").nth(7).waitFor();
  await settled();
  check("state is fresh when coming back", /Live data, nothing changed yet/.test(await text(".sim-status")));
} catch (e) {
  check("no exception", false, e.stack);
  await shot("error").catch(() => {});
} finally {
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
