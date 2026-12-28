import { chromium } from "playwright";

const browser = await chromium.launch({ headless: true });
const page = await browser.newPage({ viewport: { width: 1440, height: 1000 } });
const pageErrors = [];
page.on("pageerror", error => pageErrors.push(error.message));

await page.route("https://india-market-radar.hanshulrao789.workers.dev/news**", async route => {
  const url = new URL(route.request().url());
  const symbol = url.searchParams.get("symbol");
  if (symbol === "RELIANCE") {
    return route.fulfill({
      status: 200,
      contentType: "application/json",
      headers: { "access-control-allow-origin": "*" },
      body: JSON.stringify({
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
      })
    });
  }
  return route.fulfill({
    status: 200,
    contentType: "application/json",
    headers: { "access-control-allow-origin": "*" },
    body: JSON.stringify({ ok: true, symbol: symbol || null, items: [] })
  });
});
await page.route("https://india-market-radar.hanshulrao789.workers.dev/**", route => route.abort());
await page.route("https://query1.finance.yahoo.com/**", route => route.abort());

try {
  await page.goto("http://127.0.0.1:8000/index.html", { waitUntil: "domcontentloaded" });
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
