// Phase 6 end to end: every operator UI item (plan 6.1-6.8) driven by clicks in real Chrome against the live
// docker stack through the :8080 proxy. API calls are used only to set up and to cross-check what the UI shows.
// Run from the repo:  cd e2e && npm run phase6   (the stack must be up; it is reset first and last)
import path from "node:path";
import { fileURLToPath } from "node:url";
import { BASE, OUT, api, check, compose, launch, parseCsv, section, summary, waitReady } from "./lib.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const INVALID_CSV = path.resolve(HERE, "../Data_Pack/Data_Pack/samples/invalid_ingest.csv");
const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 }); // projector resolution (plan 6, done-when)

const shot = (name) => page.screenshot({ path: path.join(OUT, `phase6_${name}.png`) });
const queueApi = async () => (await api(page, "GET", "/api/queue")).body;
const caseApi = async (id, role) => (await api(page, "GET", `/api/cases/${id}`, { headers: role ? { "X-Actor-Role": role } : {} })).body;
const casesApi = async (q = "") => (await api(page, "GET", `/api/cases${q}`)).body;
const text = (sel) => page.locator(sel).first().innerText();
const count = (sel) => page.locator(sel).count();
const noHScroll = () => page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1);
const notice = async (re, label, timeout = 30000) => {
  try {
    await page.locator(".notice-ok, .error-text", { hasText: re }).first().waitFor({ timeout });
    return check(label, true);
  } catch {
    const seen = await page.locator(".notice-ok, .error-text").allInnerTexts();
    return check(label, false, `-> notices: ${JSON.stringify(seen)}`);
  }
};
const tab = async (name) => {
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name, exact: true }).click();
  await page.waitForTimeout(200);
};
const setRole = async (role) => {
  await page.selectOption(".role-switch select", role);
  await page.waitForTimeout(300);
};
const openCaseInUi = async (caseId) => {
  await tab("Cases");
  await page.locator("table.cases a", { hasText: caseId }).click();
  await page.locator(".case-head h2", { hasText: caseId }).waitFor();
};
const actBtn = (name) => page.locator(".action-buttons").getByRole("button", { name, exact: true });
const buttons = async (scope) =>
  (await page.locator(`${scope} button`).allInnerTexts()).map((t) => t.trim()).filter(Boolean);
const waitFor = async (fn, label, timeout = 20000) => {
  const t0 = Date.now();
  let v;
  while (Date.now() - t0 < timeout) {
    v = await fn();
    if (v) return check(label, true);
    await page.waitForTimeout(400);
  }
  return check(label, false, `-> last ${JSON.stringify(v)}`);
};

try {
  // ------------------------------------------------------------------ 1. shell
  section("1. App shell and system bar (6.1)");
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.evaluate(() => localStorage.setItem("nrw.role", "coordinator"));
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForSelector("table.queue tbody tr");
  const navLinks = await page.getByRole("navigation", { name: "Sections" }).getByRole("link").allInnerTexts();
  check("6 nav tabs", JSON.stringify(navLinks) === JSON.stringify(["Queue", "Map", "Cases", "Data", "Simulator", "Admin"]), JSON.stringify(navLinks));
  const clock = await text(".clock");
  check("top bar clock in Dhaka", /AS OF\s*2025-12-02 00:30 Dhaka/i.test(clock), clock);
  check("one health indicator: 'All systems normal'", /All systems normal/.test(await text(".health-btn")));
  check("details hidden until asked", !(await page.locator("#health-panel").isVisible()));
  await page.locator(".health-btn").click();
  await page.locator("#health-panel").waitFor({ state: "visible" });
  const panel = await text("#health-panel");
  check("status panel: clock in Dhaka and UTC", /Dhaka/.test(panel) && /2025-12-01 18:30Z/.test(panel), panel.slice(0, 120));
  check("status panel: ingest ok", (await text("#health-panel .pill[class*='ingest-']")) === "ok");
  check("4 role pills green", (await count(".roles .pill.role-ok")) === 4);
  check("roles named in plain words with R-codes", /Flow anomalies\s*R1/.test(panel) && /Pressure & work orders\s*R2/.test(panel), panel);
  const versions = await text(".versions");
  check("ranker + policy shown", /learned-hgb-1\.0/.test(versions) && /fusion-1\.0\.0/.test(versions), versions);
  check("no fallback ranker pill", (await count(".pill.ranker-fallback")) === 0);
  await page.keyboard.press("Escape");
  check("Esc closes the status panel", !(await page.locator("#health-panel").isVisible()));
  const roleOpts = await page.locator(".role-switch option").allInnerTexts();
  check("role switcher: 3 roles", roleOpts.length === 3, JSON.stringify(roleOpts));
  check("no horizontal scroll at 1366x768 (queue)", await noHScroll());
  await shot("01_queue");

  // ------------------------------------------------------------------ 2. queue
  section("2. Ranked queue (6.2)");
  const q0 = await queueApi();
  const gul0 = q0.items.find((i) => i.dma_id === "DMA-GUL-014");
  check("8 rows", (await count("table.queue tbody tr")) === 8);
  const heads = await page.locator("table.queue th").allInnerTexts();
  check("5 columns, plain names", JSON.stringify(heads) === JSON.stringify(["Rank", "Area", "What we see", "Confidence", "Next safe step"]), JSON.stringify(heads));
  check("area names shown", (await page.locator("table.queue .dma-name").first().innerText()) === q0.items[0].dma_name);
  const uiOrder = await page.locator("table.queue .dma-id").allInnerTexts();
  check("row order = API rank order", JSON.stringify(uiOrder) === JSON.stringify(q0.items.map((i) => i.dma_id)));
  check("factor bars in every row", (await count("table.queue .factor-bar")) === 8);
  check("confidence badge in every row", (await count("table.queue td .badge[class*='band-']")) === 8);
  check("pattern chips shown", (await count("table.queue .chip")) >= 8);
  check("legend shown", /Flow anomalies/.test(await text(".legend")) && /Citizen reports/.test(await text(".legend")));
  check("healthy baseline: no data warnings in rows", (await count("table.queue .age")) === 0);
  check("summary: act now / need review / data issues", /act now/.test(await text(".summary")) && /need review/.test(await text(".summary")));
  const gulNext = await page.locator("table.queue tr", { hasText: "DMA-GUL-014" }).locator("td").nth(4).innerText();
  check("GUL next step: acoustic survey, suggested crew CREW-N1, case", /Acoustic survey[\s\S]*Suggested crew CREW-N1[\s\S]*CASE-/.test(gulNext), gulNext);

  // ------------------------------------------------------------------ 3. drawer
  section("3. Evidence drawer (6.3)");
  await page.locator("table.queue tr", { hasText: "DMA-GUL-014" }).click();
  await page.waitForSelector(".drawer");
  check("URL carries ?dma=", new URL(page.url()).searchParams.get("dma") === "DMA-GUL-014", page.url());
  check("row highlighted", (await count("table.queue tr.row-selected")) === 1);
  check("drawer title", /Rank #2 · DMA-GUL-014/.test(await text(".drawer-kicker")) && (await text(".drawer-title")) === gul0.dma_name, await text(".drawer-head"));
  check("drawer tabs: Summary, Evidence, Context", JSON.stringify(await page.locator(".drawer-tabs button").allInnerTexts()) === JSON.stringify(["Summary", "Evidence", "Context"]));
  check("summary first: next safe step", /Next safe step[\s\S]*Acoustic survey/.test(await text(".drawer-body")));
  await page.locator(".card-text").filter({ hasText: "Confidence in this assessment is" }).waitFor();
  const en = await text(".card-text");
  check("EN alert in plain language (same facts as Bangla)", /Night flow in .*\(DMA-GUL-014\) is \d+% above normal/.test(en) && /Next safe step:/.test(en), en);
  check("EN alert has no analyst codes", !/PRIORITY CASE|\[ev-|\bF\d+\b|CUSUM|policy|ranker|hgb|_/.test(en), en);
  check("safe wording: no 'confirmed leak' / 'definitely' / 'proven'", !/confirmed leak|definitely|proven|theft/i.test(en));
  await page.getByRole("tab", { name: "বাংলা" }).click();
  const bn = await text(".card-text");
  check("Bangla alert (Bengali script)", /[ঀ-৿]{5,}/.test(bn) && (await count(".card-text.bangla")) === 1, bn.slice(0, 60));
  await page.getByRole("tab", { name: "Banglish" }).click();
  const bl = await text(".card-text");
  check("Banglish alert (Latin script)", /[a-z]{4,}/i.test(bl) && !/[ঀ-৿]/.test(bl) && bl !== en, bl.slice(0, 60));
  check("case line links the case", /^CASE-\d+$/.test(await text(".case-line a")));
  const summaryText = await text(".drawer-body");
  check("humans decide section", gul0.human_decides.length === 0 || /Humans decide/i.test(summaryText));
  check("why it ranks: role contributions", /Why it ranks #2/.test(summaryText) && /Flow anomalies/.test(summaryText) && /Priority score\s*103/.test(summaryText), summaryText.slice(0, 200));
  check("data freshness listed", /Data freshness[\s\S]*pressure[\s\S]*metrics/.test(summaryText));
  await page.getByRole("tab", { name: "Evidence" }).click();
  await page.locator(".spark svg").nth(1).waitFor();
  check("2 sparklines", (await count(".spark svg")) === 2);
  check("baseline band + median drawn", (await count(".spark-band")) === 2 && (await count(".spark-median")) === 2);
  const nfCap = await text(".spark figcaption");
  check("night-flow latest outside band (red)", /Night flow/.test(nfCap) && (await count(".spark-last-out")) >= 1, nfCap);
  const gul = q0.items.find((i) => i.dma_id === "DMA-GUL-014");
  const rules = await page.locator("ul.rules code").allInnerTexts();
  check("rules fired listed with meaning", JSON.stringify(rules) === JSON.stringify(gul.rules_fired) && /Corroboration/.test(await text("ul.rules")), JSON.stringify(rules));
  const evIds = await page.locator("ul.evidence code").allInnerTexts();
  check("evidence IDs = API evidence", JSON.stringify(evIds) === JSON.stringify(gul.evidence.map((e) => e.id)));
  check("evidence has source timestamps", /observed .* Dhaka/.test(await text("ul.evidence")));
  const evidenceText = await text(".drawer-body");
  check("alternatives considered with bars", (await count("ul.alts li")) === gul.alternatives_considered.length && (await count(".alt-bar span")) > 0);
  check("no raw codes in alternatives", !/_/.test(await text("ul.alts")));
  check("caveats section", gul.caveats.length === 0 || /Caveats/.test(evidenceText));
  check("analyst card collapsed by default", (await count("details.analyst-card[open]")) === 0 && (await count("details.analyst-card")) === 1);
  await page.locator("details.analyst-card summary").click();
  const card = await text("details.analyst-card .card-text");
  check("analyst card (§7.6) on demand: case, evidence IDs", /PRIORITY CASE: DMA-GUL-014/.test(card) && /Evidence:/.test(card) && /\[ev-/.test(card), card.slice(0, 80));
  check("analyst card in monospace", /mono|Consolas/i.test(await page.locator("details.analyst-card .card-text").evaluate((e) => getComputedStyle(e).fontFamily)));
  check("safe wording in analyst card", !/confirmed leak|definitely|proven|theft/i.test(card));
  await page.getByRole("tab", { name: "Context" }).click();
  await page.locator(".drawer-body", { hasText: "Work orders" }).waitFor();
  const contextText = await text(".drawer-body");
  check("context: WO-8831, pressure feed, reports", /WO-8831/.test(contextText) && /Pressure feed/.test(contextText) && /Citizen reports/.test(contextText));
  await shot("02_drawer");
  await page.keyboard.press("Escape");
  await page.waitForSelector(".drawer", { state: "detached" });
  check("Esc closes drawer and clears ?dma=", !new URL(page.url()).searchParams.has("dma"));
  await page.goto(`${BASE}/?dma=DMA-DHN-003`, { waitUntil: "networkidle" });
  await page.waitForSelector(".drawer");
  check("deep link /?dma= opens the drawer", /DMA-DHN-003/.test(await text(".drawer-head")));
  await page.locator("button.close").click();
  await page.locator("table.queue tr", { hasText: "DMA-MDP-007" }).click();
  await page.waitForSelector(".drawer");
  await page.goBack();
  await page.waitForSelector(".drawer", { state: "detached" });
  check("browser Back closes the drawer", true);
  await page.goto(`${BASE}/?dma=DMA-NOPE-000`, { waitUntil: "networkidle" });
  await page.waitForSelector(".drawer");
  check("unknown DMA: drawer says not in snapshot", /not in the current queue snapshot/.test(await text(".drawer-body")));
  await page.goto(BASE, { waitUntil: "networkidle" });

  // ------------------------------------------------------------------ 4. cases list + assign by clicks
  section("4. Cases list and coordinator assign (6.5)");
  const base = Object.fromEntries((await casesApi()).cases.map((c) => [c.dma_id, c.case_id]));
  const GUL = base["DMA-GUL-014"], DHN = base["DMA-DHN-003"], JTR = base["DMA-JTR-002"], MDP = base["DMA-MDP-007"];
  await tab("Cases");
  check("URL /cases", new URL(page.url()).pathname === "/cases");
  await page.waitForSelector("table.cases tbody tr");
  check("4 cases listed", (await count("table.cases tbody tr")) === 4);
  check("filter 'new' count 4", /new\s*4/i.test(await page.locator(".filter", { hasText: /^new/i }).innerText()));
  await page.locator(".filter", { hasText: /^assigned/i }).click();
  await page.waitForSelector("p.empty");
  check("filter assigned -> empty state, URL ?status=assigned", new URL(page.url()).searchParams.get("status") === "assigned");
  await page.locator(".filter", { hasText: /^All/ }).click();
  await page.waitForSelector("table.cases tbody tr");
  await shot("03_cases");
  await openCaseInUi(GUL);
  check("URL /cases/:id", new URL(page.url()).pathname === `/cases/${GUL}`);
  check("detail: owner unassigned, DMA rank shown", /unassigned/.test(await text("dl.facts")) && /rank #2/.test(await text("dl.facts")));
  check("stepper: New is the current step", /New/.test(await text(".stepper li.current")) && (await count(".stepper li")) === 6);
  let d = await caseApi(GUL, "coordinator");
  let btns = await buttons(".action-buttons");
  check("coordinator buttons = allowed_actions", btns.length === d.allowed_actions.length && btns.includes("Assign crew"), JSON.stringify(btns));
  await actBtn("Assign crew").click();
  await page.locator("select[aria-label='Crew'] option", { hasText: "CREW-N1" }).first().waitFor({ state: "attached" });
  check("crew defaults to recommendation CREW-N1", (await page.inputValue("select[aria-label='Crew']")) === "CREW-N1");
  check("next step defaults to acoustic survey", (await page.inputValue("select[aria-label='Next step']")) === "acoustic_survey");
  check("no override field for the recommended crew", (await count("textarea[aria-label='Override reason']")) === 0);
  await page.selectOption("select[aria-label='Crew']", "CREW-D1");
  check("off-recommendation crew -> override reason required", (await count("textarea[aria-label='Override reason']")) === 1);
  check("off-shift warning shown", /CREW-D1 is off_shift now/.test(await text(".action-form")));
  check("submit disabled without a reason", await page.locator(".action-form button[type=submit]").isDisabled());
  await page.selectOption("select[aria-label='Crew']", "CREW-N1");
  await page.fill("textarea[aria-label='Note']", "Night acoustic survey from the UI");
  await page.locator(".action-form button[type=submit]").click();
  await notice(/Assign crew: case is now assigned/, "assign via UI -> notice");
  d = await caseApi(GUL);
  check("API: assigned, owner Coordinator-A, CREW-N1, no override", d.status === "assigned" && d.owner === "Coordinator-A" && d.assignee === "CREW-N1" && d.audit.at(-1).override === false);
  await waitFor(async () => /Assign crew/.test(await text("ol.timeline")) && /Night acoustic survey from the UI/.test(await text("ol.timeline")), "timeline shows the assign with note");
  await waitFor(async () => /assigned/i.test(await text(".case-head h2")), "status chip -> assigned");
  await waitFor(async () => /Assigned/.test(await text(".stepper li.current")) && (await count(".stepper li.done")) === 1, "stepper moves to Assigned");

  // ------------------------------------------------------------------ 5. crew lead lifecycle by clicks
  section("5. Role switch: crew lead acknowledges, starts, resolves; coordinator closes");
  await setRole("crew_lead");
  await page.locator(".action-buttons button", { hasText: "Acknowledge" }).waitFor();
  btns = await buttons(".action-buttons");
  check("crew lead buttons: Acknowledge, Escalate", JSON.stringify(btns.sort()) === JSON.stringify(["Acknowledge", "Escalate"]), JSON.stringify(btns));
  await actBtn("Acknowledge").click();
  await page.locator(".action-form button[type=submit]").click();
  await notice(/case is now acknowledged/, "acknowledge via UI");
  check("audit actor = Crew lead N1", (await caseApi(GUL)).audit.at(-1).actor === "Crew lead N1");
  await actBtn("Start work").click();
  await page.locator(".action-form button[type=submit]").click();
  await notice(/case is now in progress/, "start via UI");
  await actBtn("Escalate").click();
  check("escalate: note required (submit disabled)", await page.locator(".action-form button[type=submit]").isDisabled());
  await actBtn("Escalate").click(); // toggle the form closed
  await actBtn("Resolve").click();
  const resCodes = await page.locator("select[aria-label='Resolution code'] option").allInnerTexts();
  check("resolution codes listed", resCodes.includes("leak_repaired") && resCodes.length === 6, JSON.stringify(resCodes));
  await page.selectOption("select[aria-label='Resolution code']", "leak_repaired");
  await page.fill("textarea[aria-label='Note']", "Service pipe joint repaired");
  await page.locator(".action-form button[type=submit]").click();
  await notice(/case is now resolved/, "resolve via UI");
  check("API: resolved leak_repaired", (await caseApi(GUL)).resolution_code === "leak_repaired");
  await setRole("coordinator");
  await page.locator(".action-buttons button", { hasText: "Close (verified)" }).waitFor();
  await actBtn("Close (verified)").click();
  await page.locator(".action-form button[type=submit]").click();
  await notice(/case is now closed/, "close via UI");
  // The notice comes from the POST response; the case view updates on its refetch a moment later.
  await waitFor(async () => /No actions for your role/.test(await text(".case-detail")) || (await count(".action-buttons button")) === 0,
    "closed case: no buttons for coordinator", 10000);
  await waitFor(async () => (await count(".stepper li.done")) === 6, "stepper: all 6 steps done after close");
  const tl = await page.locator("ol.timeline li").count();
  check("timeline: open, assign, acknowledge, start, resolve, close", tl === 6, `got ${tl}`);
  await shot("04_case_detail");

  // ------------------------------------------------------------------ 6. scenario B via Data page, override dialog
  section("6. Data page: replay B by click; DHN REVIEW REQUIRED -> confirmation dialog (6.6, 6.8)");
  await tab("Data");
  await page.waitForSelector("table.scenarios tbody tr");
  check("scenarios A-E + holdout listed", (await count("table.scenarios tbody tr")) === 6);
  await page.getByRole("button", { name: "Replay scenario b" }).click();
  await notice(/Scenario B replayed: \d+ rows accepted/, "replay B via UI -> notice");
  await waitFor(async () => /applied/i.test(await page.locator("table.scenarios tr", { hasText: "Many duplicate reports" }).innerText()), "B row shows applied");
  const dhn = (await queueApi()).items.find((i) => i.dma_id === "DMA-DHN-003");
  check("DHN review_required, no crew recommended", dhn.review_required && !dhn.next_step.crew_recommendation);
  await openCaseInUi(DHN);
  await actBtn("Assign crew").click();
  check("no recommendation -> crew starts empty", (await page.inputValue("select[aria-label='Crew']")) === "");
  check("REVIEW REQUIRED -> override reason field shown", /REVIEW REQUIRED/.test(await text(".action-form")) && (await count("textarea[aria-label='Override reason']")) === 1);
  await page.selectOption("select[aria-label='Crew']", "CREW-N1");
  check("submit disabled until override reason", await page.locator(".action-form button[type=submit]").isDisabled());
  await page.fill("textarea[aria-label='Override reason']", "Field check of the report cluster before morning");
  await page.locator(".action-form button[type=submit]").click();
  await page.waitForSelector(".modal");
  const modal = await text(".modal");
  check("dialog text (6.8)", /Low confidence — human review required\. The system will not dispatch automatically\./.test(modal), modal);
  await shot("05_override_dialog");
  await page.getByRole("button", { name: "Cancel" }).click();
  await page.waitForSelector(".modal", { state: "detached" });
  check("Cancel -> nothing written", (await caseApi(DHN)).status === "new");
  await page.locator(".action-form button[type=submit]").click();
  await page.waitForSelector(".modal");
  await page.keyboard.press("Escape");
  await page.waitForSelector(".modal", { state: "detached" });
  check("Esc cancels the dialog too", (await caseApi(DHN)).status === "new");
  await page.locator(".action-form button[type=submit]").click();
  await page.getByRole("button", { name: /Assign CREW-N1 anyway/ }).click();
  await notice(/case is now assigned/, "confirmed override assign -> notice");
  d = await caseApi(DHN);
  check("API: override=true with reason in note", d.audit.at(-1).override === true && /Override: Field check/.test(d.audit.at(-1).note));
  await waitFor(async () => (await count("ol.timeline li.override")) === 1, "timeline marks the override");
  await setRole("crew_lead");
  await actBtn("Escalate").click();
  await page.fill("textarea[aria-label='Note']", "Reports conflict with stable metrics; need analyst");
  await page.locator(".action-form button[type=submit]").click();
  await notice(/case is now escalated/, "crew lead escalates DHN with a note");
  await setRole("coordinator");

  // ------------------------------------------------------------------ 7. analyst false positive
  section("7. Analyst marks JTR false positive (reason + required note)");
  await setRole("nrw_analyst");
  await openCaseInUi(JTR);
  await actBtn("Mark false positive").click();
  const fpReasons = await page.locator("select[aria-label='Reason code'] option").allInnerTexts();
  check("5 reason codes", fpReasons.length === 5, JSON.stringify(fpReasons));
  check("note required", await page.locator(".action-form button[type=submit]").isDisabled());
  await page.selectOption("select[aria-label='Reason code']", "billing_artifact");
  await page.fill("textarea[aria-label='Note']", "Billing-cycle effect, metrics normal");
  await page.locator(".action-form button[type=submit]").click();
  await notice(/case is now closed/, "false positive via UI");
  await tab("Cases");
  await waitFor(async () => /billing_artifact 1/.test(await text("main")), "list shows FP feedback billing_artifact 1");
  await setRole("coordinator");

  // ------------------------------------------------------------------ 8. exports by click
  section("8. Audit export buttons (CSV, JSON, per case)");
  const total = (await api(page, "GET", "/api/audit/export?format=json")).body.count;
  const clickDownload = async (name) => {
    const [dl] = await Promise.all([page.waitForEvent("download", { timeout: 15000 }), page.getByRole("link", { name }).first().click()]);
    const file = path.join(OUT, dl.suggestedFilename());
    await dl.saveAs(file);
    return { name: dl.suggestedFilename(), text: (await import("node:fs")).readFileSync(file, "utf8") };
  };
  let f = await clickDownload("Export audit CSV");
  let rows = parseCsv(f.text);
  check("CSV download: all rows", /\.csv$/.test(f.name) && rows.length === total, `${f.name} ${rows.length}/${total}`);
  f = await clickDownload("Export audit JSON");
  check("JSON download: all rows", JSON.parse(f.text).count === total);
  await openCaseInUi(GUL);
  f = await clickDownload("Export audit CSV");
  rows = parseCsv(f.text);
  check("per-case CSV: 6 rows, one case", rows.length === 6 && rows.every((r) => r.case_id === GUL), `${rows.length}`);

  // ------------------------------------------------------------------ 9. scenario C + upload + rejections
  section("9. Scenario C, file upload with rejections (6.6) and stale styling (6.8)");
  await tab("Data");
  await page.getByRole("button", { name: "Replay scenario c" }).click();
  await notice(/Scenario C replayed/, "replay C via UI");
  check("upload disabled until kind + file", await page.getByRole("button", { name: "Upload", exact: true }).isDisabled());
  await page.selectOption("select[aria-label='Upload kind']", "dma_metrics");
  await page.setInputFiles("input[aria-label='Upload file']", INVALID_CSV);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await notice(/0 of 6 rows accepted, 6 rejected/, "invalid_ingest.csv: 6 rejected, notice shown");
  await waitFor(async () => /invalid_ingest\.csv/.test(await page.locator("table.grid").nth(1).locator("tbody tr").first().innerText()), "batches table: upload on top");
  await waitFor(async () => (await page.locator("table.rejections tbody tr", { hasText: "invalid_ingest.csv" }).count()) === 6, "rejections table: 6 rows with reasons");
  const rejText = await text("table.rejections");
  check("rejection reasons readable", /timestamp|negative|unknown|range|invalid/i.test(rejText), rejText.slice(0, 200));
  check("file input cleared after upload", (await page.inputValue("input[aria-label='Upload file']")) === "");
  await shot("06_data");
  await tab("Queue");
  await page.waitForSelector("table.queue tbody tr");
  const degradedRows = page.locator("table.queue tr.row-degraded");
  const nDeg = await degradedRows.count();
  check("scenario C: some rows hatched (stale)", nDeg >= 1, `${nDeg}`);
  let highOnStale = 0;
  for (let i = 0; i < nDeg; i++) highOnStale += await degradedRows.nth(i).locator(".badge.band-high").count();
  check("never HIGH on a stale row", highOnStale === 0, `${highOnStale}`);
  check("stale pressure age shown", (await count("table.queue .age-warn, table.queue .age-bad")) >= 1 && /pressure (stale|offline)/.test(await text("table.queue")));
  check("summary counts data issues", /[1-9]\d*\s*with data issues/.test(await text(".summary")), await text(".summary"));
  check("health indicator shows the degraded role", /R2 degraded/.test(await text(".health-btn")), await text(".health-btn"));
  await shot("07_queue_stale");

  // ------------------------------------------------------------------ 10. admin faults
  section("10. Admin: role and ranker faults by click (6.7)");
  await tab("Admin");
  await page.waitForSelector("select[aria-label='Fault hydraulic']");
  check("db switch present (plan 7.6)", (await count("input[aria-label='Fault db']")) === 1);
  await page.selectOption("select[aria-label='Fault hydraulic']", "down");
  await notice(/Faults now: hydraulic/, "hydraulic down -> notice");
  await waitFor(async () => (await count(".roles .pill.role-down")) === 1, "R2 pill turns red");
  await tab("Queue");
  await waitFor(async () => (await count("table.queue .seg-down")) === 8, "every factor bar has no R2 segment");
  await waitFor(async () => (await page.locator("table.queue .age-bad", { hasText: /R2 unavailable|pressure offline/ }).count()) === 8, "every row: 'R2 unavailable' (or pressure offline) under Confidence");
  check("health indicator: R2 unavailable", /R2 unavailable/.test(await text(".health-btn")), await text(".health-btn"));
  check("F7 in API rules", (await queueApi()).items.every((i) => i.rules_fired.includes("F7")));
  await shot("08_r2_down");
  await tab("Admin");
  await page.selectOption("select[aria-label='Fault ranker']", "down");
  await notice(/Faults now: hydraulic, ranker|Faults now: ranker, hydraulic/, "ranker down -> notice");
  await waitFor(async () => (await count(".pill.ranker-fallback")) === 1, "ranker pill: Fallback ranker — manual review");
  check("fallback banner", /Fallback ranker in use/.test(await text("body")));
  check("health indicator leads with the fallback ranker", /Fallback ranker — manual review/.test(await text(".health-btn")));
  await tab("Queue");
  await waitFor(async () => (await count("table.queue .badge.review")) === 8, "every row REVIEW REQUIRED");
  check("no HIGH under fallback", !(await page.locator("table.queue td .badge[class*='band-high']").count()));
  await shot("09_fallback");
  await tab("Admin");
  await page.getByRole("button", { name: "Clear runtime faults" }).click();
  await notice(/Faults now: none/, "clear faults");
  await waitFor(async () => (await count(".roles .pill.role-down")) === 0 && (await count(".pill.ranker-fallback")) === 0 && (await count(".roles .pill.role-ok")) >= 3, "pills back: no role down, no fallback (R2 may stay degraded under scenario C)");
  await page.getByRole("button", { name: "Recompute queue now" }).click();
  await notice(/Recomputed: snapshot \d+ with learned-hgb-1\.0|already running/, "manual recompute");
  check("admin token field is a password input", (await page.getAttribute("input[aria-label='Admin token']", "type")) === "password");
  check("versions panel shows scenarios B, C", /B, C|C, B/.test(await text("main")));
  await shot("10_admin");

  // ------------------------------------------------------------------ 11. map
  section("11. Map (6.4)");
  await tab("Map");
  await page.waitForSelector(".leaflet-container path.dma-poly");
  const m = (await api(page, "GET", "/api/map")).body;
  check("8 DMA polygons", (await count("path.dma-poly")) === 8);
  const dashed = await page.$$eval("path.dma-poly", (ps) => ps.filter((p) => p.getAttribute("stroke-dasharray")).length);
  check("approximate polygons dashed", dashed === m.dmas.filter((x) => x.approximate).length && dashed === 6, `${dashed}`);
  check("legend explains dashes", /approximate boundary \(6 of 8\)/.test(await text(".map-legend")));
  const fills = await page.$$eval("path.dma-poly", (ps) => new Set(ps.map((p) => p.getAttribute("fill"))).size);
  check("polygons coloured by priority (>1 colour)", fills > 1, `${fills}`);
  const circles = await page.$$eval(".leaflet-overlay-pane path", (ps) => ps.length);
  check("site circles + clusters drawn", circles >= 8 + m.sites.length, `${circles}`);
  check("report cluster markers", (await count("path.cluster-marker")) === m.clusters.filter((c) => c.lat != null).length && m.clusters.length >= 1);
  await page.waitForTimeout(1500);
  const tilesOk = (await count(".leaflet-tile-loaded")) > 0;
  console.log(`  info  basemap tiles loaded: ${tilesOk} (internet)`);
  await shot("11_map");
  await page.locator("path.dma-DMA-GUL-014").click({ force: true });
  await page.waitForSelector(".drawer");
  check("click polygon -> drawer for that DMA", /DMA-GUL-014/.test(await text(".drawer-head")) && new URL(page.url()).pathname === "/map");
  await page.keyboard.press("Escape");
  await page.uncheck("text=critical sites");
  check("toggle hides site circles", (await page.$$eval(".leaflet-overlay-pane path", (ps) => ps.length)) === circles - m.sites.length);
  // Offline basemap: block tile requests, the polygons must still render with a note.
  await page.route(/tile\.openstreetmap\.org/, (r) => r.abort());
  const before = consoleErrors.length;
  await page.reload({ waitUntil: "networkidle" });
  await page.waitForSelector("path.dma-poly");
  await page.locator(".map-note").waitFor({ timeout: 10000 }).catch(() => {});
  check("tiles blocked -> note shown", /Basemap tiles could not be loaded/.test(await text("main")));
  check("tiles blocked -> 8 polygons still drawn", (await count("path.dma-poly")) === 8);
  await shot("12_map_offline");
  consoleErrors.splice(before).forEach((e) => check(`only tile errors while offline: ${e.slice(0, 80)}`, /ERR_FAILED|tile|Failed to load resource/.test(e)));
  await page.unroute(/tile\.openstreetmap\.org/);

  // ------------------------------------------------------------------ 12. 1366x768 on every page
  section("12. 1366x768: no horizontal scroll on any page");
  for (const [name, url] of [["queue", "/"], ["map", "/map"], ["cases", "/cases"], ["case", `/cases/${DHN}`], ["data", "/data"], ["admin", "/admin"], ["drawer", "/?dma=DMA-GUL-014"]]) {
    await page.goto(BASE + url, { waitUntil: "networkidle" });
    await page.waitForTimeout(400);
    check(`${name}: fits 1366 wide`, await noHScroll());
  }

  // ------------------------------------------------------------------ 13. API down while on the Cases page
  section("13. API outage on the Cases page");
  await page.goto(`${BASE}/cases`, { waitUntil: "networkidle" });
  const pre = consoleErrors.length;
  compose("stop api");
  await page.locator(".banner-error", { hasText: "API unreachable" }).waitFor({ timeout: 20000 });
  check("banner while API is down", true);
  check("role pills grey", (await count(".roles .pill.role-not_loaded")) === 4);
  check("health indicator: Server unreachable", /Server unreachable/.test(await text(".health-btn")));
  compose("start api");
  await waitReady(page);
  await page.locator(".banner-error", { hasText: "API unreachable" }).waitFor({ state: "detached", timeout: 20000 });
  check("banner clears after restart", true);
  consoleErrors.splice(pre).forEach((e) => check(`outage console error is a 502/504: ${e.slice(0, 80)}`, /50[24]|Failed to load resource/.test(e)));

  // ------------------------------------------------------------------ 14. reset via UI
  section("14. Reset to baseline by click (confirm dialog)");
  await page.goto(`${BASE}/data`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Reset to baseline" }).click();
  await page.waitForSelector(".modal");
  await page.getByRole("button", { name: "Cancel" }).click();
  check("cancel keeps scenarios", (await api(page, "GET", "/api/system/status")).body.scenarios_applied.length === 2);
  await page.getByRole("button", { name: "Reset to baseline" }).click();
  await page.getByRole("button", { name: "Reset everything" }).click();
  await notice(/Reset to baseline/, "reset via UI", 120000);
  const st = (await api(page, "GET", "/api/system/status")).body;
  check("baseline: no scenarios, no faults, 4 new cases", st.scenarios_applied.length === 0 && st.faults.length === 0 && (await casesApi()).cases.length === 4);
  await waitFor(async () => (await page.locator("table.scenarios tr.applied").count()) === 0, "UI: no scenario applied");
  void MDP;
} catch (e) {
  check("no exception", false, e.stack);
  await shot("error").catch(() => {});
} finally {
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
