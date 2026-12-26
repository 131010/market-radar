// Records scorecards: SCOPE=all covers the active NSE universe, otherwise the watchlist.
// Reads only the fields it needs from Supabase. Existing log rows are never changed.
import fs from "node:fs";
import "../valuation/engine.js";
const E = globalThis.MRValuationEngine;
const { SUPABASE_URL: base, SUPABASE_SECRET_KEY: key, SCOPE } = process.env;
const headers = { apikey: key, Authorization: "Bearer " + key, "Content-Type": "application/json" };

async function call(path, options = {}) {
  for (let attempt = 1; ; attempt++) {
    try {
      const res = await fetch(base + "/rest/v1/" + path, { ...options, headers: { ...headers, ...options.headers }, signal: AbortSignal.timeout(60000) });
      if (!res.ok) throw new Error(res.status + " " + await res.text());
      return options.method ? null : res.json();
    } catch (error) {
      if (attempt === 3) throw error;
      await new Promise(done => setTimeout(done, attempt * 2000));
    }
  }
}
const read = (table, params) => call(table + "?" + new URLSearchParams(params));
async function readAll(table, params) {
  const rows = [];
  for (;;) {
    const page = await read(table, { ...params, limit: 1000, offset: rows.length });
    rows.push(...page);
    if (page.length < 1000) return rows;
  }
}

async function main() {
  const stocks = (await readAll("stocks", { select: "symbol,company_name,series,industry", exchange: "eq.NSE", active: "eq.true",
    or: "(security_type.is.null,security_type.in.(equity,sme))", order: "company_name.asc,symbol.asc" }))
    .filter(s => !/ETF|MUTUAL FUND/i.test(s.company_name || "") && !/^ETF|^BEES/i.test(s.series || ""));
  const watch = new Set(fs.readFileSync("valuation/watchlist.txt", "utf8").split(/\s+/).filter(Boolean));
  const targets = SCOPE === "all" ? stocks : stocks.filter(s => watch.has(s.symbol));
  const peersOf = s => s.industry ? stocks.filter(p => p.industry === s.industry && p.symbol !== s.symbol).slice(0, 12) : [];

  const needed = [...new Set(targets.flatMap(s => [s, ...peersOf(s)]).map(s => s.symbol))];
  const statements = new Map(needed.map(s => [s, []]));
  for (let i = 0; i < needed.length; i += 40) {
    const rows = await readAll("company_financial_statements", {
      select: "symbol,statement,period_type,basis,period_end,currency,unit,metrics:normalized_data->metrics",
      symbol: "in.(" + needed.slice(i, i + 40).map(s => '"' + s + '"').join(",") + ")",
      basis: "neq.screener_standalone", order: "id.asc" });
    for (const { metrics, ...row } of rows) statements.get(row.symbol).push({ ...row, normalized_data: { metrics } });
  }

  const since = new Date(Date.now() - 400 * 864e5).toISOString().slice(0, 10);
  const fresh = new Date(Date.now() - 10 * 864e5).toISOString().slice(0, 10);
  let logged = 0, skipped = 0, failed = 0, batch = [];
  const flush = async () => {
    const rows = batch.splice(0);
    if (!rows.length) return;
    await call("valuation_signals?on_conflict=signal_date,symbol", { method: "POST", headers: { Prefer: "resolution=ignore-duplicates" }, body: JSON.stringify(rows) });
    logged += rows.length;
  };
  for (let i = 0; i < targets.length; i += 8) {
    await Promise.all(targets.slice(i, i + 8).map(async stock => {
      try {
        const prices = await read("price_bars", { select: "trading_date,close,adjusted_close", symbol: "eq." + stock.symbol,
          provider: "eq.nse_bhavcopy", trading_date: "gte." + since, order: "trading_date.desc", limit: 252 });
        const price = prices[0] && E.number(prices[0].close);
        if (!price || prices[0].trading_date < fresh) { skipped++; return; }
        const data = { company: stock, statements: statements.get(stock.symbol) };
        const peers = peersOf(stock);
        const fin = E.buildFinancials(data);
        const calc = E.calculate(fin, price, {});
        const card = E.scorecard(data, fin, calc, prices, { peers, statements: peers.flatMap(p => statements.get(p.symbol)) });
        batch.push({ signal_date: prices[0].trading_date, symbol: stock.symbol, price, median_value: calc.median,
          quality: card.quality.score, valuation: card.valuation.score, timing: card.timing.score, verdict: card.verdict });
      } catch (error) {
        failed++;
        console.error(stock.symbol, error.message);
      }
    }));
    if (batch.length >= 500) await flush();
  }
  await flush();
  console.log({ scope: SCOPE || "watchlist", targets: targets.length, processed: logged, skippedNoRecentPrice: skipped, failed });
  if (!logged || failed > targets.length * 0.05) throw new Error("Signal log incomplete");
}
main().catch(error => { console.error(error.message); process.exit(1); });
