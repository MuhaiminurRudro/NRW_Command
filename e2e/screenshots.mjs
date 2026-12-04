// UI screenshot tour at 1366x768 (no assertions): every screen, the health panel, the drawer tabs, the case page,
// the assign dialog, scenarios B+C and two faults. Writes e2e/results/ui_*.png and resets the demo at the end.
// Run from the repo:  cd e2e && npm run shots   (stack up)
import { launch, BASE, api } from "./lib.mjs";
const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });
const shot = (n) => page.screenshot({ path: `results/ui_${n}.png` });
await api(page, "POST", "/api/admin/reset");
await page.goto(BASE, { waitUntil: "networkidle" }); await page.waitForTimeout(800); await shot("01_queue");
await page.click("button.health-btn"); await page.waitForTimeout(300); await shot("02_health");
await page.keyboard.press("Escape");
await page.locator("table.queue tbody tr").nth(1).click(); await page.waitForTimeout(1200); await shot("03_drawer_summary");
await page.getByRole("tab", { name: "Evidence" }).click(); await page.waitForTimeout(600); await shot("04_drawer_evidence");
await page.getByRole("tab", { name: "Context" }).click(); await page.waitForTimeout(400); await shot("05_drawer_context");
await page.goto(`${BASE}/cases`, { waitUntil: "networkidle" }); await shot("06_cases");
await page.goto(`${BASE}/cases/CASE-0002`, { waitUntil: "networkidle" }); await page.waitForTimeout(500); await shot("07_case");
await page.getByRole("button", { name: "Assign crew" }).click(); await page.waitForTimeout(500); await shot("08_case_assign");
await page.goto(`${BASE}/data`, { waitUntil: "networkidle" }); await shot("09_data");
await page.goto(`${BASE}/admin`, { waitUntil: "networkidle" }); await shot("10_admin");
await page.goto(`${BASE}/map`, { waitUntil: "networkidle" }); await page.waitForTimeout(2500); await shot("11_map");
await api(page, "POST", "/api/scenarios/b/replay"); await api(page, "POST", "/api/scenarios/c/replay");
await page.goto(BASE, { waitUntil: "networkidle" }); await page.waitForTimeout(800); await shot("12_queue_bc");
await api(page, "POST", "/api/admin/faults", { body: { faults: ["hydraulic", "ranker"] } });
await page.goto(BASE, { waitUntil: "networkidle" }); await page.waitForTimeout(1500); await shot("13_queue_faults");
await api(page, "POST", "/api/admin/faults", { body: { faults: [] } });
await api(page, "POST", "/api/admin/reset");
console.log(`screenshots in results/ui_*.png; console errors: ${consoleErrors.length}`, consoleErrors);
await browser.close();
