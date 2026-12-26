import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const ui = await readFile(new URL("../valuation/valuation.js", import.meta.url), "utf8");
const css = await readFile(new URL("../valuation/valuation.css", import.meta.url), "utf8");

// Every dashboard section must have a live render path, not just a static mock-up.
for (const name of ["renderOverview", "renderValuation", "renderPeers", "renderFinancials", "renderQuality"]) {
  assert.ok(ui.includes("function " + name + "("), "Missing UI section: " + name);
}
for (const id of ["val-refresh-company", "val-reset", "val-export", "val-sensitivity", "val-scenarios", "val-actual-forecast"]) {
  assert.ok(ui.includes(id), "Missing interactive control/output: " + id);
}
assert.ok(ui.includes('addEventListener("change"'), "Assumption inputs must trigger recalculation");
assert.ok(ui.includes("Math.min(x[3],Math.max(x[2],parsed))"), "Assumption values must be bounded");
assert.ok(ui.includes("renderAnalystPanel"), "External analyst data must use the live analyst-consensus renderer");
assert.ok(ui.includes("External analyst data unavailable"), "Do not fabricate external analyst consensus");
assert.ok(ui.includes("priceFreshFor"), "Peer multiples must enforce price freshness");
assert.ok(ui.includes("function peerContext()"), "Selected peer medians must feed the valuation engine");
assert.ok(ui.includes("loadBacktestSummary"), "Historical signal performance must render in the overview");
assert.ok(ui.includes('API+"/valuation-backtest"'), "Backtest UI must use the read-only Worker endpoint");
const overview = ui.slice(ui.indexOf("function renderOverview("), ui.indexOf("function scenarioMarkup("));
const valuation = ui.slice(ui.indexOf("function renderValuation("), ui.indexOf("function sensitivityTable("));
assert.ok(overview.includes('id="val-backtest-summary"'), "Backtest summary must render in the Overview tab");
assert.ok(!valuation.includes('id="val-backtest-summary"'), "Backtest summary must not be stranded in the Valuation models tab");
assert.ok(ui.includes("E.confidence"), "Displayed reliability must use the engine's multi-factor score");
assert.ok(ui.includes("adjusted_close"), "Historical multiples must use adjusted prices only");
assert.ok(css.includes("#page-valuation .val-company-head"), "Valuation styles must remain page-scoped");
assert.ok(css.includes("@media(max-width:760px)"), "Valuation page must have a mobile layout");

console.log("Valuation UI contract tests passed");
