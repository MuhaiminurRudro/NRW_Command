// Phase 6.4 / F9: a citizen report with no resolvable DMA (synthetic fixture) uploaded through the UI appears
// as a grey marker on the map with a count note. Run from the repo:  cd e2e && npm run phase6-f9  (stack up; resets at the end)
import path from "node:path";
import { BASE, OUT, api, check, launch, section, summary } from "./lib.mjs";
const { browser, page, consoleErrors } = await launch();
await page.setViewportSize({ width: 1366, height: 768 });
try {
  section("F9 unresolved report: upload via UI, marker on the map");
  await page.goto(`${BASE}/data`, { waitUntil: "networkidle" });
  await page.selectOption("select[aria-label='Upload kind']", "citizen_reports");
  await page.setInputFiles("input[aria-label='Upload file']", path.resolve("fixtures/unresolved_report.csv"));
  await page.getByRole("button", { name: "Upload", exact: true }).click();
  await page.locator(".notice-ok", { hasText: /1 of 1 rows accepted/ }).waitFor({ timeout: 30000 });
  check("upload accepted", true);
  const m = (await api(page, "GET", "/api/map")).body;
  check("API: report unresolved", m.unresolved_reports.some((r) => r.report_id === "RPT-E2E-901"), JSON.stringify(m.unresolved_reports));
  await page.goto(`${BASE}/map`, { waitUntil: "networkidle" });
  await page.waitForSelector("path.dma-poly");
  check("map note: 1 report could not be placed", /1 report\(s\) could not be placed/.test(await page.locator("main").innerText()));
  const grey = await page.$$eval(".leaflet-overlay-pane path", (ps) => ps.filter((p) => p.getAttribute("fill") === "#9aa5b1").length);
  check("grey F9 marker drawn", grey === 1, `${grey}`);
  await page.waitForTimeout(800); // let fitBounds settle
  const inView = await page.evaluate(() => {
    const m = document.querySelector(".map").getBoundingClientRect();
    const p = [...document.querySelectorAll(".leaflet-overlay-pane path")].find((x) => x.getAttribute("fill") === "#9aa5b1");
    const r = p.getBoundingClientRect();
    return r.left >= m.left && r.right <= m.right && r.top >= m.top && r.bottom <= m.bottom;
  });
  check("F9 marker inside the visible map area", inView);
  const allDmasInView = await page.evaluate(() => {
    const m = document.querySelector(".map").getBoundingClientRect();
    return [...document.querySelectorAll("path.dma-poly")].every((p) => {
      const r = p.getBoundingClientRect();
      return r.left >= m.left && r.right <= m.right && r.top >= m.top && r.bottom <= m.bottom;
    });
  });
  check("all 8 DMAs still in view", allDmasInView);
  await page.screenshot({ path: path.join(OUT, "phase6_13_map_f9.png") });
} catch (e) { check("no exception", false, e.stack); }
finally {
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);
  const ok = summary(consoleErrors); await browser.close(); process.exit(ok ? 0 : 1);
}
