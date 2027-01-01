import { chromium } from "playwright";

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const pageErrors = [];
page.on("pageerror", error => pageErrors.push(error.message));

await page.route("https://india-market-radar.hanshulrao789.workers.dev/**", async route => {
  const url = new URL(route.request().url());
  if (url.pathname === "/news") {
    const symbol = url.searchParams.get("symbol");
    const payload = symbol === "RELIANCE"
      ? {
          ok: true,
          symbol,
          company: { symbol, company_name: "Reliance Industries Limited" },
          items: [{
            id: 1,
            title: "Reliance Industries announces a new investment",
            source: "Mock exchange feed",
            source_url: "https://example.com/reliance-news",
            published_at: new Date().toISOString()
          }]
        }
      : {
          ok: true,
          symbol: symbol || null,
          items: symbol ? [] : [{
            id: 2,
            title: "Reliance Industries announces a new investment",
            source: "NSE — All-company announcements",
            source_url: "https://example.com/reliance-news",
            published_at: new Date().toISOString(),
            summary: "Mock company announcement for browser testing."
          }]
        };
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: { "access-control-allow-origin": "*" },
      body: JSON.stringify(payload)
    });
  }
  return route.abort();
});
await page.route("https://query1.finance.yahoo.com/**", route => route.abort());

try {
  const siteUrl = process.env.SITE_URL || "http://127.0.0.1:8000/index.html";
  if (siteUrl.startsWith("https://")) await page.waitForTimeout(5000);
  const testUrl = siteUrl.startsWith("https://")
    ? siteUrl + (siteUrl.includes("?") ? "&" : "?") + "browser_audit=" + Date.now()
    : siteUrl;
  await page.goto(testUrl, { waitUntil: "domcontentloaded" });
  await page.waitForFunction(() => typeof window.go === "function");
  await page.waitForTimeout(500);

  const ids = await page.locator("main.page").evaluateAll(nodes => nodes.map(node => node.id.replace(/^page-/, "")));
  const tested = [];
  for (const name of ids) {
    // The legacy Market Overview container is intentionally aliased to Dashboard.
    if (name === "home") continue;
    await page.evaluate(({ name, symbol }) => window.go(name, symbol, { instant: true }), {
      name,
      symbol: name === "dossier" ? "INFY" : undefined
    });
    await page.waitForTimeout(180);
    const active = await page.locator("#page-" + name).evaluate(node => node.classList.contains("active"));
    if (!active) throw new Error("Page did not activate: " + name);
    tested.push(name);
  }

  // Exercise F&O strategy selection, spot adjustment, leg editing and reset.
  await page.evaluate(() => window.go("fno", null, { instant: true }));
  const strategyOptions = await page.locator("#fno-sl option").count();
  if (strategyOptions < 10) throw new Error("F&O strategy templates did not load");
  const spotBefore = Number(await page.locator("#fno-sp").inputValue());
  await page.evaluate(() => window.fnoStepSpot(50));
  const spotAfter = Number(await page.locator("#fno-sp").inputValue());
  if (spotAfter !== spotBefore + 50) throw new Error("F&O underlying spot control did not update");
  const legsBefore = await page.locator("#fno-legs-meta").textContent();
  const legCountBefore = Number((legsBefore || "").match(/\d+/)?.[0] || 0);
  await page.evaluate(() => window.fnoAddLeg("C"));
  const legsAfter = await page.locator("#fno-legs-meta").textContent();
  const legCountAfter = Number((legsAfter || "").match(/\d+/)?.[0] || 0);
  console.log("F&O leg builder:", legsBefore, "->", legsAfter);
  if (legCountAfter !== legCountBefore + 1) throw new Error("F&O Add Call did not add a leg");
  await page.evaluate(() => window.fnoResetStrategy());

  // Exercise IPO tabs, card/table layout and GMP-only filter.
  await page.evaluate(() => window.go("ipo", null, { instant: true }));
  await page.waitForFunction(() => { const open = document.getElementById("ipoOpenCount")?.textContent?.trim() || ""; const closed = document.getElementById("ipoClosedTabCount")?.textContent?.trim() || ""; return open !== "" && closed !== "" && Number.isFinite(Number(open)) && Number.isFinite(Number(closed)); }, { timeout: 15000 });
  await page.locator("#ipoTabClosed").click();
  if (!(await page.locator("#ipoClosedPanel").evaluate(node => !node.hidden))) throw new Error("IPO Recently closed tab did not open");
  await page.locator("#ipoViewTable").click();
  if (await page.locator("#ipoViewTable").getAttribute("aria-pressed") !== "true") throw new Error("IPO table view did not activate");
  await page.locator("#ipoTabOpen").click();
  await page.locator("#ipoGmpOnlyBtn").click();
  if (await page.locator("#ipoGmpOnlyBtn").getAttribute("aria-pressed") !== "true") throw new Error("IPO GMP-only filter did not activate");
  await page.locator("#ipoGmpOnlyBtn").click();

  // Exercise News Intelligence refresh, search and layout controls.
  await page.evaluate(() => window.go("news", null, { instant: true }));
  await page.evaluate(async () => await window.pollLiveNews(true));
  await page.locator("#liveNewsList").getByText("Reliance Industries announces a new investment").waitFor({ timeout: 10000 });
  await page.locator("#nwSearch").fill("Reliance");
  await page.locator("#liveNewsList").getByText("Reliance Industries announces a new investment").waitFor({ timeout: 5000 });
  // The editorial News Desk uses category tabs and an in-page reader (no grid/list toggle).
  await page.locator("#page-news .nw-tab[data-nwf=\"all\"]").click();
  if (!(await page.locator("#page-news .nw-tab[data-nwf=\"all\"]").evaluate(node => node.classList.contains("on")))) {
    throw new Error("News All Updates filter did not activate");
  }
  const firstStory = page.locator("#liveNewsList .nw-card").first();
  await firstStory.click();
  await page.locator("#nwReader").getByText("Reliance Industries announces a new investment", { exact: true }).waitFor({ timeout: 5000 });
  if (!(await firstStory.evaluate(node => node.classList.contains("is-active")))) {
    throw new Error("News story selection did not activate the article reader");
  }
  await page.locator("#liveNewsRefresh").click();

  // Exercise a Screener search interaction.
  await page.evaluate(() => window.go("screener", null, { instant: true }));
  await page.locator("#tSearch").fill("INFY");

  // Exercise a real Watchlist action and the custom-symbol full-market news lookup.
  await page.evaluate(() => window.go("watchlist", null, { instant: true }));
  await page.locator("#wlInput").fill("RELIANCE");
  await page.getByRole("button", { name: /Add stocks/i }).click();
  await page.locator("#wlGrid").getByText("Reliance Industries Limited").waitFor({ timeout: 10000 });
  await page.locator("#wlGrid").getByText("Reliance Industries announces a new investment").waitFor({ timeout: 10000 });

  if (pageErrors.length) throw new Error("Uncaught browser errors: " + pageErrors.join(" | "));
  console.log("Page navigation passed:", tested.join(", "));
  console.log("Watchlist custom-symbol lookup passed: RELIANCE company and news result rendered.");
} finally {
  await browser.close();
}
