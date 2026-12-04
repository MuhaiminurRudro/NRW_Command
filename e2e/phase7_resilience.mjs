// Phase 7 end to end: fault modes and circuit breakers (7.1), fallbacks (7.2), structured logs with PII redaction
// (7.3), metrics (7.4), the Grafana dashboard (7.5) and the database read-only mode (7.6), all driven from the
// operator UI in real Chrome against the live docker stack. Run from the repo:  cd e2e && npm run phase7
// (the stack must be up; it is reset first and last; takes about 3 minutes because breakers have real cooldowns).
import { execSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { BASE, OUT, api, check, compose, launch, section, summary, waitReady } from "./lib.mjs";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..");
const GRAFANA = process.env.GRAFANA_URL || "http://localhost:3000";
const PROM = process.env.PROM_URL || "http://localhost:9090";
const PII_CSV = path.join(HERE, "fixtures", "pii_report.csv");
const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });

const shot = (name) => page.screenshot({ path: path.join(OUT, `phase7_${name}.png`) });
const status = async () => (await api(page, "GET", "/api/system/status")).body;
const count = (sel) => page.locator(sel).count();
const text = (sel) => page.locator(sel).first().innerText();
const tab = async (name) => {
  await page.getByRole("navigation", { name: "Sections" }).getByRole("link", { name, exact: true }).click();
  await page.waitForTimeout(200);
};
const waitFor = async (fn, label, timeout = 20000) => {
  const t0 = Date.now();
  let v;
  while (Date.now() - t0 < timeout) {
    try {
      v = await fn();
    } catch (e) {
      v = `error: ${e.message}`;
    }
    if (v === true) return check(label, true) && Date.now() - t0;
    await page.waitForTimeout(400);
  }
  check(label, false, `-> last ${JSON.stringify(v)}`);
  return null;
};
const notice = async (re, label, timeout = 30000) => {
  try {
    await page.locator(".notice-ok, .error-text", { hasText: re }).first().waitFor({ timeout });
    return check(label, true);
  } catch {
    return check(label, false, JSON.stringify(await page.locator(".notice-ok, .error-text").allInnerTexts()));
  }
};
const postDone = (suffix) =>
  page.waitForResponse((r) => r.url().endsWith(suffix) && r.request().method() === "POST", { timeout: 60000 });
// The fault POST returns after its recompute, so the API state is final once the response arrives.
const setMode = async (name, mode) => {
  await Promise.all([postDone("/api/admin/faults"), page.selectOption(`select[aria-label='Fault ${name}']`, mode)]);
};
const recomputeBtn = async () => {
  await Promise.all([postDone("/api/recompute"), page.getByRole("button", { name: "Recompute queue now" }).click()]);
};
const prom = async (q) => {
  const r = await page.request.get(`${PROM}/api/v1/query?query=${encodeURIComponent(q)}`);
  const res = (await r.json()).data.result;
  return res.length ? Number(res[0].value[1]) : null;
};
const logsSince = (since) =>
  execSync(`docker compose logs api --no-log-prefix --since ${since}`, { cwd: REPO, maxBuffer: 64 * 1024 * 1024 }).toString();

const started = new Date().toISOString();
try {
  // ------------------------------------------------------------------ 0. baseline
  section("0. Baseline");
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  const st0 = await status();
  check("breakers for 4 roles + ranker, all closed", ["temporal", "hydraulic", "reports", "impact", "ranker"]
    .every((n) => st0.breakers[n]?.state === "closed"), JSON.stringify(st0.breakers));
  check("db ok, not injected", st0.db.state === "ok" && st0.db.injected === false);
  await page.goto(`${BASE}/admin`, { waitUntil: "networkidle" });
  await page.waitForSelector("table.faults-table select[aria-label='Fault hydraulic']");
  const rows = await page.locator("table.faults-table tbody tr").count();
  check("Admin: 5 components + db", rows === 6, `${rows}`);
  const opts = await page.locator("select[aria-label='Fault hydraulic'] option").allInnerTexts();
  check("modes: healthy, switched off, raises errors, times out",
    JSON.stringify(opts) === JSON.stringify(["healthy", "switched off", "raises errors", "times out"]), JSON.stringify(opts));
  await shot("01_admin_baseline");

  // ------------------------------------------------------------------ 1. done-when: hydraulic off -> one refresh
  section("1. Done-when: hydraulic switched off changes the queue within one refresh, the UI shows the gap");
  await setMode("hydraulic", "down");
  await tab("Queue");
  const ms = await waitFor(async () => (await count("table.queue .seg-down")) === 8 && /R2 unavailable/.test(await text("table.queue")),
    "queue shows 'R2 unavailable' in every row", 10000);
  console.log(`  info  visible ${ms} ms after opening the queue (UI polls every 5 s)`);
  check("R2 pill red", (await count(".roles .pill.role-down")) === 1);
  await shot("02_r2_off");
  await tab("Admin");
  await setMode("hydraulic", "");
  await waitFor(async () => (await count(".roles .pill.role-ok")) === 4, "healthy again: no breaker for a switched-off role");

  // ------------------------------------------------------------------ 2. errors -> breaker opens -> self-recovery
  section("2. hydraulic raises errors: 3 failures open the breaker; clearing the fault recovers by itself");
  await setMode("hydraulic", "error"); // failure 1 (the switch recomputes)
  await recomputeBtn(); // failure 2
  let br = (await status()).breakers.hydraulic;
  check("2 failures, still closed", br.state === "closed" && br.failures === 2, JSON.stringify(br));
  await recomputeBtn(); // failure 3 -> open
  br = (await status()).breakers.hydraulic;
  check("3rd failure opens the breaker", br.state === "open" && br.last_error === "RuntimeError" && br.retry_in_s > 0, JSON.stringify(br));
  await waitFor(async () => /breaker OPEN/.test(await page.locator("table.faults-table tr", { hasText: "hydraulic" }).innerText()),
    "Admin row: breaker OPEN with trial countdown");
  await waitFor(async () => /⚡/.test(await text(".roles")) && (await count(".roles .pill.breaker-pill")) === 1, "R2 pill marked ⚡ (breaker)");
  check("Prometheus: nrw_circuit_open{hydraulic}=1", await waitFor(async () => (await prom('nrw_circuit_open{name="hydraulic"}')) === 1,
    "metric scraped", 15000) !== null);
  await recomputeBtn(); // while open: skipped, not called
  const q = (await api(page, "GET", "/api/queue")).body;
  const note = q.items[0].factors.find((f) => f.role === "hydraulic").note;
  check("while open the role is skipped: note says 'circuit open'", /circuit open after 3 failures/.test(note), note);
  check("F7 applied and every item REVIEW REQUIRED", q.items.every((i) => i.rules_fired.includes("F7") && i.review_required));
  await tab("Queue");
  await page.locator("table.queue tr", { hasText: "DMA-GUL-014" }).click();
  await page.waitForSelector(".drawer");
  await page.getByRole("tab", { name: "Evidence" }).click(); // rules live on the Evidence tab
  await waitFor(async () => /F7/.test(await text(".drawer-body")) && /Role unavailable/.test(await text(".drawer-body")), "drawer explains F7");
  await shot("03_breaker_open");
  await page.keyboard.press("Escape");
  await tab("Admin");
  await setMode("hydraulic", ""); // fault cleared; breaker still open until its cooldown
  check("cleared fault: role still down while the breaker waits", (await status()).roles.hydraulic === "down");
  const t0 = Date.now();
  const recovered = await waitFor(async () => {
    const s = await status();
    return s.breakers.hydraulic.state === "closed" && s.roles.hydraulic === "ok";
  }, "breaker closes by itself after the cooldown (half-open trial, no user action)", 60000);
  console.log(`  info  recovered ${Math.round((Date.now() - t0) / 1000)} s after clearing (cooldown 30 s)`);
  await waitFor(async () => (await count(".roles .pill.role-ok")) === 4 && (await count(".roles .pill.breaker-pill")) === 0, "UI pills green, no ⚡", 15000);
  check("recovered", recovered !== null);

  // ------------------------------------------------------------------ 3. timeouts
  section("3. Timeouts: ranker (2 s) and impact (5 s) 'times out'");
  await setMode("ranker", "slow");
  let s = await status();
  check("ranker timed out -> fallback ranker", s.ranker === "fallback-mcda-1.0" && s.breakers.ranker.last_error === "timeout", JSON.stringify(s.breakers.ranker));
  await waitFor(async () => (await count(".pill.ranker-fallback")) === 1, "UI: 'Fallback ranker — manual review' pill");
  check("fallback banner", /Fallback ranker in use\.\s+The learned ranker is unavailable, so every item needs a manual review/.test(await text("body")));
  check("health indicator leads with the fallback", /Fallback ranker/.test(await text(".health-btn")));
  await setMode("ranker", "");
  await waitFor(async () => (await status()).ranker === "learned-hgb-1.0", "learned ranker back (1 failure < threshold)");
  await setMode("impact", "slow");
  s = await status();
  check("impact timed out after 5 s -> R4 down", s.roles.impact === "down" && s.breakers.impact.last_error === "timeout after 5s", JSON.stringify(s.breakers.impact));
  await setMode("impact", "");
  await waitFor(async () => (await status()).roles.impact === "ok", "impact back");

  // ------------------------------------------------------------------ 4. database read-only (7.6)
  section("4. Database fault: read-only from cache, every change refused, recovery");
  await tab("Cases");
  await page.waitForSelector("table.cases tbody tr");
  const caseId = (await page.locator("table.cases tbody tr a").first().innerText()).trim();
  await page.locator("table.cases a", { hasText: caseId }).click();
  await page.locator(".case-head h2").waitFor();
  await page.goto(`${BASE}/data`, { waitUntil: "networkidle" }); // cache the Data page responses
  await page.waitForSelector("table.scenarios tbody tr");
  await tab("Admin");
  await page.check("input[aria-label='Fault db']");
  await notice(/Database fault ON/, "db fault switched on from the UI");
  await waitFor(async () => (await count(".banner-readonly")) === 1, "read-only banner within one refresh", 12000);
  const banner = await text(".banner-readonly");
  check("banner: cached at HH:MM Dhaka, changes paused", /Read-only — database unavailable\.\s+Showing data cached at .* Dhaka/.test(banner) && /paused/.test(banner), banner);
  check("DB read-only pill in the health panel", /DB read-only/.test(await page.locator("#health-panel").textContent()));
  check("health indicator says Database read-only", /Database read-only/.test(await text(".health-btn")));
  check("Admin: db row says read-only; role switches disabled", /read-only/.test(await page.locator("table.faults-table tr", { hasText: "Database" }).innerText())
    && (await page.locator("select[aria-label='Fault hydraulic']").isDisabled()));
  await shot("04_readonly_admin");
  await tab("Queue");
  await page.waitForSelector("table.queue tbody tr");
  check("queue still shows 8 cached rows", (await count("table.queue tbody tr")) === 8);
  check("no 'API unreachable' banner (API is up, database is not)", !/API unreachable/.test(await text("body")));
  await page.goto(`${BASE}/cases/${caseId}`, { waitUntil: "networkidle" });
  await waitFor(async () => /Read-only: the database is unavailable/.test(await text(".case-detail")) && (await count(".action-buttons button")) === 0,
    "case page: no action buttons, read-only hint");
  await shot("05_readonly_case");
  await tab("Data");
  await page.waitForSelector("table.scenarios tbody tr");
  check("Data page: replay and reset disabled", await page.getByRole("button", { name: "Replay scenario b" }).isDisabled()
    && await page.getByRole("button", { name: "Reset to baseline" }).isDisabled());
  const tr = await api(page, "POST", `/api/cases/${caseId}/transition`, {
    headers: { "X-Actor": "Coordinator-A", "X-Actor-Role": "coordinator" }, body: { action: "assign", assignee: "CREW-N1" } });
  check("API refuses a change: 503 read_only", tr.status === 503 && tr.body.detail.code === "read_only", JSON.stringify(tr));
  await waitFor(async () => (await prom("nrw_db_read_only")) === 1, "Prometheus: nrw_db_read_only=1", 15000);
  await waitFor(async () => (await prom('sum(http_requests_total{route="/api/cases/{case_id}/transition", status="503"})')) >= 1,
    "Prometheus: the refused change is counted under its route (not 'unmatched')", 15000);
  await page.goto(`${GRAFANA}/d/nrw-overview?orgId=1&refresh=5s`, { waitUntil: "networkidle" });
  await waitFor(async () => /READ-ONLY/.test(await page.locator("body").innerText()), "Grafana 'Database' stat shows READ-ONLY", 30000);
  await shot("06_grafana_readonly");
  await page.goto(`${BASE}/admin`, { waitUntil: "networkidle" });
  await page.uncheck("input[aria-label='Fault db']");
  await notice(/Database fault OFF/, "db fault switched off");
  await waitFor(async () => (await count(".banner-readonly")) === 0, "banner gone within one refresh", 12000);
  await page.goto(`${BASE}/cases/${caseId}`, { waitUntil: "networkidle" });
  await waitFor(async () => (await count(".action-buttons button")) >= 1, "case actions back");
  check("the refused change wrote nothing", (await api(page, "GET", `/api/cases/${caseId}`)).body.status === "new");

  // ------------------------------------------------------------------ 5. FAULTS=db at startup: snapshot file
  section("5. FAULTS=db at startup: the queue comes from the snapshot file (memory is empty after a restart)");
  // Recreating the container drops its logs: keep what sections 0-4 produced for the log checks in section 6.
  const logsBeforeRestart = logsSince(started);
  process.env.FAULTS = "db";
  compose("up -d api");
  await waitFor(async () => (await page.request.get(`${BASE}/healthz`)).ok(), "api back up", 120000);
  await waitFor(async () => (await status())?.read_only != null, "status served read-only", 60000);
  const rq = (await api(page, "GET", "/api/queue")).body;
  check("queue served from the snapshot file: 8 items, read_only", rq.items?.length === 8 && !!rq.read_only, JSON.stringify(rq.read_only));
  await page.goto(BASE, { waitUntil: "networkidle" });
  await waitFor(async () => (await count(".banner-readonly")) === 1 && (await count("table.queue tbody tr")) === 8, "UI: read-only banner + queue");
  await shot("07_faults_db_startup");
  delete process.env.FAULTS;
  compose("up -d api");
  await waitReady(page);
  check("api back in normal mode", (await status()).db.state === "ok");

  // ------------------------------------------------------------------ 6. structured logs + redaction
  section("6. Structured logs (7.3): events present, PII redacted");
  await page.goto(`${BASE}/data`, { waitUntil: "networkidle" });
  await page.selectOption("select[aria-label='Upload kind']", "citizen_reports");
  await page.setInputFiles("input[aria-label='Upload file']", PII_CSV);
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await notice(/rows accepted/, "upload a report with a (synthetic) phone number and e-mail");
  check("replay E (work-order sync)", (await api(page, "POST", "/api/scenarios/e/replay")).status === 200);
  const logs = [logsBeforeRestart, logsSince(started)].join(String.fromCharCode(10));
  const lines = logs.split("\n").filter((l) => l.startsWith("{"));
  const events = new Set(lines.map((l) => { try { return JSON.parse(l).event; } catch { return null; } }));
  for (const e of ["ingest_batch", "ingest_reject", "fusion_run", "fusion_decision", "role_down", "ranker_fallback",
    "case_transition", "wo_sync", "circuit_open", "circuit_closed", "db_unavailable", "db_recovered", "http_request"]) {
    check(`log event '${e}'`, events.has(e));
  }
  const bad = lines.filter((l) => { try { JSON.parse(l); return false; } catch { return true; } });
  check("every log line is JSON", bad.length === 0, bad.slice(0, 2).join(" | "));
  check("no phone number in logs", !/01799000111|8801799000111/.test(logs));
  check("no e-mail address in logs", !/pii\.tester@example\.org/.test(logs));
  check("no report text in logs", !/burst pipe in front of house/.test(logs));
  check("no lat/lon with more than 3 decimals", !/"(lat|lon)": -?\d+\.\d{4,}/.test(logs));
  const rb = lines.map((l) => JSON.parse(l)).find((e) => e.event === "ranker_fallback");
  check("ranker_fallback has reason + level", rb && rb.reason && rb.level === "warning", JSON.stringify(rb));

  // ------------------------------------------------------------------ 7. Grafana dashboard (7.5)
  section("7. Grafana dashboard shows live data");
  const dash = await (await page.request.get(`${GRAFANA}/api/dashboards/uid/nrw-overview`)).json();
  const titles = dash.dashboard.panels.map((p) => p.title);
  check("15 panels provisioned", titles.length === 15, JSON.stringify(titles));
  for (const need of ["Request rate by route", "Latency p50 / p95", "Error rate", "Ingest rows", "Role health", "Data age per DMA",
    "REVIEW REQUIRED items", "Case transitions", "Fusion run duration"]) {
    check(`panel: ${need}`, titles.some((t) => t.startsWith(need)));
  }
  // Counters restarted with the api in section 5: make one 4xx so the error-by-status series exists, then give
  // Prometheus (5 s scrape) up to 20 s per query.
  check("a 404 for the error panel", (await api(page, "GET", "/api/cases/CASE-DOES-NOT-EXIST")).status === 404);
  for (const p of dash.dashboard.panels) {
    for (const t of p.targets) {
      let res = [];
      for (let i = 0; i < 20 && res.length === 0; i++) {
        if (i) await page.waitForTimeout(1000);
        const r = await page.request.get(`${PROM}/api/v1/query?query=${encodeURIComponent(t.expr)}`);
        res = (await r.json()).data.result;
      }
      check(`query has data: ${p.title} [${t.refId}]`, res.length > 0, t.expr);
    }
  }
  await page.goto(`${GRAFANA}/d/nrw-overview?orgId=1&refresh=5s`, { waitUntil: "networkidle" });
  await page.waitForTimeout(6000);
  const body = await page.locator("body").innerText();
  check("Grafana home: dashboard title", /NRW Command — platform overview/.test(body));
  const noData = (body.match(/No data/g) || []).length;
  check("no panel says 'No data'", noData === 0, `${noData}`);
  await page.setViewportSize({ width: 1366, height: 1500 });
  await page.waitForTimeout(1500);
  await shot("08_grafana");
  await page.setViewportSize({ width: 1366, height: 768 });
  const home = await page.request.get(`${GRAFANA}/api/dashboards/home`);
  check("Grafana home dashboard = NRW overview", (await home.json()).dashboard?.uid === "nrw-overview");
} catch (e) {
  check("no exception", false, e.stack);
  await shot("error").catch(() => {});
} finally {
  delete process.env.FAULTS;
  try {
    await api(page, "POST", "/api/admin/db-fault", { body: { enabled: false } });
    check("reset at the end", (await api(page, "POST", "/api/admin/reset")).status === 200);
  } catch { /* stack may be restarting */ }
  // Expected console errors: 503s while read-only (uncached GETs), 502 during the api restart, Grafana's own noise.
  const unexpected = consoleErrors.filter((e) => !/503|502|Service Unavailable|Bad Gateway|grafana|localhost:3000/i.test(e));
  consoleErrors.length = 0;
  unexpected.forEach((e) => consoleErrors.push(e));
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
