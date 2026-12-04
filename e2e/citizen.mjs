// Citizen complaint form in real Chrome, with two separate users:
//   CITIZEN  on a phone-sized screen at /report (Bangla by default), no login, no operator data.
//   OPERATOR on the console with an area's evidence drawer open; never reloads. The report must show up by itself.
// Also: validation, unknown area placed from a landmark, status lookup through the case workflow, read-only database,
// the per-device limit, keyboard use and layout at 360 px.
// Run from the repo:  cd e2e && npm run citizen   (the stack ends at baseline)
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";
import { ACTORS, BASE, OUT, api, check, section, summary } from "./lib.mjs";

const CHROME = [process.env.CHROME_PATH, "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "C:/Program Files/Google/Chrome/Application/chrome.exe", "/usr/bin/google-chrome"].filter(Boolean).find((p) => fs.existsSync(p));
const browser = await chromium.launch({ executablePath: CHROME, headless: !process.env.HEADED, slowMo: Number(process.env.SLOWMO || 0) });
console.log(`browser: Chrome ${browser.version()}`);
fs.mkdirSync(OUT, { recursive: true });

const citizenCtx = await browser.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true, deviceScaleFactor: 2 });
await citizenCtx.grantPermissions(["clipboard-read", "clipboard-write"], { origin: BASE });
const operatorCtx = await browser.newContext({ viewport: { width: 1366, height: 900 } });
const citizen = await citizenCtx.newPage();
const operator = await operatorCtx.newPage();
const consoleErrors = [];
for (const [who, p] of [["citizen", citizen], ["operator", operator]]) {
  p.on("pageerror", (e) => consoleErrors.push(`${who} pageerror: ${e.message}`));
  // Expected HTTP errors (429, 503, 404) are what this suite provokes on purpose; the browser logs them as
  // "Failed to load resource". Anything else is a real error.
  p.on("console", (m) => {
    if (m.type() !== "error") return;
    if (/Failed to load resource: the server responded with a status of (429|503|404)/.test(m.text())) return;
    consoleErrors.push(`${who} console: ${m.text()}`);
  });
}
let operatorNavigations = 0;
operator.on("framenavigated", (f) => f === operator.mainFrame() && operatorNavigations++);

const shot = (p, name) => p.screenshot({ path: path.join(OUT, `citizen_${name}.png`), fullPage: true });
const waitFor = async (p, fn, label, timeout = 15000) => {
  const t0 = Date.now();
  let v;
  while (Date.now() - t0 < timeout) {
    v = await fn().catch(() => false);
    if (v) {
      check(label, true, `${((Date.now() - t0) / 1000).toFixed(1)} s`);
      return Date.now() - t0;
    }
    await p.waitForTimeout(250);
  }
  check(label, false, `-> last ${JSON.stringify(v)}`);
  return null;
};
const statusText = () => citizen.getByTestId("cz-status").first().innerText();
const refOf = async () => (await citizen.getByTestId("cz-ref").first().innerText()).trim();
const problem = (label) => citizen.locator(".cz-problem", { hasText: label });
const errors = () => citizen.locator(".cz-error").allInnerTexts();
const MOT = "DMA-MOT-012";
const reportsIn = async (dma) => (await api(operator, "GET", `/api/dma/${dma}`)).body.reports;

try {
  section("Setup: reset; the operator opens Motijheel's evidence (Context tab) and does not touch it");
  check("reset", (await api(operator, "POST", "/api/admin/reset")).status === 200);
  const before = (await reportsIn(MOT)).length;
  await operator.goto(`${BASE}/?dma=${MOT}`, { waitUntil: "networkidle" });
  await operator.getByRole("tab", { name: "Context" }).click();
  await operator.locator("ul.reports, .drawer section h3", { hasText: /Citizen reports/ }).first().waitFor();
  const opReports = () => operator.locator(".drawer section", { has: operator.locator("h3", { hasText: "Citizen reports" }) });
  check("operator sees Motijheel's citizen reports count", new RegExp(`Citizen reports \\(${before}\\)`).test(await opReports().innerText()), `${before}`);
  const navsAtStart = operatorNavigations;

  section("1. The public form: Bangla first, no operator console");
  await citizen.goto(`${BASE}/report`, { waitUntil: "networkidle" });
  await citizen.evaluate(() => localStorage.removeItem("nrw.citizen.lang"));
  await citizen.reload({ waitUntil: "networkidle" });
  check("heading in Bangla", (await citizen.locator("h1").innerText()) === "পানির সমস্যা জানান");
  check("page language is bn", (await citizen.evaluate(() => document.documentElement.lang)) === "bn");
  check("browser tab title in Bangla", (await citizen.title()) === "পানির সমস্যা জানান");
  check("no operator tabs or role switcher", (await citizen.getByRole("navigation", { name: "Sections" }).count()) === 0 &&
    (await citizen.getByText("Acting as").count()) === 0);
  const opts = await citizen.locator("#cz-area option").allInnerTexts();
  check("10 area options: prompt, 8 areas in Bangla, not sure", opts.length === 10 && opts.includes("মতিঝিল বাণিজ্যিক এলাকা") &&
    opts.at(-1) === "জানি না / তালিকায় নেই", JSON.stringify(opts));
  check("says no name or phone is needed and it is not an emergency line",
    /নাম বা ফোন নম্বর লাগবে না/.test(await citizen.locator(".cz-intro").innerText()) && /জরুরি সেবার লাইন নয়/.test(await citizen.locator(".cz-intro").innerText()));
  check("asks people not to write personal details", /নাম, ফোন নম্বর বা ঠিকানা লিখবেন না/.test(await citizen.locator("#cz-privacy").innerText()));
  check("no horizontal scroll at 390 px", await citizen.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  await shot(citizen, "1_form_bn");

  section("2. Sending an empty form explains what is missing and sends nothing");
  await citizen.getByRole("button", { name: "রিপোর্ট পাঠান" }).click();
  const e1 = await errors();
  check("two clear errors", e1.length === 2 && /এলাকা বেছে নিন/.test(e1[0]) && /সমস্যার ধরন বেছে নিন/.test(e1[1]), JSON.stringify(e1));
  check("area field marked invalid", (await citizen.locator("#cz-area").getAttribute("aria-invalid")) === "true");
  check("nothing was stored", (await reportsIn(MOT)).length === before);

  section("3. Switch to English (remembered)");
  await citizen.getByRole("button", { name: "English" }).click();
  check("heading in English", (await citizen.locator("h1").innerText()) === "Report a water problem");
  await citizen.reload({ waitUntil: "networkidle" });
  check("English kept after reload", (await citizen.locator("h1").innerText()) === "Report a water problem" &&
    (await citizen.getByRole("button", { name: "English" }).getAttribute("aria-pressed")) === "true");
  check("areas in English", (await citizen.locator("#cz-area option").allInnerTexts()).includes("Motijheel Commercial"));

  section("4. A report from Motijheel");
  await citizen.locator("#cz-area").selectOption(MOT);
  await problem("Low pressure").click();
  check("chosen problem is highlighted", (await citizen.locator(".cz-problem.on").innerText()).includes("Low pressure"));
  await citizen.locator("#cz-details").fill("since last night, the whole building");
  check("character counter", /36\/500/.test(await citizen.locator("#cz-count").innerText()), await citizen.locator("#cz-count").innerText());
  check("preview shows exactly what will be sent", (await citizen.getByTestId("cz-preview").innerText()).includes(
    "Water pressure is very low. Since last night, the whole building"));
  await shot(citizen, "2_filled_en");
  const sentAt = Date.now();
  await citizen.getByRole("button", { name: "Send report" }).click();
  await citizen.getByTestId("cz-status").first().waitFor({ timeout: 30000 });
  const ref1 = await refOf();
  let st = await statusText();
  check("confirmation with a reference number", /Report received/.test(st) && /^RPT-W-[A-HJ-NP-Z2-9]{6}$/.test(ref1), ref1);
  check("area and how it was found", /Motijheel Commercial · chosen from the list/.test(st), st);
  check("problem and receive time (Dhaka)", /Problem\s+Low pressure/.test(st) && /Received\s+2025-12-02 00:30 \(Dhaka time\)/.test(st), st);
  check("honest status: added as evidence, no investigation yet", /Added to the evidence for Motijheel Commercial\. The control room has not opened an investigation/.test(st), st);
  check("honest next steps: not every report leads to a crew visit", /Not every report leads to a crew visit; control room staff decide/.test(st));
  check("URL carries the reference", new URL(citizen.url()).searchParams.get("ref") === ref1);
  await citizen.getByRole("button", { name: "Copy" }).click();
  await waitFor(citizen, async () => (await citizen.getByRole("button", { name: "Copied" }).count()) === 1 &&
    (await citizen.evaluate(() => navigator.clipboard.readText())) === ref1, "copy button copies the reference", 5000);
  await shot(citizen, "3_received_en");

  section("5. The operator's untouched screen shows the report by itself");
  const ms = await waitFor(operator, async () => (await opReports().innerText()).includes(ref1), "report appears in the operator's open drawer", 12000);
  if (ms !== null) console.log(`   latency from click to operator screen: ${((Date.now() - sentAt) / 1000).toFixed(1)} s`);
  const mine = (await opReports().locator("li", { hasText: ref1 }).innerText()).replace(/\s+/g, " ");
  check("marked as a web-form report, with the citizen's own wording", /web form/.test(mine) && /citizen web form/.test(mine) &&
    /Water pressure is very low\. Since last night, the whole building/.test(mine), mine);
  check("intent is the one the citizen chose", /intent low_pressure \(chosen by the citizen\)/.test(mine), mine);
  check("count went up by one", new RegExp(`Citizen reports \\(${before + 1}\\)`).test(await opReports().innerText()));
  check("operator never reloaded", operatorNavigations === navsAtStart, `${operatorNavigations - navsAtStart}`);
  await operator.screenshot({ path: path.join(OUT, "citizen_4_operator_drawer.png") });

  section("6. Not sure of the area: found from a landmark");
  await citizen.getByRole("button", { name: "Send another report" }).click();
  check("form is empty again", (await citizen.locator("#cz-area").inputValue()) === "" && (await citizen.locator(".cz-problem.on").count()) === 0 &&
    new URL(citizen.url()).search === "");
  check("landmark starts optional", /\(optional\)/.test(await citizen.locator("label[for=cz-landmark]").innerText()));
  await citizen.locator("#cz-area").selectOption("unsure");
  check("landmark becomes needed", /\(needed\)/.test(await citizen.locator("label[for=cz-landmark]").innerText()));
  await problem("Leak or burst pipe").click();
  await citizen.getByRole("button", { name: "Send report" }).click();
  check("without a landmark it asks for one", (await errors()).some((t) => /Choose your area, or write a nearby place/.test(t)));
  await citizen.locator("#cz-landmark").fill("Johnson Road bus stop");
  await citizen.getByRole("button", { name: "Send report" }).click();
  await citizen.getByTestId("cz-status").first().waitFor({ timeout: 30000 });
  st = await statusText();
  check("placed in Johnson Road from the landmark", /Johnson Road · found from the place you wrote/.test(st), st);
  const ref2 = await refOf();

  section("7. Status lookup follows the case workflow (Bangla)");
  await citizen.getByRole("button", { name: "Send another report" }).click();
  await citizen.getByRole("button", { name: "বাংলা" }).click();
  await citizen.locator("#cz-area").selectOption("DMA-GUL-014");
  await problem("পানির চাপ কম").click();
  await citizen.getByRole("button", { name: "রিপোর্ট পাঠান" }).click();
  await citizen.getByTestId("cz-status").first().waitFor({ timeout: 30000 });
  const ref3 = await refOf();
  st = await statusText();
  check("Bangla confirmation; GUL already under review", /রিপোর্ট পাওয়া গেছে/.test(st) && /নিয়ন্ত্রণ কক্ষ মোহাম্মদপুর বেড়িবাঁধ-এ একটি সম্ভাব্য সমস্যা পর্যালোচনা করছে/.test(st), st);
  check("Bangla 'what happens next'", /সব রিপোর্টে দল পাঠানো হয় না/.test(st));
  await shot(citizen, "5_received_bn");
  const gulCase = (await api(operator, "GET", "/api/cases")).body.cases.find((c) => c.dma_id === "DMA-GUL-014");
  const assign = await api(operator, "POST", `/api/cases/${gulCase.case_id}/transition`,
    { headers: ACTORS.coordinator, body: { action: "assign", assignee: "CREW-N1", note: "citizen e2e" } });
  check("coordinator assigns a crew to GUL", assign.status === 200, JSON.stringify(assign.body).slice(0, 200));
  await citizen.goto(`${BASE}/report?ref=${ref3.toLowerCase()}`, { waitUntil: "networkidle" });
  const lookup = citizen.getByTestId("cz-status").first();
  await lookup.waitFor();
  st = await lookup.innerText();
  check("opening /report?ref= shows the status (lower-case works)", st.includes(ref3), st);
  check("status now: a crew is assigned, with the change time", /মোহাম্মদপুর বেড়িবাঁধ পরীক্ষা করতে একটি দল নিযুক্ত করা হয়েছে/.test(st) && /শেষ পরিবর্তন/.test(st), st);
  check("stage attribute", (await citizen.getByTestId("cz-stage").getAttribute("data-stage")) === "crew_assigned");
  await shot(citizen, "6_status_bn");
  await citizen.locator("#cz-ref-input").fill("RPT-W-ZZZZZZ");
  await citizen.getByRole("button", { name: "দেখুন" }).click();
  await waitFor(citizen, async () => (await errors()).some((t) => /এই নম্বরে কোনো রিপোর্ট পাওয়া যায়নি/.test(t)), "unknown reference: clear message");
  await citizen.locator("#cz-ref-input").fill(ref1);
  await citizen.getByRole("button", { name: "দেখুন" }).click();
  await waitFor(citizen, async () => (await lookup.innerText()).includes(ref1) && /মতিঝিল বাণিজ্যিক এলাকা/.test(await lookup.innerText()), "lookup of the first report");

  section("8. Keyboard only");
  await citizen.goto(`${BASE}/report`, { waitUntil: "networkidle" });
  await citizen.locator("#cz-area").focus();
  await citizen.keyboard.press("ArrowDown"); // first area
  await citizen.keyboard.press("Tab"); // landmark
  await citizen.keyboard.press("Tab"); // first problem radio
  await citizen.keyboard.press("ArrowRight");
  const kbChoice = await citizen.locator(".cz-problem.on").innerText().catch(() => "");
  check("arrow keys choose a problem type", /পানির চাপ কম/.test(kbChoice), kbChoice);
  check("focus ring is visible on the chosen card", await citizen.evaluate(() => getComputedStyle(document.querySelector(".cz-problem.on")).outlineStyle !== "none"));

  section("9. Database read-only: the form says so and nothing is lost silently");
  check("db fault on", (await api(operator, "POST", "/api/admin/db-fault", { body: { enabled: true } })).status === 200);
  await citizen.locator("#cz-area").selectOption(MOT);
  await problem("পানি নেই").click();
  await citizen.getByRole("button", { name: "রিপোর্ট পাঠান" }).click();
  await waitFor(citizen, async () => (await errors()).some((t) => /এই মুহূর্তে রিপোর্ট সংরক্ষণ করা যাচ্ছে না/.test(t)), "read-only: 'cannot be saved right now'");
  check("the form keeps what was typed", (await citizen.locator("#cz-area").inputValue()) === MOT && (await citizen.locator(".cz-problem.on").count()) === 1);
  await shot(citizen, "7_readonly_bn");
  check("db fault off", (await api(operator, "POST", "/api/admin/db-fault", { body: { enabled: false } })).status === 200);
  await waitFor(citizen, async () => (await api(citizen, "GET", "/api/citizen/areas")).status === 200, "API writable again", 60000);
  await citizen.getByRole("button", { name: "রিপোর্ট পাঠান" }).click();
  await waitFor(citizen, async () => (await citizen.getByTestId("cz-status").count()) > 0 && /রিপোর্ট পাওয়া গেছে/.test(await statusText()),
    "same report goes through after recovery", 30000);

  section("10. Per-device limit (5 in 10 min); the failed try did not count");
  // This device has stored 4 reports (MOT, BRD, GUL, MOT after recovery). One more is allowed, then it stops.
  const fifth = await api(citizen, "POST", "/api/citizen/reports", { body: { area: MOT, problem: "no_water", lang: "en" } });
  check("5th report accepted", fifth.status === 201, `${fifth.status}`);
  await citizen.getByRole("button", { name: "আরেকটি রিপোর্ট পাঠান" }).click();
  await citizen.getByRole("button", { name: "English" }).click();
  await citizen.locator("#cz-area").selectOption(MOT);
  await problem("No water").click();
  await citizen.getByRole("button", { name: "Send report" }).click();
  await waitFor(citizen, async () => (await errors()).some((t) => /Several reports were sent from this device in a short time\. Please try again in about 10 min/.test(t)),
    "6th: polite 'try again in about 10 min'");
  await shot(citizen, "8_limit_en");

  section("11. Layout at 360 px");
  await citizen.setViewportSize({ width: 360, height: 740 });
  await citizen.goto(`${BASE}/report`, { waitUntil: "networkidle" });
  check("no horizontal scroll at 360 px", await citizen.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth));
  const btn = await citizen.getByRole("button", { name: "Send report" }).boundingBox();
  check("send button is full width and at least 48 px tall", btn.width >= 320 && btn.height >= 48, JSON.stringify(btn));
  const cards = await citizen.locator(".cz-problem").evaluateAll((els) => els.map((e) => e.getBoundingClientRect().height));
  check("problem cards are at least 48 px tall (touch)", cards.every((h) => h >= 48), JSON.stringify(cards));
  await shot(citizen, "9_360");

  section("12. Operator side: Data tab links the form and lists the web batches");
  await operator.getByRole("navigation", { name: "Sections" }).getByRole("link", { name: "Data", exact: true }).click();
  const panel = operator.locator(".citizen-panel");
  await panel.waitFor();
  check("panel explains the form and links to /report", /no login, no name or phone number/.test(await panel.innerText()) &&
    (await panel.getByRole("link", { name: /Open the citizen form/ }).getAttribute("href")) === "/report");
  await waitFor(operator, async () => /citizen_reports[\s\S]*citizen_web/.test(await operator.locator("section.panel", { hasText: "Recent ingest batches" }).innerText()),
    "recent batches show citizen_reports from citizen_web");
  const stored = (await reportsIn(MOT)).filter((r) => r.source === "citizen_web");
  check("Motijheel holds this run's 3 web reports, all with the chosen intent", stored.length === 3 &&
    stored.every((r) => r.reported_intent === r.intent), JSON.stringify(stored.map((r) => [r.report_id, r.intent, r.reported_intent])));
  check("no report was marked a copy of another web report", stored.every((r) => r.dedup_of === null));
  check("Johnson Road report stored there", (await reportsIn("DMA-BRD-005")).some((r) => r.report_id === ref2));
} catch (e) {
  check("no exception", false, e.stack);
  await shot(citizen, "error").catch(() => {});
} finally {
  await api(operator, "POST", "/api/admin/db-fault", { body: { enabled: false } }).catch(() => {});
  check("reset to baseline at the end", (await api(operator, "POST", "/api/admin/reset").catch(() => ({ status: 0 }))).status === 200);
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
