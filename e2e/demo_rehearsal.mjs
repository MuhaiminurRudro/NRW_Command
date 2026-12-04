// Demo rehearsal (plan 9.6-9.7): drives docs/DEMO_SCRIPT.md click by click in real Chrome, checks that each step
// shows what the script says, times each demo and saves one screenshot per step to results/demo_*.png.
// Run from the repo:  cd e2e && npm run demo   (the stack must be up; every demo resets first, the stack ends at baseline)
//   DEMO=B|C|BC     run one demo only (default: all three)
//   RUNS=2          repeat (the 9.7 rehearsal runs each demo twice)
//   HEADED=1 PAUSE=6000   show the window and hold each step for 6 s, so a presenter can practise over it
import { execSync } from "node:child_process";
import fs from "node:fs";
import path from "node:path";
import { BASE, OUT, api, check, launch, section, summary } from "./lib.mjs";

const RUNS = Number(process.env.RUNS || 1);
const ONLY = (process.env.DEMO || "").toUpperCase();
const PAUSE = Number(process.env.PAUSE || 0);
const GRAFANA = process.env.GRAFANA_URL || "http://localhost:3000";
const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 }); // projector resolution

let run = 1;
const shot = (name) => page.screenshot({ path: path.join(OUT, `demo_${name}${RUNS > 1 ? `_run${run}` : ""}.png`) });
const step = async (name) => {
  await shot(name);
  if (PAUSE) await page.waitForTimeout(PAUSE);
};
const queueApi = async () => (await api(page, "GET", "/api/queue")).body;
const caseOf = async (dma) => (await api(page, "GET", `/api/cases?dma_id=${dma}`)).body.cases[0];
const text = (sel) => page.locator(sel).first().innerText();
const count = (sel) => page.locator(sel).count();
const waitFor = async (fn, label, timeout = 20000) => {
  const t0 = Date.now();
  let v;
  while (Date.now() - t0 < timeout) {
    v = await fn();
    if (v) return check(label, true);
    await page.waitForTimeout(300);
  }
  return check(label, false, `-> last ${JSON.stringify(v)}`);
};
const notice = (re, label) => waitFor(async () => {
  const all = await page.locator(".notice-ok").allInnerTexts();
  return all.some((t) => re.test(t)) || false;
}, label, 30000);
const tab = async (name) => {
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name, exact: true }).click();
  await page.waitForTimeout(200);
};
const setRole = async (role) => {
  await page.selectOption(".role-switch select", role);
  await page.waitForTimeout(300);
};
const rowRank = async (dma) => {
  const t = await page.locator("table.queue tbody tr", { has: page.locator(".dma-id", { hasText: dma }) }).locator("td").first().innerText();
  return Number(t.trim());
};
const ranks = async () => page.evaluate(() =>
  [...document.querySelectorAll("table.queue tbody tr .dma-id")].map((e) => e.textContent));
const openDrawer = async (dma) => {
  await tab("Queue");
  await page.locator("table.queue tbody tr", { has: page.locator(".dma-id", { hasText: dma }) }).click();
  await page.locator(`.drawer[aria-label="Evidence for ${dma}"]`).waitFor();
};
const drawerTab = async (name) => {
  await page.locator(".drawer").getByRole("tab", { name, exact: true }).click();
  await page.waitForTimeout(250);
};
const drawerText = () => text(".drawer");
const closeDrawer = async () => {
  await page.locator(".drawer button.close").click();
  await page.locator(".drawer").waitFor({ state: "detached" });
};
const openCase = async (caseId) => {
  await tab("Cases");
  await page.locator("table.cases a", { hasText: caseId }).click();
  await page.locator(".case-head h2", { hasText: caseId }).waitFor();
};
const actBtn = (name) => page.locator(".action-buttons").getByRole("button", { name, exact: true });
const submit = () => page.locator(".action-form button[type=submit]").click();

const resetUi = async () => {
  await tab("Data");
  await page.getByRole("button", { name: "Reset to baseline" }).click();
  await page.getByRole("button", { name: "Reset everything" }).click();
  await notice(/Reset to baseline: database re-seeded/, "Data > Reset to baseline > Reset everything -> notice");
  await tab("Queue");
  await waitFor(async () => (await api(page, "GET", "/api/system/status")).body.scenarios_applied.length === 0, "no scenario applied");
};
const replayUi = async (id) => {
  await tab("Data");
  await page.getByRole("button", { name: `Replay scenario ${id}` }).click();
  await notice(new RegExp(`Scenario ${id.toUpperCase()} replayed: \\d+ rows accepted, 0 rejected`), `Data > Replay scenario ${id} -> notice`);
};

// ------------------------------------------------------------------------------------------------ Demo B
async function demoB() {
  section(`Demo B: report flood (run ${run})`);
  // 1. Reset, baseline queue, GUL card
  await resetUi();
  await waitFor(async () => JSON.stringify((await ranks()).slice(0, 2)) === '["DMA-MDP-007","DMA-GUL-014"]', "B1 baseline: MDP-007 #1, GUL-014 #2");
  check("B1 factor bars shown for the top two", (await count("table.queue tbody tr .factor-bar")) >= 2);
  await step("B1_baseline_queue");
  await openDrawer("DMA-GUL-014");
  const gul = await drawerText();
  check("B1 GUL card: Why it ranks #2, High confidence, acoustic survey", /Why it ranks #2/.test(gul) && /High confidence/.test(gul) && /Acoustic survey/i.test(gul));
  await step("B1_gul_card");
  await closeDrawer();

  // 2. Replay B
  await replayUi("b");
  // Batch row: id, kind, source, file, status, total, accepted, rejected, finished.
  await waitFor(async () => (await page.locator("table").nth(1).locator("tbody tr").allInnerTexts())
    .some((r) => /citizen_reports_burst\.csv	completed	10	10	0	/.test(r)), "B2 ingest table: citizen_reports_burst.csv 10 of 10 accepted, 0 rejected");
  await step("B2_replay_notice");
  await tab("Queue");
  await waitFor(async () => (await ranks())[2] === "DMA-DHN-003", "B2 queue refreshed: DHN-003 now #3");

  // 3. DHN reports
  await openDrawer("DMA-DHN-003");
  await drawerTab("Evidence");
  let t = await drawerText();
  check("B3 evidence: 10 reports in 18 min, 6 unique, 4 duplicates, social 8",
    /10 reports in 18 min near Dhanmondi 27: 6 unique, 4 duplicates; channels: social 8, app 1, call center 1/.test(t), t.slice(0, 300));
  await drawerTab("Context");
  await page.locator(".drawer ul.reports").waitFor();
  const reps = await page.locator(".drawer ul.reports li").allInnerTexts();
  const burst = reps.filter((r) => /RPT-B-/.test(r));
  check("B3 context: 10 burst reports listed", burst.length === 10, `${burst.length}`);
  check("B3 all 10 in one incident", new Set(burst.map((r) => r.match(/INC-[\w-]+/)?.[0])).size === 1);
  check("B3 4 marked duplicate of RPT-B-0001", burst.filter((r) => /duplicate of RPT-B-0001/.test(r)).length === 4);
  check("B3 3 placed by landmark", burst.filter((r) => /placed by landmark/.test(r)).length === 3);
  check("B3 language correction shown (RPT-1020: mixed, file said en)", reps.some((r) => /RPT-1020/.test(r) && /mixed \(file said en\)/.test(r)));
  await step("B3_dhn_reports");

  // 4. Fusion conflict
  await drawerTab("Evidence");
  t = await drawerText();
  check("B4 rule F2 listed under Rules applied", /Rules applied[\s\S]*F2/.test(t));
  check("B4 disagreement: reports up, flow and pressure flat", /Citizen reports elevated .* while flow and pressure are flat/.test(t));
  check("B4 alternatives: report noise, supply interruption, physical loss", /Alternatives considered[\s\S]*report noise[\s\S]*supply interruption[\s\S]*physical loss/i.test(t));
  await step("B4_dhn_conflict");
  await drawerTab("Summary");
  t = await drawerText();
  check("B4 Medium confidence + Needs review badges", /Medium confidence/.test(t) && /Needs review/.test(t));
  check("B4 next safe step: verify the reports first, control-room call-back", /Verify the reports first: control-room call-back/.test(t));
  check("B4 Humans decide listed", /Humans decide[\s\S]*field check is needed after the call-back/i.test(t), t.slice(0, 400));
  await step("B4_dhn_summary");
  await closeDrawer();

  // 5. DHN below GUL and MDP; crew recommendation
  const r5 = await ranks();
  check("B5 DHN below MDP and GUL", r5.indexOf("DMA-DHN-003") > r5.indexOf("DMA-MDP-007") && r5.indexOf("DMA-DHN-003") > r5.indexOf("DMA-GUL-014"));
  const q = await queueApi();
  const it = Object.fromEntries(q.items.map((i) => [i.dma_id, i]));
  check("B5 CREW-N1 suggested for MDP and GUL, none for DHN",
    it["DMA-MDP-007"].next_step.crew_recommendation === "CREW-N1" && it["DMA-GUL-014"].next_step.crew_recommendation === "CREW-N1" && !it["DMA-DHN-003"].next_step.crew_recommendation);
  const dhnRow = await page.locator("table.queue tbody tr", { has: page.locator(".dma-id", { hasText: "DMA-DHN-003" }) }).innerText();
  check("B5 DHN row: verify reports, no crew", /Verify reports/i.test(dhnRow) && !/CREW-/.test(dhnRow), dhnRow);
  await step("B5_queue_after_b");

  // 6. Case flow on GUL
  const gulCase = (await caseOf("DMA-GUL-014")).case_id;
  await setRole("coordinator");
  await openCase(gulCase);
  await actBtn("Assign crew").click();
  await waitFor(async () => (await page.inputValue("select[aria-label='Crew']")) === "CREW-N1", "B6 crew pre-selected: CREW-N1 (recommended)");
  check("B6 no override needed (GUL not review required)", (await count("textarea[aria-label='Override reason']")) === 0);
  await submit();
  await notice(/case is now assigned/, "B6 coordinator assigns CREW-N1");
  await setRole("crew_lead");
  await openCase(gulCase);
  await actBtn("Acknowledge").click();
  await submit();
  await notice(/case is now acknowledged/, "B6 crew lead acknowledges");
  await actBtn("Start work").click();
  await submit();
  await notice(/case is now in progress/, "B6 crew lead starts work (in progress)");
  await waitFor(async () => (await count("ol.timeline li")) === 4, "B6 audit timeline: open, assign, acknowledge, start");
  const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 15000 }), page.getByRole("link", { name: "Export audit CSV" }).first().click()]);
  const file = path.join(OUT, dl.suggestedFilename());
  await dl.saveAs(file);
  const lines = fs.readFileSync(file, "utf8").trim().split(/\r?\n/);
  check("B6 Export audit CSV: header + 4 rows for this case", lines.length === 5 && lines.slice(1).every((l) => l.includes(gulCase)), `${lines.length}`);
  await step("B6_case_timeline");
  await setRole("coordinator");

  // 7. Bangla alerts
  for (const [dma, re] of [["DMA-DHN-003", /আস্থা মাঝারি/], ["DMA-GUL-014", /আস্থা/]]) {
    await openDrawer(dma);
    await page.locator(".drawer").getByRole("tab", { name: "বাংলা" }).click();
    await page.waitForTimeout(250);
    const a = await text(".drawer pre.card-text");
    check(`B7 ${dma} Bangla alert shown`, re.test(a) && (a.match(/[ঀ-৿]/g) ?? []).length > 100, a.slice(0, 80));
    await step(`B7_bangla_${dma.slice(4, 7)}`);
    await closeDrawer();
  }

  // 8. Grafana and logs
  await grafana("B8_grafana", "Ingest rows since API start");
  const logs = execSync("docker compose logs api --no-log-prefix --since 10m", { cwd: path.resolve(OUT, "../.."), encoding: "utf8", maxBuffer: 64e6 });
  const ev = logs.split(/\r?\n/).filter((l) => l.includes('"fusion_decision"') && l.includes("DMA-DHN-003") && l.includes('"F2"'));
  check("B8 log: fusion_decision event for DHN with rule F2", ev.length > 0);
}

// ------------------------------------------------------------------------------------------------ Demo C
async function demoC() {
  section(`Demo C: stale pressure feed (run ${run})`);
  await resetUi();
  const conf = async (dma) => (await page.locator("table.queue tbody tr", { has: page.locator(".dma-id", { hasText: dma }) }).locator(".badge").first().innerText()).trim();
  check("C1 baseline confidence: GUL High, MDP Medium", /high/i.test(await conf("DMA-GUL-014")) && /medium/i.test(await conf("DMA-MDP-007")));
  await step("C1_baseline");

  await replayUi("c");
  await tab("Queue");
  await waitFor(async () => /R2 degraded/.test(await text(".health-btn")), "C2 system bar: R2 degraded");
  await waitFor(async () => /Data ingest\s*degraded/.test(await page.locator("#health-panel").textContent()), "C2 status panel: Data ingest degraded");
  check("C2 system bar is amber", (await page.locator(".health-btn").getAttribute("class")).includes("tone-warn"));
  await page.locator(".health-btn").click();
  await step("C2_ingest_degraded");
  await page.keyboard.press("Escape");

  // 3. GUL frozen
  await openDrawer("DMA-GUL-014");
  let t = await drawerText();
  check("C3 GUL: Medium confidence (at most medium)", /Medium confidence/.test(t));
  check("C3 GUL: frozen 14:32Z (20:32 Dhaka), feed delay shown", /stale since 14:32Z \(20:32 Dhaka\); hydraulic inputs frozen, delay 238 min/.test(t), t.slice(0, 400));
  check("C3 GUL: last-known values with their timestamp", /last known values from/i.test(t));
  await step("C3_gul_frozen");
  await closeDrawer();

  // 4. MDP offline
  await openDrawer("DMA-MDP-007");
  t = await drawerText();
  check("C4 MDP: Low confidence + Needs review", /Low confidence/.test(t) && /Needs review/.test(t));
  check("C4 MDP: hydraulic offline since 10:05Z (16:05 Dhaka)", /offline since 10:05Z \(16:05 Dhaka\)/.test(t));
  check("C4 MDP: next step check the feed", /Check pressure feed SNS-MDP-07B/.test(t));
  await step("C4_mdp_offline");
  await closeDrawer();
  const mdpRow = await page.locator("table.queue tbody tr", { has: page.locator(".dma-id", { hasText: "DMA-MDP-007" }) }).innerHTML();
  check("C4 MDP row: hydraulic segment absent from the factor bar", !/seg-hydraulic/.test(mdpRow));

  // 5. DHN unaffected
  await openDrawer("DMA-DHN-003");
  await drawerTab("Context");
  await page.locator(".drawer h3", { hasText: "Pressure feed" }).waitFor();
  t = await drawerText();
  check("C5 DHN: pressure feed live", /Pressure feed[\s\S]*SNS-\S+ live/.test(t), t.slice(0, 300));
  await step("C5_dhn_live");
  await closeDrawer();

  // 6. Assign MDP with an override
  const mdpCase = (await caseOf("DMA-MDP-007")).case_id;
  await setRole("coordinator");
  await openCase(mdpCase);
  await actBtn("Assign crew").click();
  check("C6 override reason required (REVIEW REQUIRED)", (await count("textarea[aria-label='Override reason']")) === 1 && /REVIEW REQUIRED/.test(await text(".action-form")));
  if (!(await page.inputValue("select[aria-label='Crew']"))) await page.selectOption("select[aria-label='Crew']", "CREW-N1");
  await page.fill("textarea[aria-label='Override reason']", "Night flow +56% two nights running; acoustic check while the feed is repaired");
  await submit();
  await page.locator(".modal").waitFor();
  check("C6 dialog: the system will not dispatch automatically", /The system will not dispatch automatically\./.test(await text(".modal")));
  await step("C6_override_dialog");
  await page.getByRole("button", { name: /Assign CREW-N1 anyway/ }).click();
  await notice(/case is now assigned/, "C6 assigned with override");
  await waitFor(async () => (await count("ol.timeline li.override")) === 1, "C6 audit timeline marks the override");
  await step("C6_override_audit");

  // 7. Bangla alert for GUL: আস্থা মাঝারি
  await openDrawer("DMA-GUL-014");
  await page.locator(".drawer").getByRole("tab", { name: "বাংলা" }).click();
  await page.waitForTimeout(250);
  check("C7 GUL Bangla alert: আস্থা মাঝারি", /আস্থা মাঝারি/.test(await text(".drawer pre.card-text")));
  await step("C7_bangla_gul");
  await closeDrawer();

  // 8. Resilience extra
  await tab("Admin");
  await page.selectOption("select[aria-label='Fault hydraulic']", "down");
  await waitFor(async () => (await queueApi()).items.some((i) => i.rules_fired.includes("F7")), "C8 hydraulic switched off -> F7 in the queue");
  await openDrawer("DMA-GUL-014");
  await drawerTab("Evidence");
  check("C8 GUL Evidence: rule F7 listed", /Rules applied[\s\S]*F7/.test(await drawerText()));
  await step("C8_f7_gap");
  await closeDrawer();
  await tab("Admin");
  await page.selectOption("select[aria-label='Fault ranker']", "down");
  await waitFor(async () => (await count(".banner-error", )) > 0 && /Fallback ranker in use/.test(await text("body")), "C8 ranker switched off -> fallback banner");
  await step("C8_fallback_ranker");
  await tab("Admin");
  await page.getByRole("button", { name: "Clear runtime faults" }).click();
  await waitFor(async () => !/Fallback ranker in use/.test(await text("body")) && (await queueApi()).ranker.startsWith("learned"), "C8 both switched back on: learned ranker, banner gone");
  await waitFor(async () => !(await queueApi()).items.some((i) => i.rules_fired.includes("F7")), "C8 F7 gone after the faults are cleared");

  // 9. Load test results + Grafana latency panel
  check("C9 loadtest/RESULTS.md present", fs.existsSync(path.resolve(OUT, "../../loadtest/RESULTS.md")));
  await grafana("C9_grafana_latency", "Latency p50 / p95");
}

// ------------------------------------------------------------------------------------------------ Demo B + C
async function demoBC() {
  section(`Demo B + C together (run ${run})`);
  await resetUi();
  await replayUi("b");
  await replayUi("c");
  await tab("Queue");
  await waitFor(async () => (await queueApi()).items.find((i) => i.dma_id === "DMA-MDP-007")?.rules_fired.includes("F5"), "BC queue recomputed after C");
  const q = Object.fromEntries((await queueApi()).items.map((i) => [i.dma_id, i]));
  check("BC DHN verify-first (F2, review)", q["DMA-DHN-003"].rules_fired.includes("F2") && q["DMA-DHN-003"].review_required && q["DMA-DHN-003"].next_step.action === "verify_reports");
  check("BC GUL frozen (14:32Z)", q["DMA-GUL-014"].factors.some((f) => f.role === "hydraulic" && f.frozen_at === "2025-12-01T14:32:00Z"));
  check("BC MDP offline (hydraulic down, low)", q["DMA-MDP-007"].factors.some((f) => f.role === "hydraulic" && f.status === "down") && q["DMA-MDP-007"].confidence.band === "low");
  const rows = await page.locator("table.queue tbody tr").allInnerTexts();
  const row = (d) => rows.find((r) => r.includes(d)) ?? "";
  check("BC rows on screen: MDP low, GUL medium, DHN verify reports",
    /Low/.test(row("DMA-MDP-007")) && /Medium/.test(row("DMA-GUL-014")) && /Verify reports/i.test(row("DMA-DHN-003")));
  check("BC system bar: degraded", /degraded/i.test(await text(".health-btn")));
  await step("BC_queue");
}

async function grafana(name, panel) {
  const g = await browser.newPage({ viewport: { width: 1366, height: 768 } });
  try {
    await g.goto(`${GRAFANA}/d/nrw-overview?orgId=1&from=now-30m&to=now&refresh=`, { waitUntil: "domcontentloaded", timeout: 30000 });
    await g.getByText(panel, { exact: false }).first().waitFor({ timeout: 30000 });
    await g.waitForTimeout(3000);
    check(`${name.split("_")[0]} Grafana dashboard shows "${panel}"`, true);
    await g.screenshot({ path: path.join(OUT, `demo_${name}${RUNS > 1 ? `_run${run}` : ""}.png`) });
  } catch (e) {
    check(`${name.split("_")[0]} Grafana dashboard shows "${panel}"`, false, String(e).slice(0, 200));
  } finally {
    await g.close();
  }
}

const timings = [];
try {
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector("table.queue tbody tr");
  const demos = [["B", demoB], ["C", demoC], ["BC", demoBC]].filter(([k]) => !ONLY || k === ONLY);
  for (run = 1; run <= RUNS; run++) {
    for (const [k, fn] of demos) {
      const t0 = Date.now();
      await fn();
      timings.push({ demo: k, run, seconds: (Date.now() - t0) / 1000 });
    }
  }
} catch (e) {
  check("no exception", false, e.stack);
} finally {
  section("Reset to baseline at the end");
  await page.goto(BASE, { waitUntil: "networkidle" }).catch(() => {});
  await setRole("coordinator").catch(() => {});
  check("final reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  console.log("\n== Click-path time per demo (no narration; PAUSE adds per-step hold time)");
  for (const t of timings) console.log(`  Demo ${t.demo.padEnd(2)} run ${t.run}: ${t.seconds.toFixed(1)} s`);
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
