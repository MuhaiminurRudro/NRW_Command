// Phase 5 end to end: every case action, refusal, scenario interaction, export download and restart,
// against the live docker stack through the :8080 proxy, with the operator UI open in real Chrome.
// Run from the repo:  cd e2e && npm install && npm run phase5   (the stack must be up; it is reset first and last)
import { ACTORS, API_DIRECT, BASE, api, check, compose, download, launch, parseCsv, section, summary, waitCell,
  waitReady } from "./lib.mjs";

const { coordinator: CO, crew_lead: CL, analyst: AN } = ACTORS;
// The queue's "Next safe step" column (index 4) holds the step, the crew line and the case reference with its status.
// The case owner is not repeated in the queue row; it is on the case page (checked in phase6_ui).
const NEXT = 4, CASE = 4;
const { browser, page, consoleErrors } = await launch();

const cases = async (q = "") => (await api(page, "GET", `/api/cases${q}`)).body;
const caseOf = async (dma) => (await cases(`?dma_id=${dma}`)).cases[0];
const detail = async (id) => (await api(page, "GET", `/api/cases/${id}`)).body;
const act = (id, who, body) => api(page, "POST", `/api/cases/${id}/transition`, { headers: who, body });
const item = async (dma) => (await api(page, "GET", "/api/queue")).body.items.find((i) => i.dma_id === dma);
const auditCount = async () => (await api(page, "GET", "/api/audit/export?format=json")).body.count;

try {
  // ------------------------------------------------------------------ 1. reset: auto-open
  section("1. Reset -> cases auto-opened, unowned, visible in the UI");
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector("table.queue tbody tr");
  let all = await cases();
  const byDma = Object.fromEntries(all.cases.map((c) => [c.dma_id, c]));
  check("4 cases opened (MDP, GUL, JTR, DHN)", all.count === 4 &&
    ["DMA-MDP-007", "DMA-GUL-014", "DMA-JTR-002", "DMA-DHN-003"].every((d) => byDma[d]), JSON.stringify(Object.keys(byDma)));
  check("all new, no owner, no crew", all.cases.every((c) => c.status === "new" && !c.owner && !c.assignee));
  const GUL = byDma["DMA-GUL-014"].case_id, MDP = byDma["DMA-MDP-007"].case_id;
  const JTR = byDma["DMA-JTR-002"].case_id, DHN = byDma["DMA-DHN-003"].case_id;
  const open = (await detail(GUL)).audit[0];
  check("open audited by system:fusion with snapshot + policy", open.actor === "system:fusion" &&
    open.to_status === "new" && open.snapshot_id && open.policy_version === "fusion-1.0.0");
  await waitCell(page, "DMA-GUL-014", CASE, new RegExp(`Suggested crew CREW-N1 ${GUL} ?new$`, "i"), "GUL case cell shows NEW, crew only suggested (unassigned)");
  await waitCell(page, "DMA-UTT-011", CASE, /^(?!.*CASE-)/, "UTT has no case");

  // ------------------------------------------------------------------ 2. refusals change nothing
  section("2. Guards: refusals are rejected and write no audit");
  const before = await auditCount();
  const refusals = [
    ["no actor headers -> 400", await act(GUL, {}, { action: "assign", assignee: "CREW-N1" }), 400],
    ["role 'system' -> 403", await act(GUL, { "X-Actor": "bot", "X-Actor-Role": "system" }, { action: "assign", assignee: "CREW-N1" }), 403],
    ["crew lead cannot assign -> 403", await act(GUL, CL, { action: "assign", assignee: "CREW-N1" }), 403],
    ["coordinator cannot acknowledge -> 403", await act(GUL, CO, { action: "acknowledge" }), 403],
    ["acknowledge a new case -> 409", await act(GUL, CL, { action: "acknowledge" }), 409],
    ["unknown crew -> 422", await act(GUL, CO, { action: "assign", assignee: "CREW-X9" }), 422],
    ["unknown action -> 422", await act(GUL, CO, { action: "teleport" }), 422],
    ["unknown case -> 404", await act("CASE-9999", CO, { action: "assign", assignee: "CREW-N1" }), 404],
    ["extra field rejected -> 422", await act(GUL, CO, { action: "assign", assignee: "CREW-N1", owner: "me" }), 422],
  ];
  for (const [name, r, code] of refusals) check(name, r.status === code, `got ${r.status} ${JSON.stringify(r.body)}`);
  check("no audit rows written by refusals", (await auditCount()) === before);
  check("GUL still new", (await detail(GUL)).status === "new");

  // ------------------------------------------------------------------ 3. GUL: assign -> acknowledge -> start
  section("3. GUL-014: coordinator assigns CREW-N1, crew lead acknowledges and starts (plan done-when)");
  let r = await act(GUL, CO, { action: "assign", assignee: "CREW-N1", note: "Night acoustic survey" });
  check("assign 200", r.status === 200, JSON.stringify(r.body));
  check("owner Coordinator-A, CREW-N1 (crew_lead_night), acoustic survey, no override",
    r.body.owner === "Coordinator-A" && r.body.assignee === "CREW-N1" && r.body.assignee_role === "crew_lead_night" &&
    r.body.next_step === "acoustic_survey" && r.body.audit.at(-1).override === false && r.body.warnings.length === 0);
  await waitCell(page, "DMA-GUL-014", CASE, /Assigned to CREW-N1 CASE-\d+ ?assigned$/i, "GUL case cell -> ASSIGNED to CREW-N1");
  await waitCell(page, "DMA-GUL-014", NEXT, /^Acoustic survey Assigned to CREW-N1/, "GUL next step shows the assigned crew");
  r = await act(GUL, CL, { action: "acknowledge" });
  check("acknowledge 200", r.status === 200 && r.body.status === "acknowledged");
  await waitCell(page, "DMA-GUL-014", CASE, /acknowledged/i, "GUL case cell -> ACKNOWLEDGED");
  check("audit open -> assign -> acknowledge",
    JSON.stringify(r.body.audit.map((a) => a.action)) === JSON.stringify(["open", "assign", "acknowledge"]));
  check("crew lead now allowed: start, escalate", JSON.stringify(r.body.allowed_actions.sort()) === '["escalate","start"]');
  r = await act(GUL, CL, { action: "start" });
  check("start 200 -> in_progress", r.status === 200 && r.body.status === "in_progress");
  await waitCell(page, "DMA-GUL-014", CASE, /in progress/i, "GUL case cell -> IN PROGRESS");

  // ------------------------------------------------------------------ 4. override (Scenario B, DHN)
  section("4. Override: DHN after Scenario B is REVIEW REQUIRED with no crew recommended");
  check("replay B", (await api(page, "POST", "/api/scenarios/b/replay")).status === 200);
  const dhn = await item("DMA-DHN-003");
  check("DHN review_required, verify_reports, no crew recommended",
    dhn.review_required && dhn.next_step.action === "verify_reports" && dhn.next_step.crew_recommendation === null);
  r = await act(DHN, CO, { action: "assign", assignee: "CREW-N1" });
  check("assign without override_reason -> 422 with safe wording", r.status === 422 &&
    r.body.detail.code === "override_reason_required" &&
    /human review required/.test(r.body.detail.message) && /will not dispatch automatically/.test(r.body.detail.message));
  r = await act(DHN, CO, { action: "assign", assignee: "CREW-N1", next_step: "acoustic_survey",
    override_reason: "Councillor confirmed water on road; check before morning" });
  check("assign with override_reason -> 200, override flagged", r.status === 200 && r.body.audit.at(-1).override === true &&
    r.body.audit.at(-1).details.override_reasons.length === 2 && /^Override: /.test(r.body.audit.at(-1).note.split(" | ").pop()));

  // ------------------------------------------------------------------ 5. crew capacity respects commitments
  section("5. Crew capacity: GUL + DHN hold both CREW-N1 slots -> MDP queued");
  let mdp = await item("DMA-MDP-007");
  check("MDP has no crew: capacity full", mdp.next_step.crew_recommendation === null &&
    /capacity full/.test(mdp.next_step.text), mdp.next_step.text);
  await waitCell(page, "DMA-MDP-007", NEXT, /Queued – crew capacity full this shift/, "MDP next step shows 'Queued – crew capacity full'");

  // ------------------------------------------------------------------ 6. escalate (with a CSV-injection note) frees the slot
  section("6. Escalate DHN (note required) -> slot released -> MDP gets CREW-N1 again");
  r = await act(DHN, CL, { action: "escalate" });
  check("escalate without note -> 422", r.status === 422 && r.body.detail.code === "missing_fields");
  const INJECT = '=HYPERLINK("http://example.invalid","click") road blocked';
  r = await act(DHN, CL, { action: "escalate", note: INJECT });
  check("escalate with note -> escalated", r.status === 200 && r.body.status === "escalated");
  await waitCell(page, "DMA-DHN-003", CASE, /escalated/i, "DHN case cell -> ESCALATED");
  mdp = await item("DMA-MDP-007");
  check("MDP recommended CREW-N1 again", mdp.next_step.crew_recommendation === "CREW-N1");
  await waitCell(page, "DMA-MDP-007", NEXT, /Suggested crew CREW-N1/, "MDP next step -> Suggested crew CREW-N1");
  r = await act(DHN, CO, { action: "assign", assignee: "CREW-N1", override_reason: "Re-sent after road cleared" });
  check("coordinator reassigns escalated DHN -> assigned", r.status === 200 && r.body.status === "assigned");

  // ------------------------------------------------------------------ 7. MDP: full lifecycle to closed
  section("7. MDP-007: full lifecycle assign -> ... -> resolve -> close; no reopen");
  r = await act(DHN, CL, { action: "escalate", note: "Handing back; MDP first" }); // free a slot for MDP
  check("DHN escalated again", r.status === 200);
  r = await act(MDP, CO, { action: "assign", assignee: "CREW-N1" });
  check("assign MDP (recommended crew, no review) -> no override", r.status === 200 && r.body.audit.at(-1).override === false,
    JSON.stringify(r.body));
  check("acknowledge", (await act(MDP, CL, { action: "acknowledge" })).status === 200);
  check("start", (await act(MDP, CL, { action: "start" })).status === 200);
  r = await act(MDP, CL, { action: "resolve" });
  check("resolve without code -> 422", r.status === 422);
  r = await act(MDP, CL, { action: "resolve", resolution_code: "fixed" });
  check("resolve with unknown code -> 422", r.status === 422 && r.body.detail.code === "invalid_resolution_code");
  r = await act(MDP, CL, { action: "resolve", resolution_code: "leak_repaired", note: "Service pipe joint" });
  check("resolve -> resolved", r.status === 200 && r.body.status === "resolved");
  check("crew lead cannot close -> 403", (await act(MDP, CL, { action: "close" })).status === 403);
  r = await act(MDP, AN, { action: "close", note: "Night flow back to baseline" });
  check("analyst closes -> closed with closed_at", r.status === 200 && r.body.status === "closed" && r.body.closed_at);
  check("MDP audit has 6 rows in order", JSON.stringify(r.body.audit.map((a) => a.action)) ===
    JSON.stringify(["open", "assign", "acknowledge", "start", "resolve", "close"]));
  await waitCell(page, "DMA-MDP-007", CASE, /closed/i, "MDP case cell -> CLOSED");
  await api(page, "POST", "/api/recompute");
  check("MDP not reopened (priority unchanged, WO-9012 already linked)", (await cases("?dma_id=DMA-MDP-007")).count === 1);

  // ------------------------------------------------------------------ 8. false positive + stats
  section("8. JTR-002: analyst false positive (reason code + note), feedback counted, no reopen");
  check("coordinator cannot mark false positive -> 403",
    (await act(JTR, CO, { action: "false_positive", reason_code: "other", note: "x" })).status === 403);
  check("without note -> 422", (await act(JTR, AN, { action: "false_positive", reason_code: "billing_artifact" })).status === 422);
  check("bad reason code -> 422",
    (await act(JTR, AN, { action: "false_positive", reason_code: "nope", note: "x" })).status === 422);
  r = await act(JTR, AN, { action: "false_positive", reason_code: "billing_artifact", note: "Billing batch, not field loss" });
  check("false positive -> closed, resolution false_positive:billing_artifact",
    r.status === 200 && r.body.status === "closed" && r.body.resolution_code === "false_positive:billing_artifact");
  const stats = (await api(page, "GET", "/api/cases/stats")).body;
  check("stats: billing_artifact = 1", stats.false_positive_reasons.billing_artifact === 1, JSON.stringify(stats));
  await api(page, "POST", "/api/recompute");
  check("JTR not reopened", (await cases("?dma_id=DMA-JTR-002")).count === 1);
  await waitCell(page, "DMA-JTR-002", CASE, /closed/i, "JTR case cell -> CLOSED");

  // ------------------------------------------------------------------ 9. manual open
  section("9. Manual open");
  r = await api(page, "POST", "/api/cases", { headers: AN, body: { dma_id: "DMA-UTT-011", note: "Ward councillor call" } });
  check("analyst opens UTT -> 201 new", r.status === 201 && r.body.status === "new" && r.body.audit[0].actor === "NRW analyst-A");
  check("duplicate -> 409", (await api(page, "POST", "/api/cases", { headers: AN, body: { dma_id: "DMA-UTT-011" } })).status === 409);
  check("crew lead -> 403", (await api(page, "POST", "/api/cases", { headers: CL, body: { dma_id: "DMA-BRD-005" } })).status === 403);
  check("bad dma id -> 422", (await api(page, "POST", "/api/cases", { headers: AN, body: { dma_id: "XYZ" } })).status === 422);
  await waitCell(page, "DMA-UTT-011", CASE, /CASE-\d+ ?new$/i, "UTT case cell -> NEW");

  // ------------------------------------------------------------------ 10. Scenario C then E: WO sync closes GUL
  section("10. Scenario C (monitor) then E (recover): WO-8831 closure closes GUL via system:wo_sync");
  check("replay C", (await api(page, "POST", "/api/scenarios/c/replay")).status === 200);
  check("GUL still in progress under C", (await detail(GUL)).status === "in_progress");
  check("replay E", (await api(page, "POST", "/api/scenarios/e/replay")).status === 200);
  const g = await detail(GUL);
  const last = g.audit.at(-1);
  check("GUL closed, leak_repaired, closed_at 20:15Z, owner + crew kept", g.status === "closed" &&
    g.resolution_code === "leak_repaired" && g.closed_at === "2025-12-01T20:15:00Z" && g.owner === "Coordinator-A" &&
    g.assignee === "CREW-N1", JSON.stringify(g));
  check("audit: system:wo_sync wo_closed in_progress -> closed, source scenario_e", last.actor === "system:wo_sync" &&
    last.action === "wo_closed" && last.from_status === "in_progress" && last.to_status === "closed" &&
    last.details.source === "scenario_e" && last.details.preserved.wo_assignee_role === "crew_lead_night");
  check("GUL not reopened after E", (await cases("?dma_id=DMA-GUL-014")).count === 1);
  await waitCell(page, "DMA-GUL-014", CASE, /CASE-\d+ ?closed$/i, "GUL case cell -> CLOSED");

  // ------------------------------------------------------------------ 10b. a repair that did not hold reopens
  section("10b. Scenario D: new MDP data after its repair still shows the loss -> a new case opens (D28)");
  check("replay D", (await api(page, "POST", "/api/scenarios/d/replay")).status === 200);
  const mdpCases = (await cases("?dma_id=DMA-MDP-007")).cases;
  check("MDP has a new case; the old one stays closed", mdpCases.length === 2 && mdpCases[0].status === "new" &&
    mdpCases[1].case_id === MDP && mdpCases[1].status === "closed", JSON.stringify(mdpCases.map((c) => [c.case_id, c.status])));
  const reopened = (await detail(mdpCases[0].case_id)).audit[0];
  check("reopen reason names the repair and the newer data", reopened.details.reasons.some((x) =>
    x.includes(`reopened after ${MDP} was closed`) && x.includes("after the case was closed (leak_repaired)")),
    JSON.stringify(reopened.details.reasons));
  check("GUL (recovered) and JTR (false positive) not reopened",
    (await cases("?dma_id=DMA-GUL-014")).count === 1 && (await cases("?dma_id=DMA-JTR-002")).count === 1);
  await waitCell(page, "DMA-MDP-007", CASE, new RegExp(`${mdpCases[0].case_id} ?new$`, "i"),
    "MDP case cell -> the new case, NEW");

  // ------------------------------------------------------------------ 11. exports, downloaded by the browser
  section("11. Audit export downloaded in Chrome (CSV and JSON)");
  const csvFile = await download(page, "/api/audit/export?format=csv");
  const jsonFile = await download(page, "/api/audit/export?format=json");
  const rows = parseCsv(csvFile.text);
  const json = JSON.parse(jsonFile.text);
  check("CSV file name", /^nrw_case_audit_\d{8}T\d{6}Z\.csv$/.test(csvFile.name), csvFile.name);
  check("JSON file name", /^nrw_case_audit_\d{8}T\d{6}Z\.json$/.test(jsonFile.name), jsonFile.name);
  // 6 opens (4 auto + UTT manual + MDP reopened) + GUL 4 + DHN 4 + MDP 5 + JTR 1
  check("CSV and JSON hold the same 20 rows", rows.length === json.count && rows.length === 20, `${rows.length} vs ${json.count}`);
  check("CSV columns", Object.keys(rows[0]).join(",") ===
    "id,case_id,dma_id,at,recorded_at,actor,actor_role,action,from_status,to_status,note,override,snapshot_id,policy_version,details");
  const inj = rows.find((x) => x.note.includes("HYPERLINK"));
  check("CSV-injection note neutralised with a leading quote", inj && inj.note.startsWith("'="), inj && inj.note);
  const actions = new Set(rows.map((x) => x.action));
  check("every action appears in the export", ["open", "assign", "acknowledge", "start", "resolve", "close", "escalate",
    "false_positive", "wo_closed"].every((a) => actions.has(a)), [...actions].join(","));
  check("no 'assigned' row without a human actor", rows.filter((x) => x.to_status === "assigned")
    .every((x) => ["coordinator", "crew_lead", "nrw_analyst"].includes(x.actor_role)));
  check("system rows only open or WO sync", rows.filter((x) => x.actor_role === "system")
    .every((x) => ["open", "wo_closed", "wo_update"].includes(x.action)));
  check("GUL rows in order", JSON.stringify(rows.filter((x) => x.case_id === GUL).map((x) => x.action)) ===
    JSON.stringify(["open", "assign", "acknowledge", "start", "wo_closed"]));

  // ------------------------------------------------------------------ 12. metrics
  section("12. Metrics");
  const metrics = await (await page.request.get(`${API_DIRECT}/metrics`)).text();
  const metric = (from, to) => Number((metrics.match(new RegExp(
    `nrw_case_transitions_total\\{from_status="${from}",to_status="${to}"\\} ([0-9.]+)`)) || [])[1] || 0);
  check("transition counters exported", metric("none", "new") >= 5 && metric("new", "assigned") >= 2 &&
    metric("in_progress", "closed") >= 1 && metric("resolved", "closed") >= 1);

  // ------------------------------------------------------------------ 13. restart: persistence, no duplicates
  section("13. API restart: cases and audit persist, startup run opens no duplicates");
  const countBefore = (await cases()).count, auditBefore = await auditCount();
  const errorsBefore = consoleErrors.length;
  compose("restart api");
  const ms = await waitReady(page);
  console.log(`  api ready after ${ms} ms`);
  check("same number of cases after restart", (await cases()).count === countBefore);
  check("audit preserved", (await auditCount()) === auditBefore);
  await waitCell(page, "DMA-GUL-014", CASE, /closed/i, "recovered and still shows GUL CLOSED", 30000);
  // The restart takes the api down on purpose: the UI's polls get 502s from nginx meanwhile. Only those are expected.
  const during = consoleErrors.splice(errorsBefore);
  check(`only expected 502s while the api restarted (${during.length})`,
    during.every((e) => /status of 502/.test(e)), JSON.stringify(during));
  await page.screenshot({ path: "results/phase5_final.png", fullPage: true });

  // ------------------------------------------------------------------ 14. back to baseline
  section("14. Reset back to baseline");
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  all = await cases();
  check("baseline: 4 new cases again", all.count === 4 && all.cases.every((c) => c.status === "new"));
  await waitCell(page, "DMA-GUL-014", CASE, /CASE-\d+ ?new$/i, "back to baseline");
} catch (e) {
  check("script completed without exception", false, e.stack);
} finally {
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
