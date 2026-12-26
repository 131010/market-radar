"""Tag existing Yahoo rows with their verified reporting currency. Safe to re-run."""
import argparse
import time

import yfinance as yf

import mdlib
from refresh_company_financials import VERIFIED_INR_UNIT, reporting_currency

TABLE = "company_financial_statements"


def pending(query):
    return query.eq("basis", "provider_default").eq("unit", "provider_native").eq("currency", "INR")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="", help="comma-separated; empty means all pending")
    args = parser.parse_args()
    client = mdlib.supabase_client()
    symbols = {s.strip().upper() for s in args.symbols.split(",") if s.strip()}
    start = 0
    while not args.symbols:
        page = pending(client.table(TABLE).select("symbol")).order("id").range(start, start + 999).execute().data or []
        symbols.update(row["symbol"] for row in page)
        if len(page) < 1000:
            break
        start += 1000
    counts = {"inr": 0, "other": 0, "unknown": 0}
    for index, symbol in enumerate(sorted(symbols), 1):
        currency = reporting_currency(yf.Ticker(symbol + ".NS"))
        if currency:
            change = {"unit": VERIFIED_INR_UNIT} if currency == "INR" else {"currency": currency}
            pending(client.table(TABLE).update(change).eq("symbol", symbol)).execute()
        counts["unknown" if not currency else "inr" if currency == "INR" else "other"] += 1
        print(f"[{index}/{len(symbols)}] {symbol}: {currency or 'unknown'}", flush=True)
        time.sleep(0.5)
    print(f"Done: {counts}")


if __name__ == "__main__":
    main()
