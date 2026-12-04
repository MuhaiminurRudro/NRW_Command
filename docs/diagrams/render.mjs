// Render every docs/diagrams/*.mmd to docs/img/*.png with mermaid in a real Chrome (playwright-core from e2e/).
// Usage, from the repo root (mermaid is installed only for this, not saved to package.json):
//   cd e2e && npm install && npm install --no-save mermaid@11 && cd .. && node docs/diagrams/render.mjs
// Set CHROME_PATH if Chrome is not in a standard location.
import fs from "node:fs";
import path from "node:path";
import { createRequire } from "node:module";
import { fileURLToPath } from "node:url";

const HERE = path.dirname(fileURLToPath(import.meta.url));
const REPO = path.resolve(HERE, "..", "..");
const OUT = path.resolve(HERE, "..", "img");
const require = createRequire(path.join(REPO, "e2e", "package.json"));
const { chromium } = require("playwright-core");
const MERMAID = require.resolve("mermaid/dist/mermaid.min.js");
const CHROME = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "/usr/bin/google-chrome",
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
].find((p) => p && fs.existsSync(p));

const browser = await chromium.launch(CHROME ? { executablePath: CHROME } : { channel: "chrome" });
const page = await browser.newPage({ deviceScaleFactor: 2, viewport: { width: 1800, height: 1200 } });
await page.setContent(`<html><body style="margin:0;background:#fff"><div id="c" style="display:inline-block;padding:16px"></div></body></html>`);
await page.addScriptTag({ path: MERMAID });
await page.evaluate(() => window.mermaid.initialize({
  startOnLoad: false, theme: "neutral", fontFamily: "Segoe UI, Arial, sans-serif",
  flowchart: { htmlLabels: true, wrappingWidth: 320 },
}));
let failed = 0;
for (const f of fs.readdirSync(HERE).filter((x) => x.endsWith(".mmd")).sort()) {
  const code = fs.readFileSync(path.join(HERE, f), "utf8");
  const err = await page.evaluate(async (code) => {
    try {
      const { svg } = await window.mermaid.render("d" + Math.random().toString(36).slice(2), code);
      document.getElementById("c").innerHTML = svg;
      const el = document.querySelector("#c svg");
      const vb = el.viewBox.baseVal; // mermaid sizes the SVG to its container; use its natural size instead
      el.style.maxWidth = "none";
      el.setAttribute("width", vb.width);
      el.setAttribute("height", vb.height);
      return null;
    } catch (e) { return String(e.message || e); }
  }, code);
  if (err) { console.log(`FAIL ${f}: ${err}`); failed++; continue; }
  const out = path.join(OUT, f.replace(/\.mmd$/, ".png"));
  await page.locator("#c").screenshot({ path: out });
  console.log(`ok ${f} -> docs/img/${path.basename(out)}`);
}
await browser.close();
process.exit(failed ? 1 : 0);
