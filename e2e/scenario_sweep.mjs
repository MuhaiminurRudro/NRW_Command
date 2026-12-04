// Scenario sweep through the UI (open item O14): scenarios A, D, E and the holdout, each replayed by clicks in the
// Data tab from a fresh reset, then checked where an operator would look: the top-bar clock, the queue row, the evidence
// drawer (Summary, Evidence, Context) and, for E, the case page. B and C are covered by demo_rehearsal.mjs.
// Run from the repo:  cd e2e && npm run sweep   (the stack must be up; it ends at baseline)
import path from "node:path";
import { BASE, OUT, api, check, launch, section, summary } from "./lib.mjs";

const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });

const shot = (name) => page.screenshot({ path: path.join(OUT, `sweep_${name}.png`) });
const text = (sel) => page.locator(sel).first().innerText();
const waitFor = async (fn, label, timeout = 20000) => {
  const t0 = Date.now();
  let v;
  while (Date.now() - t0 < timeout) {
    v = await fn().catch(() => false);
    if (v) return check(label, true);
    await page.waitForTimeout(300);
  }
  return check(label, false, `-> last ${JSON.stringify(v)}`);
};
const tab = async (name) => {
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name, exact: true }).click();
  await page.waitForTimeout(200);
};
const notice = (re, label) => waitFor(async () => (await page.locator(".notice-ok").allInnerTexts()).some((t) => re.test(t)), label, 30000);
const rowLoc = (dma) => page.locator("table.queue tbody tr", { has: page.locator(".dma-id", { hasText: dma }) });
/** Cells of the queue row as the operator reads them: rank, area, what we see, confidence, next safe step. */
const row = async (dma) => (await rowLoc(dma).locator("td").allInnerTexts()).map((t) => t.replace(/\s+/g, " ").trim());
const priorityTitle = async (dma) => rowLoc(dma).locator("span.rank").getAttribute("title");
const clock = () => text(".clock");
const openDrawer = async (dma) => {
  await tab("Queue");
  await rowLoc(dma).click();
  await page.locator(`.drawer[aria-label="Evidence for ${dma}"]`).waitFor();
};
const drawerTab = async (name) => {
  await page.locator(".drawer").getByRole("tab", { name, exact: true }).click();
  await page.waitForTimeout(250);
};
const drawer = () => text(".drawer");
const closeDrawer = async () => {
  await page.locator(".drawer button.close").click();
  await page.locator(".drawer").waitFor({ state: "detached" });
};

async function resetAndReplay(id, rowsAccepted, clockDhaka) {
  await tab("Data");
  await page.getByRole("button", { name: "Reset to baseline" }).click();
  await page.getByRole("button", { name: "Reset everything" }).click();
  await notice(/Reset to baseline: database re-seeded/, `${id}: reset by clicks`);
  await page.getByRole("button", { name: `Replay scenario ${id.toLowerCase()}` }).click();
  await notice(new RegExp(`Scenario ${id.toUpperCase()} replayed: ${rowsAccepted} rows accepted, 0 rejected`), `${id}: replay by click -> ${rowsAccepted} rows accepted, 0 rejected`);
  await waitFor(async () => (await clock()).includes(clockDhaka), `${id}: top-bar clock moves to ${clockDhaka} Dhaka`);
  await tab("Queue");
}

let gulBaseline = null;
try {
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector("table.queue tbody tr");
  gulBaseline = await priorityTitle("DMA-GUL-014");

  // ------------------------------------------------------------------ A
  section("Scenario A: billing-cycle consumption spike (JTR-002)");
  await resetAndReplay("a", 1, "2025-12-02 12:00");
  await waitFor(async () => (await row("DMA-JTR-002"))[0] === "3" && /Possible billing artifact/.test((await row("DMA-JTR-002"))[2]),
    "A: JTR row #3 with 'Possible billing artifact'");
  let r = await row("DMA-JTR-002");
  check("A: JTR stays out of the top 2", Number(r[0]) > 2);
  check("A: JTR needs review, next step Data review, no crew", /Needs review/.test(r[3]) && /^Data review/.test(r[4]) && !/CREW-/.test(r[4]), JSON.stringify(r));
  await shot("A_queue");
  await openDrawer("DMA-JTR-002");
  let t = await drawer();
  check("A: drawer next step 'DMA and meter data review - no field dispatch'", /DMA and meter data review - no field dispatch/.test(t));
  check("A: R1 note 'score adjusted 0.10 -> 0.00 by fusion rule'", /score adjusted 0\.10 -> 0\.00 by fusion rule/.test(t));
  await drawerTab("Evidence");
  t = await drawer();
  check("A: rule F3 (billing artifact) listed", /Rules applied[\s\S]*F3[\s\S]*Billing artifact/.test(t));
  await shot("A_jtr_evidence");
  await closeDrawer();

  // ------------------------------------------------------------------ D
  section("Scenario D: heat demand + real leak in one DMA (MDP-007)");
  await resetAndReplay("d", 2, "2025-12-03 12:00");
  await waitFor(async () => /Multi-cause/.test((await row("DMA-MDP-007"))[2]), "D: MDP row shows 'Multi-cause'");
  r = await row("DMA-MDP-007");
  check("D: MDP #1 with Multi-cause, Suspected physical loss and Demand surge", r[0] === "1" && /Suspected physical loss/.test(r[2]) && /Demand surge/.test(r[2]), JSON.stringify(r));
  check("D: MDP next step Acoustic survey", /^Acoustic survey/.test(r[4]));
  await shot("D_queue");
  await openDrawer("DMA-MDP-007");
  t = await drawer();
  check("D: next step says 'note the demand component'", /note the demand component/.test(t));
  check("D: demand share kept out of the loss band (shown as a caveat)", /the demand share is not counted in the loss band/.test(t));
  await drawerTab("Evidence");
  t = await drawer();
  check("D: rule F6 (multi-cause) listed", /Rules applied[\s\S]*F6[\s\S]*Multi-cause/.test(t));
  check("D: disagreement shown (rule pattern vs learned classifier)", /R1 rule pattern and learned classifier disagree/.test(t));
  await shot("D_mdp_evidence");
  await closeDrawer();
  await openDrawer("DMA-GUL-014");
  t = await drawer();
  check("D: other areas are honest about the 54 h old metrics after the clock jump (O15)", /latest reading is 54 h old/.test(t));
  await closeDrawer();

  // ------------------------------------------------------------------ E
  section("Scenario E: work order closed, metrics normalise (GUL-014)");
  await resetAndReplay("e", 2, "2025-12-02 12:00");
  await waitFor(async () => /Recovering/.test((await row("DMA-GUL-014"))[2]), "E: GUL row shows 'Recovering'");
  r = await row("DMA-GUL-014");
  check("E: GUL next step Monitor, no crew", /^Monitor/.test(r[4]) && !/CREW-/.test(r[4]), JSON.stringify(r));
  const pt = await priorityTitle("DMA-GUL-014");
  check(`E: GUL priority drops (${gulBaseline} at baseline -> ${pt})`,
    Number(pt?.match(/[\d.]+/)?.[0]) < 10 && Number(gulBaseline?.match(/[\d.]+/)?.[0]) > 90);
  check("E: queue row shows the case closed", /closed/i.test(r[4]));
  await shot("E_queue");
  await openDrawer("DMA-GUL-014");
  t = await drawer();
  check("E: next step 'Monitor for 48 h and confirm the closure'", /Monitor for 48 h and confirm the closure/.test(t));
  await drawerTab("Evidence");
  check("E: rule F8 (recovering) listed", /Rules applied[\s\S]*F8[\s\S]*Recovering/.test(await drawer()));
  await drawerTab("Context");
  await page.locator(".drawer h3", { hasText: "Work orders" }).waitFor();
  t = await drawer();
  check("E: WO-8831 shown closed with code leak_repaired", /WO-8831 Suspected leak · closed[\s\S]*\(leak_repaired\)/.test(t));
  await shot("E_gul_context");
  await closeDrawer();
  const gulCase = (await api(page, "GET", "/api/cases?dma_id=DMA-GUL-014")).body.cases[0].case_id;
  await tab("Cases");
  await page.locator("table.cases a", { hasText: gulCase }).click();
  await page.locator(".case-head h2", { hasText: gulCase }).waitFor();
  t = await text("main");
  check("E: case page status Closed", /Closed/.test(await text(".case-head")));
  check("E: audit timeline 'Closed by work order' by system:wo_sync with the WO note",
    /Closed by work order[\s\S]*system:wo_sync[\s\S]*WO-8831 closed via ingest \(leak_repaired\)/.test(t));
  check("E: no case actions left to take", (await page.locator(".action-buttons button").count()) === 0);
  // The case went new -> closed: the stepper must not tick steps nobody took.
  const steps = await page.locator("ol.stepper li").evaluateAll((els) => els.map((e) => `${e.className.trim()}:${e.innerText.replace(/\s+/g, " ").trim()}`));
  check("E: stepper ticks only New and Closed; Assigned to Resolved shown as skipped",
    /^done.*New$/.test(steps[0]) && steps.slice(1, 5).every((x) => /^skipped.*skipped$/i.test(x)) && /^done.*Closed$/.test(steps[5]), JSON.stringify(steps));
  await shot("E_case_closed");

  // ------------------------------------------------------------------ holdout
  section("Holdout self-test: BRD-005 leak injected, UTT-011 control");
  await resetAndReplay("holdout", 2, "2025-12-02 12:00");
  await waitFor(async () => /Suspected physical loss/.test((await row("DMA-BRD-005"))[2]), "holdout: BRD-005 row shows 'Suspected physical loss'");
  r = await row("DMA-BRD-005");
  check("holdout: BRD-005 rises to #3 (was #5 at baseline)", r[0] === "3", JSON.stringify(r));
  check("holdout: BRD-005 next step Acoustic survey, queued because crew capacity is full", /^Acoustic survey/.test(r[4]) && !/CREW-/.test(r[4]));
  const u = await row("DMA-UTT-011");
  check("holdout: UTT-011 control not flagged (No unusual pattern, Monitor)", /No unusual pattern/.test(u[2]) && /^Monitor/.test(u[4]), JSON.stringify(u));
  await shot("H_queue");
  await openDrawer("DMA-BRD-005");
  t = await drawer();
  check("holdout: BRD drawer says the crew is queued (capacity full this shift)", /Queued - crew capacity full this shift/.test(t));
  check("holdout: estimated reading flagged, last known values shown", /flagged estimated; last known values from/.test(t));
  await shot("H_brd_summary");
  await closeDrawer();
} catch (e) {
  check("no exception", false, e.stack);
} finally {
  section("Reset to baseline at the end");
  check("final reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
