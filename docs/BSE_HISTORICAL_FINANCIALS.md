# BSE historical financials: design and discovery plan

Status: **design + read-only probe only.** Nothing here writes to Supabase and
nothing is wired into a scheduled workflow.

## Why

Company financials currently come entirely from Yahoo Finance (`provider_default`
basis). NSE XBRL, the intended primary source, has produced no rows: it times out
from GitHub-hosted runners or rejects the session cookie. Yahoo gives about 4-5
annual periods (back to ~Dec 2021) and about 5 quarters, with almost no quarterly
cash flow, and no consolidated/standalone labelling. The screener-style
"compare with the past ~5 years" page needs deeper, basis-labelled data.

Even a working NSE path is shallow: `nse_financials.py` reads only the 20 most
recent filing records per symbol (`MAX_FILINGS_PER_SYMBOL`, `size=20`), and each
filing period can appear as standalone, consolidated, and revised versions, so
that is roughly 2-3 years of quarters, not 5.

## Open questions the probe answers (unknown until run from Actions)

1. Maximum date span accepted by one `AnnSubCategoryGetData` request
   (`--calibrate`).
2. Per company, how many fiscal years of Result announcements with an attachment
   can be discovered (`--scrips` / `--sample-from-db`).
3. Whether BSE throttles or blocks GitHub runners when walking back many windows
   (the probe stops after 3 consecutive failures and reports it).

BSE was not reachable from the environment this was written in, so the endpoint
behaviour is **unverified**. The probe reuses the request shape of the existing
`diagnose_bse_financials.py`.

## Proposed pipeline (after the probe gives answers)

1. **Discover**: per BSE scrip code (`stocks.bse_code`), walk back N years in
   windows sized from the calibration result; store filing metadata only.
2. **Fetch**: prefer XBRL instances (parsed by `bse_xbrl_mapping.parse_xbrl_rows`,
   which already yields `bse_consolidated` / `bse_standalone` basis). Fall back to
   announcement PDFs (`bse_pdf_statements`) only for filings without XBRL, flagged
   as lower confidence.
3. **Load**: upsert into `company_financial_statements` with provider
   `BSE Integrated Filing XBRL`, conflict key
   `symbol,statement,period_type,basis,period_end`. Map BSE scrip code back to the
   NSE `symbol` via `stocks.bse_code`. Keep Yahoo rows; the page prefers a
   basis-labelled row when both exist for a period.
4. **Resume**: a refresh-state table per scrip (attempt time, newest filing seen,
   status) so each run continues where the last stopped, as the NSE job does.
5. **Guardrails**: request budget, pacing, circuit breaker, and no zero-filled
   gaps; missing stays missing.

## Cautions

- Check BSE's terms of use before scheduling bulk historical downloads; the
  announcements API and attachment host are not a documented, keyed API.
- Cash-flow statements in BSE filings are year-to-date; quarterly values must be
  derived by differencing, as `nse_financials.filing_rows_from_filings` does.
- Companies with a non-March fiscal year need period handling beyond the March
  year-end assumption used for NSE annual rows.

## Running the probe

Workflow files could not be added by the automation that wrote this (its token
lacks the `workflow` scope). Add the following as
`.github/workflows/bse-historical-probe.yml`:

```yaml
name: BSE historical probe (read-only)

on:
  workflow_dispatch:
    inputs:
      mode:
        description: 'calibrate = test API span limits; sample = probe companies'
        type: choice
        options: [calibrate, sample]
        default: calibrate
      scrips:
        description: 'Comma-separated BSE scrip codes (e.g. 500325,532540)'
        default: '500325'
      sample_from_db:
        description: 'Also sample N evenly spaced bse_codes from Supabase (sample mode)'
        default: '0'
      window_days:
        description: 'Days per request window'
        default: '90'
      max_requests:
        description: 'Hard request cap'
        default: '150'

permissions:
  contents: read

jobs:
  probe:
    runs-on: ubuntu-latest
    timeout-minutes: 30
    env:
      SUPABASE_URL: ${{ secrets.SUPABASE_URL }}
      SUPABASE_SECRET_KEY: ${{ secrets.SUPABASE_SECRET_KEY }}
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.11'
      - run: pip install requests pypdf supabase
      - run: python -m unittest tests.test_bse_historical_probe -v
      - name: Run probe
        run: |
          FLAG=""
          if [ "${{ inputs.mode }}" = "calibrate" ]; then FLAG="--calibrate"; fi
          python scripts/bse_historical_probe.py $FLAG \
            --scrips "${{ inputs.scrips }}" \
            --sample-from-db "${{ inputs.sample_from_db }}" \
            --window-days "${{ inputs.window_days }}" \
            --max-requests "${{ inputs.max_requests }}"
```

Run `calibrate` first (one company, a few requests), then `sample` with 10-20
companies. The run summary lists, per company, how many fiscal years were found.
