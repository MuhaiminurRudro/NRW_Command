// Operator UI at four screen sizes, and a keyboard-only pass (no mouse) through the main paths.
// Run from the repo:  cd e2e && npm run ui-a11y   (stack up; resets at the start and the end)
import path from "node:path";
import { BASE, OUT, api, check, launch, section, summary } from "./lib.mjs";

const { browser, page, consoleErrors } = await launch();
const VIEWPORTS = [
  [1024, 768],
  [1280, 720],
  [1366, 768],
  [1920, 1080],
];

/** Is the focused element showing a visible outline (our :focus-visible ring)? */
const focusInfo = () =>
  page.evaluate(() => {
    const el = document.activeElement;
    if (!el || el === document.body) return { tag: "body", cls: "", text: "", ring: false };
    const cs = getComputedStyle(el);
    return {
      tag: el.tagName.toLowerCase(),
      cls: String(el.className || ""),
      text: (el.getAttribute("aria-label") || el.innerText || "").replace(/\s+/g, " ").slice(0, 60),
      ring: cs.outlineStyle !== "none" && parseFloat(cs.outlineWidth) >= 1,
    };
  });

/** Press Tab until `pred(focus)` holds; returns the focus info or null after `max` presses. */
async function tabTo(pred, max = 40) {
  for (let i = 0; i < max; i++) {
    await page.keyboard.press("Tab");
    const f = await focusInfo();
    if (pred(f)) return f;
  }
  return null;
}

try {
  check("reset", (await api(page, "POST", "/api/admin/reset")).status === 200);

  // ------------------------------------------------------------------ 1. screen sizes
  for (const [w, h] of VIEWPORTS) {
    section(`1. ${w}×${h}`);
    await page.setViewportSize({ width: w, height: h });
    await page.goto(BASE, { waitUntil: "networkidle" });
    await page.waitForSelector("table.queue tbody tr");
    const m = await page.evaluate(() => {
      const r = (s) => document.querySelector(s)?.getBoundingClientRect();
      const panel = document.querySelector("table.queue").parentElement;
      return {
        pageScroll: document.documentElement.scrollWidth - window.innerWidth,
        tableOverflow: document.querySelector("table.queue").scrollWidth - panel.clientWidth,
        health: r(".health-btn"),
        role: r(".role-switch select"),
        tabs: r(".tabs"),
        topbarH: r(".topbar").height,
        rows: document.querySelectorAll("table.queue tbody tr").length,
      };
    });
    check("no sideways page scroll", m.pageScroll <= 0, `${m.pageScroll}px`);
    check("queue table fits its panel", m.tableOverflow <= 1, `${m.tableOverflow}px`);
    check("8 rows", m.rows === 8);
    check("health button and role switch inside the window", m.health.right <= w && m.role.right <= w && m.health.left > m.tabs.right - 1,
      JSON.stringify({ health: [m.health.left, m.health.right], role: m.role.right, tabsRight: m.tabs.right }));
    check("top bar stays one row (≤ 64 px)", m.topbarH <= 64, `${m.topbarH}px`);
    await page.locator("table.queue tbody tr").nth(1).click();
    await page.waitForSelector(".drawer .drawer-title");
    const d = await page.locator(".drawer").boundingBox();
    check("drawer inside the window", d.x >= 0 && d.x + d.width <= w + 0.5 && d.width >= 320, JSON.stringify(d));
    await page.screenshot({ path: path.join(OUT, `ui_vp_${w}x${h}.png`) });
    await page.keyboard.press("Escape");
    await page.goto(`${BASE}/cases/CASE-0002`, { waitUntil: "networkidle" });
    await page.waitForSelector(".case-head h2");
    const cs = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    check("case page: no sideways scroll", cs <= 0, `${cs}px`);
    await page.goto(`${BASE}/map`, { waitUntil: "networkidle" });
    await page.waitForSelector("path.dma-poly");
    const lg = await page.evaluate(() => {
      const a = document.querySelector(".map-legend").getBoundingClientRect();
      const b = document.querySelector(".map-wrap").getBoundingClientRect();
      return a.left >= b.left && a.right <= b.right && a.bottom <= b.bottom + 0.5;
    });
    check("map legend inside the map", lg);
  }

  // ------------------------------------------------------------------ 2. keyboard only
  section("2. Keyboard only (1366×768)");
  await page.setViewportSize({ width: 1366, height: 768 });
  await page.goto(BASE, { waitUntil: "networkidle" });
  await page.waitForSelector("table.queue tbody tr");
  await page.evaluate(() => document.activeElement?.blur()); // start from the top of the page, nothing focused
  let f = await tabTo((x) => x.cls.includes("health-btn"));
  check("Tab reaches the health indicator, with a focus ring", f && f.ring, JSON.stringify(f));
  await page.keyboard.press("Enter");
  check("Enter opens the health panel", await page.locator("#health-panel").isVisible()
    && (await page.locator(".health-btn").getAttribute("aria-expanded")) === "true");
  await page.keyboard.press("Escape");
  check("Esc closes it", !(await page.locator("#health-panel").isVisible()));
  f = await tabTo((x) => x.tag === "select");
  check("Tab reaches 'Acting as'", f && f.ring, JSON.stringify(f));
  f = await tabTo((x) => x.tag === "tr");
  check("Tab reaches the first queue row, with a focus ring", f && f.ring && /Mirpur-10 Block A/.test(f.text), JSON.stringify(f));
  await page.keyboard.press("Enter");
  await page.waitForSelector(".drawer .drawer-kicker");
  check("Enter opens the drawer for that row", /Rank #1 · DMA-MDP-007/.test(await page.locator(".drawer-kicker").innerText()));
  f = await focusInfo();
  check("focus moves into the drawer (close button)", f.tag === "button" && /Close evidence drawer/.test(f.text), JSON.stringify(f));
  f = await tabTo((x) => x.tag === "button" && x.text === "Evidence", 5);
  check("Tab reaches the drawer's Evidence tab", !!f && f.ring, JSON.stringify(f));
  await page.keyboard.press("Enter");
  check("Enter switches to Evidence", (await page.getByRole("tab", { name: "Evidence" }).getAttribute("aria-selected")) === "true"
    && /Rules applied/.test(await page.locator(".drawer-body").innerText()));
  await page.keyboard.press("Escape");
  await page.waitForTimeout(200);
  check("Esc closes the drawer", (await page.locator(".drawer").count()) === 0);
  f = await focusInfo();
  check("focus returns to the row that opened the drawer", f.tag === "tr" && /Rank 1: Mirpur-10 Block A/.test(f.text) && f.ring, JSON.stringify(f));
  await page.keyboard.press("ArrowDown"); // no-op for rows; Tab moves on
  await page.keyboard.press("Tab");
  await page.keyboard.press(" ");
  await page.waitForSelector(".drawer .drawer-kicker");
  check("Space on the next row opens its drawer", /Rank #2 · DMA-GUL-014/.test(await page.locator(".drawer-kicker").innerText()));
  await page.keyboard.press("Escape");

  await page.goto(`${BASE}/cases`, { waitUntil: "networkidle" });
  await page.waitForSelector("table.cases tbody tr");
  await page.evaluate(() => document.activeElement?.blur()); // start from the top of the page, nothing focused
  f = await tabTo((x) => x.tag === "a" && /^CASE-\d+$/.test(x.text));
  check("Tab reaches a case link", f && f.ring, JSON.stringify(f));
  const caseId = f?.text;
  await page.keyboard.press("Enter");
  await page.waitForSelector(".case-head h2");
  check("Enter opens the case page", new RegExp(caseId).test(await page.locator(".case-head h2").innerText()));
  f = await tabTo((x) => x.tag === "button" && /Assign crew/.test(x.text));
  check("Tab reaches 'Assign crew'", f && f.ring, JSON.stringify(f));
  await page.keyboard.press("Enter");
  await page.waitForTimeout(300);
  check("Enter opens the assign form", (await page.locator(".action-form").count()) === 1);
  await page.screenshot({ path: path.join(OUT, "ui_kb_case_assign.png") });
} catch (e) {
  check("script completed without exception", false, e.stack);
} finally {
  await api(page, "POST", "/api/admin/reset");
  const ok = summary(consoleErrors);
  await browser.close();
  process.exit(ok ? 0 : 1);
}
