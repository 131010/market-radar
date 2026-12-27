"""Refresh statements for every active NSE issuer that can have financials.

NSE XBRL is preferred. Yahoo fills statement/period categories absent from NSE;
a partial NSE response must not suppress otherwise available Yahoo statements.
Empty responses never become zeroes.

ETFs and indices are excluded: funds do not publish company financial
statements, so including them only produced permanent false "error" rows.

Refresh status reflects the data actually obtained, not NSE availability:
  success  - rows written and no Yahoo errors
  partial  - rows written but some Yahoo statement requests failed
  error    - nothing written and a provider failed (including an NSE outage
             when the Yahoo fallback also returned no usable rows)
  no_data  - nothing written and provider checks completed without an error
An NSE outage never downgrades a symbol when Yahoo supplied usable rows.
"""
import argparse
import os
import signal
import sys
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

import pandas as pd
import yfinance as yf

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import mdlib  # noqa: E402
from nse_financials import fetch_nse_annual_statements  # noqa: E402
from financial_normalization import normalize_statement_row, SCHEMA_VERSION  # noqa: E402

STATEMENTS = (
    ("income", "annual", "income_stmt"),
    ("income", "quarterly", "quarterly_income_stmt"),
    ("balance_sheet", "annual", "balance_sheet"),
    ("balance_sheet", "quarterly", "quarterly_balance_sheet"),
    ("cash_flow", "annual", "cashflow"),
    ("cash_flow", "quarterly", "quarterly_cashflow"),
)
PROVIDER = "Yahoo Finance via yfinance"
PAGE_SIZE = 500
VERIFIED_INR_UNIT = "absolute INR (Yahoo financialCurrency)"
YAHOO_REQUEST_TIMEOUT_SECONDS = 25
NSE_REQUEST_TIMEOUT_SECONDS = 60
# After this many consecutive NSE outages in one run, skip NSE for the rest of
# the run instead of waiting out the timeout for every remaining issuer.
NSE_MAX_CONSECUTIVE_FAILURES = 3
NSE_OUTAGE_MARKERS = (
    "Integrated Filing failed",
    "circuit breaker",
    "NSE_COOKIE",
    "was not JSON",
    "NSE XBRL:",
    "skipped for this run after repeated outages",
)


def is_nse_outage(message):
    """True for source-wide failures; False for company-specific 'no filings'."""
    return bool(message) and any(marker in message for marker in NSE_OUTAGE_MARKERS)

def determine_refresh_status(written, yahoo_errors, nse_note):
    """Do not call an empty result 'no data' when the primary source was down."""
    if written and not yahoo_errors:
        return "success"
    if written:
        return "partial"
    if yahoo_errors or is_nse_outage(nse_note):
        return "error"
    return "no_data"


@contextmanager
def request_deadline(seconds):
    """Interrupt a blocked provider request on the GitHub Actions Linux runner."""
    previous = signal.getsignal(signal.SIGALRM)
    def timeout_handler(_signum, _frame):
        raise TimeoutError(f"provider request exceeded {seconds}s timeout")
    signal.signal(signal.SIGALRM, timeout_handler)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def clean_value(value):
    try:
        if pd.isna(value):
            return None
        number = float(value)
        if not pd.notna(number):
            return None
        return number
    except (TypeError, ValueError):
        return None


def reporting_currency(ticker):
    """Currency of Yahoo's statements (some NSE issuers report in USD), or None."""
    try:
        with request_deadline(YAHOO_REQUEST_TIMEOUT_SECONDS):
            code = ticker.info.get("financialCurrency")
        return str(code).upper() if code else None
    except Exception as exc:
        print(f"  currency lookup failed: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
        return None


def statement_rows(symbol, frame, statement, period_type, fetched_at, currency=None):
    if frame is None or getattr(frame, "empty", True):
        return []
    rows = []
    for period in frame.columns:
        stamp = pd.to_datetime(period, errors="coerce")
        if pd.isna(stamp):
            continue
        values = {}
        for metric, value in frame[period].items():
            cleaned = clean_value(value)
            if cleaned is not None:
                values[str(metric)] = cleaned
        if not values:
            continue
        rows.append({
            "symbol": symbol,
            "statement": statement,
            "period_type": period_type,
            "basis": "provider_default",
            "period_end": stamp.date().isoformat(),
            "currency": currency or "INR",
            "unit": VERIFIED_INR_UNIT if currency == "INR" else "provider_native",
            "data": values,
            "provider": PROVIDER,
            "source_url": f"https://finance.yahoo.com/quote/{symbol}.NS/financials/",
            "fetched_at": fetched_at,
        })
    return rows


def missing_statement_fallback(primary_rows, fallback_rows):
    """Keep NSE rows authoritative and add Yahoo rows only for missing categories.

    Coverage is assessed independently for income, balance sheet and cash flow,
    each at annual and quarterly frequency. This avoids the old all-or-nothing
    fallback, where one NSE row prevented every other statement from being tried.
    """
    covered = {(row["statement"], row["period_type"]) for row in primary_rows}
    return list(primary_rows) + [
        row for row in fallback_rows
        if (row["statement"], row["period_type"]) not in covered
    ]


def fetch_symbol(symbol):
    ticker = yf.Ticker(symbol + ".NS")
    fetched_at = datetime.now(timezone.utc).isoformat()
    output = []
    errors = []
    currency = reporting_currency(ticker)
    for statement, period_type, attribute in STATEMENTS:
        print(f"  {symbol}: fetching {attribute} (timeout {YAHOO_REQUEST_TIMEOUT_SECONDS}s)", flush=True)
        try:
            with request_deadline(YAHOO_REQUEST_TIMEOUT_SECONDS):
                frame = getattr(ticker, attribute)
            rows = statement_rows(symbol, frame, statement, period_type, fetched_at, currency)
            output.extend(rows)
            print(f"  {symbol}: {attribute} returned {len(rows)} periods", flush=True)
        except Exception as exc:  # provider failures/timeouts are isolated per statement
            errors.append(f"{attribute}: {type(exc).__name__}: {str(exc)[:180]}")
            print(f"  {symbol}: {attribute} skipped: {type(exc).__name__}: {str(exc)[:120]}", flush=True)
    return output, errors

 
def analyst_target_row(symbol, info, now):
    """Map Yahoo's analyst target fields to a consensus snapshot; None without real coverage."""
    def positive(key):
        try:
            number = float((info or {}).get(key))
        except (TypeError, ValueError):
            return None
        return number if 0 < number < float("inf") else None

    mean, count = positive("targetMeanPrice"), positive("numberOfAnalystOpinions")
    if mean is None or count is None or str(info.get("currency") or "").upper() != "INR":
        return None
    low, high = positive("targetLowPrice"), positive("targetHighPrice")
    if low is not None and high is not None and low > high:
        return None
    today = now.date().isoformat()
    return {
        "symbol": symbol, "provider": "yahoo", "provider_record_key": today, "snapshot_date": today,
        "captured_at": now.isoformat(), "currency": "INR", "target_mean": mean,
        "target_median": positive("targetMedianPrice"), "target_high": high, "target_low": low,
        "target_estimate_count": int(count), "quality_status": "partial",
        "quality_notes": "Unofficial Yahoo Finance data via yfinance; not independently verified",
    }


NON_COMPANY_SECURITY_TYPES = {
    "etf", "index", "mutual_fund", "fund", "debt", "bond", "commodity",
}


def is_company_security(stock):
    """Keep active NSE issuers; exclude only explicitly identified non-company instruments.

    Do not use a positive allowlist for security_type: older and newer security-master
    rows can have NULL or different equity labels, which silently drops valid issuers.
    The official NSE ETF master has its own master_source and is excluded explicitly.
    """
    source = str(stock.get("master_source") or "").strip().lower()
    security_type = str(stock.get("security_type") or "").strip().lower()
    name = str(stock.get("company_name") or "").strip().lower()
    if source == "nse_etf" or security_type in NON_COMPANY_SECURITY_TYPES:
        return False
    if name.endswith(" etf"):
        return False
    return True


def save_analyst_target(client, symbol):
    """Best effort: a target-price failure never fails the financial refresh."""
    try:
        with request_deadline(YAHOO_REQUEST_TIMEOUT_SECONDS):
            info = yf.Ticker(symbol + ".NS").info
        row = analyst_target_row(symbol, info, datetime.now(timezone.utc))
        if row:
            client.table("analyst_consensus_snapshots").upsert(row, on_conflict="provider,symbol,provider_record_key").execute()
        print(f"  {symbol}: analyst target {'saved' if row else 'not covered'}", flush=True)
    except Exception as exc:
        print(f"  {symbol}: analyst target skipped: {type(exc).__name__}: {str(exc)[:120]}", flush=True)


def main():
    import logging
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="maximum active NSE symbols; 0 means all")
    parser.add_argument("--refresh-hours", type=float, default=20, help="skip symbols successfully refreshed more recently")
    parser.add_argument("--force", action="store_true", help="ignore refresh age and refetch selected symbols")
    parser.add_argument("--symbols", help="comma-separated NSE symbols for a targeted test")
    parser.add_argument("--sleep", type=float, default=0.2)
    args = parser.parse_args()

    client = mdlib.supabase_client()
    if args.symbols:
        symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
        stocks = client.table("stocks").select("symbol,company_name,security_type,master_source").in_("symbol", symbols).execute().data or []
        stocks = [stock for stock in stocks if is_company_security(stock)]
    else:
        stocks = []
        start = 0
        while True:
            # ETFs and indices never publish company financial statements.
            page = (
                client.table("stocks").select("symbol,company_name,security_type,master_source")
                .eq("exchange", "NSE").eq("active", True)
                .order("symbol").range(start, start + PAGE_SIZE - 1).execute().data or []
            )
            stocks.extend(stock for stock in page if is_company_security(stock))
            if len(page) < PAGE_SIZE:
                break
            start += PAGE_SIZE

    state_rows = []
    state_start = 0
    while True:
        page = client.table("company_financial_refresh_state").select("symbol,last_success_at,last_attempt_at").range(state_start, state_start + PAGE_SIZE - 1).execute().data or []
        state_rows.extend(page)
        if len(page) < PAGE_SIZE:
            break
        state_start += PAGE_SIZE
    state_by_symbol = {r["symbol"]: r for r in state_rows}
    cutoff = datetime.now(timezone.utc) - timedelta(hours=max(0, args.refresh_hours))
    selected = []
    for stock in stocks:
        state = state_by_symbol.get(stock["symbol"], {})
        stamp = state.get("last_attempt_at")
        fresh = False
        if stamp and not args.force:
            try:
                fresh = datetime.fromisoformat(stamp.replace("Z", "+00:00")) > cutoff
            except ValueError:
                pass
        if not fresh:
            selected.append(stock)
    # Process the entire active NSE universe fairly: never-attempted issuers
    # first, then the oldest attempts. No company-specific allowlist or priority.
    selected.sort(key=lambda stock: (
        state_by_symbol.get(stock["symbol"], {}).get("last_attempt_at") is not None,
        state_by_symbol.get(stock["symbol"], {}).get("last_attempt_at") or "",
        stock["symbol"],
    ))
    if args.limit > 0:
        selected = selected[:args.limit]

    print(f"Active NSE symbols: {len(stocks)}; selected for refresh: {len(selected)}")
    output_path = os.environ.get("GITHUB_OUTPUT")
    if output_path:
        with open(output_path, "a", encoding="utf-8") as output_file:
            output_file.write(f"batch_selected={len(selected)}\n")
    run_id = mdlib.start_run(client, "company_financials")
    total_written = 0
    successes = 0
    failures = 0
    nse_consecutive_failures = 0
    try:
        for index, stock in enumerate(selected, 1):
            symbol = stock["symbol"]
            attempted = datetime.now(timezone.utc).isoformat()
            try:
                print(f"[{index}/{len(selected)}] Starting {symbol}", flush=True)
                save_analyst_target(client, symbol)
                rows = []
                yahoo_errors = []
                nse_note = None
                if nse_consecutive_failures >= NSE_MAX_CONSECUTIVE_FAILURES:
                    nse_note = "NSE skipped for this run after repeated outages; Yahoo used"
                    print(f"  {symbol}: {nse_note}", flush=True)
                else:
                    print(f"  {symbol}: fetching NSE Integrated Filing XBRL first (up to {NSE_REQUEST_TIMEOUT_SECONDS}s)", flush=True)
                    try:
                        with request_deadline(NSE_REQUEST_TIMEOUT_SECONDS):
                            nse_rows, nse_error = fetch_nse_annual_statements(
                                symbol, stock.get("company_name") or symbol, os.environ.get("NSE_COOKIE", "")
                            )
                        rows.extend(nse_rows)
                        nse_note = nse_error
                        if nse_rows:
                            nse_consecutive_failures = 0
                        elif is_nse_outage(nse_error):
                            nse_consecutive_failures += 1
                        print(f"  {symbol}: NSE XBRL returned {len(nse_rows)} statement-period rows", flush=True)
                    except Exception as exc:
                        nse_note = f"NSE XBRL: {type(exc).__name__}: {str(exc)[:180]}"
                        nse_consecutive_failures += 1
                        print(f"  {symbol}: NSE XBRL skipped: {type(exc).__name__}: {str(exc)[:120]}", flush=True)

                # Fill each missing statement/frequency category independently.
                # An NSE income row must not prevent Yahoo from supplying an
                # absent balance sheet, cash flow, or annual/quarterly category.
                covered = {(row["statement"], row["period_type"]) for row in rows}
                missing = {(statement, period_type) for statement, period_type, _ in STATEMENTS} - covered
                if missing:
                    print(f"  {symbol}: NSE coverage {len(covered)}/6 categories; Yahoo checking missing categories", flush=True)
                    yahoo_rows, yahoo_errors = fetch_symbol(symbol)
                    fallback_rows = [
                        row for row in yahoo_rows
                        if (row["statement"], row["period_type"]) in missing
                    ]
                    rows = missing_statement_fallback(rows, fallback_rows)
                    print(f"  {symbol}: Yahoo supplied {len(fallback_rows)} rows for missing categories", flush=True)
                else:
                    print(f"  {symbol}: NSE supplied all six statement/frequency categories; Yahoo not needed", flush=True)
                # Add canonical classifications without modifying raw provider values.
                for row in rows:
                    row['normalized_data'] = normalize_statement_row(row)
                    row['normalization_version'] = SCHEMA_VERSION
                written = 0
                for offset in range(0, len(rows), 100):
                    batch = rows[offset:offset + 100]
                    result = client.table("company_financial_statements").upsert(
                        batch, on_conflict="symbol,statement,period_type,basis,period_end"
                    ).execute()
                    written += len(result.data or batch)
                # Status reflects the data obtained. NSE outages are diagnostic
                # notes only and never downgrade a symbol that Yahoo served.
                status = determine_refresh_status(written, yahoo_errors, nse_note)
                error_parts = list(yahoo_errors)
                if nse_note:
                    error_parts.append(f"NSE note: {nse_note}")
                error_text = "; ".join(error_parts)[:1000] if error_parts else None
                state_update = {
                    "symbol": symbol,
                    "last_attempt_at": attempted,
                    "provider": ", ".join(sorted({row.get("provider", PROVIDER) for row in rows})) or PROVIDER,
                    "status": status,
                    "statements_written": written,
                    "error": error_text,
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }
                # Keep the last known successful timestamp when a later retry
                # returns no data; an unsuccessful attempt must not erase it.
                if written:
                    state_update["last_success_at"] = datetime.now(timezone.utc).isoformat()
                client.table("company_financial_refresh_state").upsert(
                    state_update, on_conflict="symbol"
                ).execute()
                total_written += written
                successes += 1 if written else 0
                failures += 1 if status in ("partial", "error") else 0
                print(f"[{index}/{len(selected)}] {symbol}: {written} periods; {status}", flush=True)
            except Exception as exc:
                failures += 1
                client.table("company_financial_refresh_state").upsert({
                    "symbol": symbol, "last_attempt_at": attempted, "provider": PROVIDER,
                    "status": "error", "error": f"{type(exc).__name__}: {str(exc)[:900]}",
                    "updated_at": datetime.now(timezone.utc).isoformat(),
                }, on_conflict="symbol").execute()
                print(f"[{index}/{len(selected)}] {symbol}: ERROR {type(exc).__name__}: {exc}", flush=True)
            if args.sleep > 0:
                time.sleep(args.sleep)

        mdlib.record_freshness(
            client, "company_financial_statements", PROVIDER, "delayed",
            rows=total_written, symbols=successes,
            notes=f"Attempted {len(selected)} active NSE equity/SME symbols (ETFs and indices excluded); failures/no-data are tracked separately. NSE Integrated Filing XBRL primary; Yahoo Finance fallback."
        )
        mdlib.finish_run(client, run_id, "success", total_written)
    except Exception as exc:
        mdlib.finish_run(client, run_id, "failed", total_written, exc)
        raise
    print(f"Completed: {successes} symbols with data, {failures} failed, {total_written} statement-period rows written.")


if __name__ == "__main__":
    main()
