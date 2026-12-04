// Phase 6.7: admin token in the UI. Restarts the api with a random ADMIN_TOKEN, checks that admin actions are
// refused without it and work after it is entered on the Admin tab, then restarts the api without a token.
// Run from the repo:  cd e2e && npm run phase6-token   (the stack must be up)
import crypto from "node:crypto";
import { BASE, api, check, compose, launch, section, summary, waitReady } from "./lib.mjs";

const TOKEN = crypto.randomBytes(18).toString("base64url"); // generated per run, never stored
const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });
const notice = async (re, label) => {
  try {
    await page.locator(".notice-ok, .error-text", { hasText: re }).first().waitFor({ timeout: 20000 });
    return check(label, true);
  } catch {
    return check(label, false, JSON.stringify(await page.locator(".notice-ok, .error-text").allInnerTexts()));
  }
};

try {
  section("1. api restarted with ADMIN_TOKEN set");
  process.env.ADMIN_TOKEN = TOKEN;
  compose("up -d api");
  await waitReady(page);
  check("status: admin_protected", (await api(page, "GET", "/api/system/status")).body.admin_protected === true);
  check("API: fault switch without token -> 401", (await api(page, "POST", "/api/admin/faults", { body: { faults: [] } })).status === 401);

  section("2. UI without the token: refused with a clear message, nothing changes");
  await page.goto(`${BASE}/admin`, { waitUntil: "networkidle" });
  await page.evaluate(() => sessionStorage.removeItem("nrw.adminToken"));
  await page.reload({ waitUntil: "networkidle" });
  check("Admin page says the token is required", /requires X-Admin-Token/.test(await page.locator("main").innerText()));
  await page.selectOption("select[aria-label='Fault temporal']", "down");
  await notice(/admin token required.*set the admin token below/, "fault switch refused -> message");
  check("switch returns to healthy", (await page.inputValue("select[aria-label='Fault temporal']")) === "");
  check("no fault applied", (await api(page, "GET", "/api/admin/faults")).body.active.length === 0);
  await page.goto(`${BASE}/data`, { waitUntil: "networkidle" });
  await page.getByRole("button", { name: "Reset to baseline" }).click();
  await page.getByRole("button", { name: "Reset everything" }).click();
  await notice(/Reset failed: admin token required/, "reset refused -> message");

  section("3. token entered on the Admin tab: actions work");
  await page.goto(`${BASE}/admin`, { waitUntil: "networkidle" });
  await page.fill("input[aria-label='Admin token']", TOKEN);
  await page.getByRole("button", { name: "Save token" }).click();
  await notice(/Admin token saved for this tab/, "token saved");
  check("token kept in sessionStorage, not localStorage", (await page.evaluate(() => [sessionStorage.getItem("nrw.adminToken"), localStorage.getItem("nrw.adminToken")]))
    .every((v, i) => (i === 0 ? v && v.length > 10 : v === null)));
  await page.selectOption("select[aria-label='Fault temporal']", "down");
  await notice(/Faults now: temporal/, "fault switch with token works");
  await page.getByRole("button", { name: "Clear runtime faults" }).click();
  await notice(/Faults now: none/, "clear with token works");
  await page.getByRole("button", { name: "Recompute queue now" }).click();
  await notice(/Recomputed|already running/, "recompute with token works");
  await page.fill("input[aria-label='Admin token']", "");
  await page.getByRole("button", { name: "Clear token" }).click();
  check("token cleared", (await page.evaluate(() => sessionStorage.getItem("nrw.adminToken"))) === null);
} catch (e) {
  check("no exception", false, e.stack);
} finally {
  section("4. api restarted without a token (demo mode)");
  delete process.env.ADMIN_TOKEN;
  compose("up -d api");
  await waitReady(page);
  check("admin_protected false again", (await api(page, "GET", "/api/system/status")).body.admin_protected === false);
  // A 401 from the refused requests is expected in the console; nothing else is.
  const unexpected = consoleErrors.filter((e) => !/401|Unauthorized|50[24]/.test(e));
  consoleErrors.length = 0;
  unexpected.forEach((e) => consoleErrors.push(e));
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
