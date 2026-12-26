// Records today's scorecard for each watchlist symbol. Existing rows are never changed.
const fs = require("fs");
require("../valuation/engine.js");
const E = globalThis.MRValuationEngine;
const API = "https://india-market-radar.hanshulrao789.workers.dev";
const get = async path => {
  const res = await fetch(API + path, { signal: AbortSignal.timeout(30000) });
  if (!res.ok) throw new Error(path + " returned " + res.status);
  return res.json();
};

async function main() {
  const { SUPABASE_URL: url, SUPABASE_SECRET_KEY: key } = process.env;
  const symbols = fs.readFileSync("valuation/watchlist.txt", "utf8").split(/\s+/).filter(Boolean);
  const rows = [];
  for (const symbol of symbols) {
    try {
      const q = "?symbol=" + encodeURIComponent(symbol);
      const data = await get("/valuation-company" + q);
      const peers = await get("/valuation-peers" + q).catch(() => null);
      const fin = E.buildFinancials(data);
      const price = E.number(data.price && data.price.close);
      if (!price) continue;
      const calc = E.calculate(fin, price, {});
      const card = E.scorecard(data, fin, calc, data.priceHistory, peers);
      rows.push({ signal_date: data.price.trading_date, symbol, price, median_value: calc.median,
        quality: card.quality.score, valuation: card.valuation.score, timing: card.timing.score, verdict: card.verdict });
    } catch (error) {
      console.error(symbol, error.message);
    }
  }
  if (!rows.length) throw new Error("No signals to log");
  const res = await fetch(url + "/rest/v1/valuation_signals?on_conflict=signal_date,symbol", {
    method: "POST",
    headers: { apikey: key, Authorization: "Bearer " + key, "Content-Type": "application/json", Prefer: "resolution=ignore-duplicates" },
    body: JSON.stringify(rows)
  });
  if (!res.ok) throw new Error("Insert failed: " + res.status + " " + await res.text());
  console.log("Processed " + rows.length + " of " + symbols.length + " symbols");
}
main().catch(error => { console.error(error.message); process.exit(1); });
