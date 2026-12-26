# Stock Valuation workspace

The valuation workspace is an independent page in the Market Radar frontend. It reads existing NSE security-master, financial-statement, EOD-price and freshness records. It does not write to source financial data or alter ingestion jobs.

## Data selection

- Universe: active NSE equity securities from stocks; ETFs and mutual-fund products are excluded from the stock valuation directory. Main Board and SME securities remain searchable.
- Financial statements: company_financial_statements, including both raw data and canonical normalized_data.
- Basis: one financial basis is selected for a company at a time. NSE XBRL bases (nse_consolidated, nse_standalone) take priority over provider_default; consolidated is preferred when coverage is comparable. A model never adds standalone and consolidated periods together.
- Flow metrics: the latest four distinct quarterly periods are summed when all four contain the requested metric; otherwise the latest reported annual period is used. Balance-sheet metrics use the latest available period, whether annual or quarterly.
- Price: latest nse_bhavcopy close from price_bars, with trading date and retrieval timestamp. The company endpoint also returns up to 1,000 recent price bars for historical analysis.
- Peer universe: up to 12 active NSE equities with the same recorded industry classification; ETFs and mutual-fund products are excluded. Peer financials and recent prices are read in batch.

## Relative valuation and forecasts

- Peer comparison calculates observed P/E, P/B, P/S and EV/EBITDA for same-industry NSE companies using verified INR statements and EOD prices no older than seven calendar days. Financial institutions are excluded from P/S and EV/EBITDA. Users can include or exclude individual peers; the selected peer median automatically replaces the target multiple only when at least three valid peer observations exist. Otherwise the editable user assumption is retained.
- Peer coverage is limited to the first 12 same-industry active NSE equities returned by the security master. If industry classification, financial statements, shares, or a fresh price is missing, the relevant peer multiple is omitted.
- The DCF actuals-versus-forecasts schedule shows the reported FCF base, year-by-year forecast FCF, discount factors, present values and terminal value. It uses the same FCF proxy and assumptions as the FCFE-style DCF output.
- Historical P/E and P/B are calculated only from adjusted_close prices matched to annual financial periods. The page shows up to ten fiscal-year observations plus low/median/high summaries. If adjusted_close is not populated, the chart remains unavailable; unadjusted closes are never substituted. This is descriptive historical analysis, not a point-in-time strategy backtest, because statement publication timestamps and split-adjusted historical share counts are not consistently available.
- Reliability is a 0–100 data-support score composed of core-input coverage (30%), annual financial history (15%), eligible model coverage (20%), price freshness (15%), peer coverage (10%) and model agreement (10%). It is not a statistical probability of a correct valuation. A score below 60 prevents the scorecard from displaying a Buy candidate.
- The signal logger records the full active NSE equity universe by default, including selected-peer median inputs, reliability and scorecard values. Watchlist-only logging is an explicit manual option.
- A separate daily process fills 21-, 63- and 126-trading-day forward returns using adjusted_close only. The backtest summary groups average raw stock return and positive-return rate by original signal verdict. It is not benchmark-adjusted, and results remain blank until enough future adjusted prices have accrued.

## Model methods

| Method | Core calculation | Key requirements / limits |
|---|---|---|
| FCFE-style DCF proxy | PV of projected reported FCF proxy, discounted at cost of equity | Requires verified INR cash-flow units, positive FCF and shares. Reported FCF may not be clean FCFE; interest classification must be checked. Not used for banks/financial institutions. |
| Earnings Power Value | NOPAT / WACC less net debt, divided by shares | Uses EBIT and a user-entered tax rate/WACC. Not used for banks/financial institutions. |
| P/E | TTM EPS × user-entered target P/E | Target multiple is an assumption, not a sourced peer median. |
| P/B | Book value per share × user-entered target P/B | Particularly relevant to banks and asset-heavy firms; depends on reliable equity and share count. |
| P/S | Revenue per share × user-entered target P/S | Not a preferred method for banks/financial institutions. |
| EV/EBITDA | (EBITDA × target EV/EBITDA − net debt) / shares | Requires compatible INR financials, net debt and shares; not used for banks/financial institutions. |
| Residual income | BVPS + (ROE − cost of equity) × BVPS / (cost of equity − growth) | One-stage steady-state model; ROE and long-run growth are explicit assumptions. |
| Dividend discount | Next-year DPS / (cost of equity − dividend growth) | Gordon growth model; unavailable when dividends are absent or growth is not below cost of equity. |
| Net asset value | (Total assets − total liabilities) / shares | A simple reported balance-sheet measure, not a liquidation appraisal; not used for banks/financial institutions. |

## Data integrity rules

1. INR-denominated per-share and enterprise calculations are enabled only when statement rows explicitly identify INR and the NSE XBRL absolute-INR unit contract. provider_native values are not treated as verified rupees.
2. Missing data stays missing. No zero-filling, synthetic share counts, or guessed market capitalisation.
3. Peer multiples are calculated only from same-industry NSE companies with verified INR financials and fresh EOD prices. If peer data is insufficient, no median is displayed. User-entered target multiples remain clearly labelled as assumptions.
4. Historical market-price valuation charts use adjusted_close only. Current NSE Bhavcopy close values are not adjusted for splits or bonus issues, so historical P/E/P/B remain unavailable until adjusted prices are populated.
5. Every model exposes its formula, source inputs, and unavailable reason. User assumptions are local to the browser and do not modify source records.
6. Financial institutions are routed away from industrial-company EV/EBITDA, EBIT-based EPV, FCFE proxy and simple NAV outputs.

## Open-source inspiration

The trader-skill project is used as a design reference for transparent reported-versus-derived metrics, explicit caveats, and rule-based screening. Its US-specific SEC/13F workflows are not used as Indian financial data sources. This implementation is independently written against Market Radar's NSE/Supabase data contract.


## Deployment order

1. Apply the additive migration `20261226010000_valuation_signal_reliability_backtest.sql` in Supabase after the original `valuation_signals` table migration is present. The original migration is intentionally left immutable.
2. Merge/deploy the Worker change so `GET /valuation-backtest` is available.
3. Run **Log valuation signals** with scope `all` once to seed the active NSE universe. The scheduled workflow then continues across all active NSE equities on weekdays.
4. Run **Update valuation backtest outcomes** once; it calls the database-side RPC. The scheduled workflow refreshes matured horizons each weekday.

The signal logger and backtest updater will fail if the additive migration has not been applied. A successful CI run validates code contracts, not the production migration or live Supabase data.
