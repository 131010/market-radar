import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const migration = await readFile(new URL("../supabase/migrations/20261226020000_analyst_consensus_storage.sql", import.meta.url), "utf8");
const docs = await readFile(new URL("../docs/ANALYST_CONSENSUS.md", import.meta.url), "utf8");
const ui = await readFile(new URL("../valuation/valuation.js", import.meta.url), "utf8");

for (const table of ["analyst_consensus_snapshots", "analyst_consensus_provider_status"]) {
  assert.match(migration, new RegExp("create table if not exists public\\." + table));
  assert.match(migration, new RegExp("alter table public\\." + table + " enable row level security"));
}
for (const field of [
  "target_mean", "target_median", "target_high", "target_low", "target_estimate_count",
  "recommendation_buy", "recommendation_hold", "recommendation_sell",
  "source_updated_at", "captured_at", "provider_record_key", "raw_payload", "quality_status"
]) assert.ok(migration.includes(field), "Missing consensus storage field: " + field);
assert.match(migration, /unique \(provider, symbol, provider_record_key\)/);
assert.match(migration, /quality_status in \('verified', 'partial', 'rejected'\)/);
assert.match(migration, /status in \('not_configured', 'healthy', 'degraded', 'disabled'\)/);
assert.match(docs, /₹0/);
assert.match(docs, /IndianAPI/);
assert.match(docs, /Scraping public finance websites/);
assert.match(ui, /Analyst data unavailable/);
assert.match(ui, /No licensed analyst-consensus feed is connected/);
assert.doesNotMatch(ui, /stock_target_price|analyst\.indianapi|INDIANAPI_API_KEY/i);
console.log("Analyst consensus architecture contract tests passed.");
