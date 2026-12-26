"""Tag existing Yahoo rows with their verified reporting currency. Safe to re-run."""
import argparse
import time

import yfinance as yf

import mdlib
from refresh_company_financials import VERIFIED_INR_UNIT, reporting_currency

TABLE = "company_financial_statements"
PENDING_PAGE_SIZE = 200
MIN_PENDING_PAGE_SIZE = 25
MAX_QUERY_RETRIES = 5


def pending(query):
    return query.eq("basis", "provider_default").eq("unit", "provider_native").eq("currency", "INR")


def is_statement_timeout(exc):
    text = str(exc).lower()
    return "57014" in text or "statement timeout" in text or "canceling statement" in text


def fetch_pending_symbols(client):
    """Keyset-page pending rows by symbol; avoid the expensive full-table id sort.

    A symbol may have many statement-period rows. We only need its name, so
    advancing with symbol > last_symbol safely deduplicates the result while
    ensuring every pending issuer is visited.
    """
    symbols = set()
    cursor = None
    page_size = PENDING_PAGE_SIZE

    while True:
        for attempt in range(MAX_QUERY_RETRIES):
            query = pending(client.table(TABLE).select("symbol"))
            if cursor:
                query = query.gt("symbol", cursor)
            try:
                page = query.order("symbol").limit(page_size).execute().data or []
                break
            except Exception as exc:
                if not is_statement_timeout(exc) or page_size <= MIN_PENDING_PAGE_SIZE:
                    raise RuntimeError(
                        f"Could not scan pending reporting-currency rows after "
                        f"{attempt + 1} attempts (page_size={page_size}): {exc}"
                    ) from exc
                page_size = max(MIN_PENDING_PAGE_SIZE, page_size // 2)
                delay = min(2 ** (attempt + 1), 30)
                print(
                    f"Pending-symbol query timed out; reducing page size to "
                    f"{page_size} and retrying in {delay}s",
                    flush=True,
                )
                time.sleep(delay)
        else:
            raise RuntimeError("Pending-symbol query exhausted its retry budget")

        if not page:
            break

        page_symbols = [row["symbol"] for row in page if row.get("symbol")]
        symbols.update(page_symbols)
        next_cursor = page_symbols[-1] if page_symbols else None
        print(
            f"Scanned {len(symbols)} pending symbols"
            + (f" (through {next_cursor})" if next_cursor else ""),
            flush=True,
        )
        if not next_cursor or next_cursor == cursor:
            break
        cursor = next_cursor

    return symbols


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="", help="comma-separated; empty means all pending")
    args = parser.parse_args()
    client = mdlib.supabase_client()
    symbols = {s.strip().upper() for s in args.symbols.split(",") if s.strip()}
    if not args.symbols:
        symbols = fetch_pending_symbols(client)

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
