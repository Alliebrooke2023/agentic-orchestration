// C:\swarm\dashboard\dev\browser_test.mjs -- real browser check (run by dev/run_browser.py). Needs Playwright + Chrome.
// node dev/browser_test.mjs <url> <mode: live|demo> <shot.png>
import { createRequire } from "module";
const require = createRequire(process.cwd() + "/");
const { chromium } = require(process.env.PLAYWRIGHT_PATH || "playwright");
const [url, mode, shot] = process.argv.slice(2);
const fails = [], ok = (c, m) => { console.log((c ? "PASS " : "FAIL ") + m); if (!c) fails.push(m); };

const browser = await chromium.launch({ executablePath: process.env.JARVIS_CHROME || undefined });
for (const vp of [{ width: 1280, height: 900, name: "desktop" }, { width: 390, height: 844, name: "phone" }]) {
  const page = await browser.newPage({ viewport: vp });
  const errs = [], outside = [];
  page.on("console", (m) => { if (m.type() === "error") errs.push(m.text()); });
  page.on("pageerror", (e) => errs.push(String(e)));
  page.on("request", (r) => { if (!r.url().startsWith(url)) outside.push(r.url()); });
  await page.goto(url);
  await page.waitForFunction(() => window.__dash && window.__dash.state(), null, { timeout: 8000 });
  await page.waitForTimeout(400);
  const tags = await page.$$eval(".panel", (ps) => Object.fromEntries(ps.map((p) => [p.id, p.querySelector(".tag").textContent])));
  ok(Object.keys(tags).length === 8, `${vp.name}: 8 panels`);
  ok(tags["p-holocad"] === "PLANNED · MOCK" && tags["p-cams"] === "PLANNED · MOCK", `${vp.name}: stubs labeled mock`);
  ok(errs.length === 0, `${vp.name}: no console/CSP errors ${errs.join(" | ")}`);
  ok(outside.length === 0, `${vp.name}: no outside requests ${outside.join(" ")}`);
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  ok(wide <= 0, `${vp.name}: no sideways scroll (${wide}px)`);
  const memPx = await page.evaluate(() => { const c = document.getElementById("memc"), d = c.getContext("2d").getImageData(0, 0, c.width, c.height).data;
    let n = 0; for (let i = 0; i < d.length; i += 4) if (d[i + 3]) n++; return n; });
  ok(memPx > 200, `${vp.name}: memory constellation drawn (${memPx} px)`);
  if (mode === "live") {
    for (const [id, want] of [["p-voice", "LIVE"], ["p-nodes", "LIVE"], ["p-ollama", "LIVE"], ["p-swarm", "LIVE"], ["p-print", "LIVE"], ["p-memory", "LIVE"]])
      ok(tags[id] === want, `${vp.name}: ${id} ${tags[id]}`);
    const body = await page.textContent("#grid");
    ok(body.includes("Kill stack status?"), `${vp.name}: voice pending question shown`);
    ok(body.includes("NOT SET") || body.includes("set its Tailscale IP"), `${vp.name}: S25 shows not set`);
    ok(body.includes("Moonraker not answering"), `${vp.name}: offline printer labeled`);
    ok(await page.$$eval("script:not([src])", (s) => s.length) === 0 && !(await page.content()).includes("<script>x</script>"), `${vp.name}: task text escaped`);
    const w = await page.$eval("#p-print .bar i", (e) => e.style.width);
    ok(w === "42%", `${vp.name}: print progress bar ${w}`);
    const bad = await page.$$eval("nav a", (as) => as.map((a) => a.getAttribute("href")));
    ok(!bad.some((h) => h.startsWith("javascript")), `${vp.name}: javascript: link dropped`);
    if (vp.name === "desktop") {
      await page.click('button[data-cmd="stack status"]');
      ok(await page.isVisible("#ask"), "YES box opens before running");
      await page.click("#no");
      ok(!(await page.isVisible("#ask")), "NO closes it, nothing run");
      await page.click('button[data-cmd="stack status"]');
      await page.click("#yes");
      await page.waitForFunction(() => document.getElementById("out").textContent.includes("FAKE SWARM"), null, { timeout: 8000 });
      ok(true, "YES runs the whitelisted command, output shown");
      await page.click("#out");
    }
  } else {
    ok(await page.isVisible("#demo"), `${vp.name}: DEMO banner shown`);
    ok(tags["p-voice"] === "DEMO", `${vp.name}: demo panels stamped DEMO`);
  }
  await page.screenshot({ path: shot.replace(".png", `_${vp.name}.png`), fullPage: true });
  await page.close();
}
await browser.close();
console.log(fails.length ? `${fails.length} FAILED` : "ALL PASS");
process.exit(fails.length ? 1 : 0);
