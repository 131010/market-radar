import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
const [logger,outcomes,migration,workflow,worker]=await Promise.all([
 readFile(new URL("../scripts/log_valuation_signals.js",import.meta.url),"utf8"),
 readFile(new URL("../scripts/update_valuation_signal_outcomes.js",import.meta.url),"utf8"),
 readFile(new URL("../supabase/migrations/20261226010000_valuation_signal_reliability_backtest.sql",import.meta.url),"utf8"),
 readFile(new URL("../.github/workflows/valuation-signal-log.yml",import.meta.url),"utf8"),
 readFile(new URL("../cloudflare/news-ingest-worker.js",import.meta.url),"utf8")
]);
assert.ok(logger.includes('SCOPE === "watchlist"'),"Full NSE universe must be the default signal scope");
assert.ok(logger.includes("peerMultiples"),"Signal calculations must use observed peer medians");
assert.ok(logger.includes("reliability_score"),"Signals must persist reliability scores");
assert.ok(logger.includes("peer_count"),"Signals must persist peer coverage");
assert.ok(outcomes.includes("/rpc/refresh_valuation_signal_outcomes"),"Backtest updater must use the database-side batch function");
assert.ok(migration.includes("pb.adjusted_close"),"Database backtest must use adjusted prices only");
assert.ok(!migration.includes("pb.close"),"Backtest migration must not fall back to unadjusted closes");
assert.ok(migration.includes("offset 125"),"Backtest must calculate the 126-trading-day horizon");
for(const col of ["reliability_score","peer_count","forward_21d","forward_63d","forward_126d"])assert.ok(migration.includes(col),"Missing migration column: "+col);
assert.ok(workflow.includes("default: all"),"Scheduled/manual logging should default to all NSE stocks");
assert.ok(migration.includes("refresh_valuation_signal_outcomes"),"Migration must define the adjusted-price backtest function");
assert.ok(worker.includes('url.pathname === "/valuation-backtest"'),"Worker must expose the read-only backtest summary");
console.log("Valuation pipeline and backtest contract tests passed");
