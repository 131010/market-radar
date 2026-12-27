"""Refresh analyst target-price consensus only for active NSE issuers missing valid INR coverage.

Financial statements are never fetched or modified by this script.
"""
import argparse
import time
from datetime import datetime, timezone

import yfinance as yf
import mdlib
from audit_analyst_target_coverage import fetch_all, is_company_security
from refresh_company_financials import analyst_target_row, request_deadline, YAHOO_REQUEST_TIMEOUT_SECONDS

PAGE_SIZE = 500
STATE_WRITE_ATTEMPTS = 5


def upsert_refresh_state(client, payload):
    """Persist progress with retries so one transient PostgREST failure cannot waste a long run."""
    last_error = None
    for attempt in range(1, STATE_WRITE_ATTEMPTS + 1):
        try:
            client.table("analyst_target_refresh_state").upsert(
                payload, on_conflict="symbol"
            ).execute()
            return
        except Exception as exc:
            last_error = exc
            if attempt < STATE_WRITE_ATTEMPTS:
                delay = min(2 ** attempt, 30)
                print(
                    f"  State write retry {attempt}/{STATE_WRITE_ATTEMPTS - 1} "
                    f"after {type(exc).__name__}: {str(exc)[:250]}; waiting {delay}s",
                    flush=True,
                )
                time.sleep(delay)
    raise RuntimeError(
        f"Could not persist refresh state for {payload.get('symbol')} after "
        f"{STATE_WRITE_ATTEMPTS} attempts: {type(last_error).__name__}: {last_error}"
    ) from last_error


def latest_valid_symbols(client, eligible_symbols):
    snapshots = fetch_all(
        client, "analyst_consensus_snapshots",
        "symbol,provider,snapshot_date,captured_at,currency,target_mean,target_estimate_count",
    )
    latest = {}
    for row in snapshots:
        symbol = row.get("symbol")
        if symbol not in eligible_symbols or row.get("provider") != "yahoo":
            continue
        stamp = str(row.get("captured_at") or row.get("snapshot_date") or "")
        if symbol not in latest or stamp > str(latest[symbol].get("captured_at") or latest[symbol].get("snapshot_date") or ""):
            latest[symbol] = row
    valid = set()
    for symbol, row in latest.items():
        try:
            if (float(row.get("target_mean") or 0) > 0
                    and int(row.get("target_estimate_count") or 0) > 0
                    and str(row.get("currency") or "").upper() == "INR"):
                valid.add(symbol)
        except (TypeError, ValueError):
            pass
    return valid


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sleep", type=float, default=1.0,
                        help="seconds between Yahoo requests (default: 1)")
    parser.add_argument("--retry-errors", action="store_true",
                        help="retry symbols previously marked error")
    args = parser.parse_args()

    client = mdlib.supabase_client()
    stocks = fetch_all(
        client, "stocks", "symbol,company_name,security_type,master_source",
        (("eq", ("exchange", "NSE")), ("eq", ("active", True))),
    )
    eligible = [s for s in stocks if is_company_security(s)]
    by_symbol = {s["symbol"]: s for s in eligible}
    valid = latest_valid_symbols(client, set(by_symbol))

    state_rows = fetch_all(
        client, "analyst_target_refresh_state",
        "symbol,status,attempts,last_attempt_at,last_error",
    )
    state_by_symbol = {r["symbol"]: r for r in state_rows}

    missing = sorted(set(by_symbol) - valid)
    new_rows = [
        {"symbol": symbol, "status": "pending", "attempts": 0}
        for symbol in missing if symbol not in state_by_symbol
    ]
    for offset in range(0, len(new_rows), PAGE_SIZE):
        client.table("analyst_target_refresh_state").insert(new_rows[offset:offset + PAGE_SIZE]).execute()

    state_rows = fetch_all(
        client, "analyst_target_refresh_state",
        "symbol,status,attempts,last_attempt_at,last_error",
    )
    pending = [
        r["symbol"] for r in state_rows
        if r["symbol"] in by_symbol and (
            r["status"] == "pending" or (args.retry_errors and r["status"] == "error")
        ) and r["symbol"] not in valid
    ]
    print(f"Eligible active NSE issuers: {len(eligible)}")
    print(f"Already have valid INR target consensus: {len(valid)}")
    print(f"Missing/invalid at start: {len(missing)}")
    print(f"Queued for this run: {len(pending)}", flush=True)

    saved = no_target = errors = 0
    for index, symbol in enumerate(pending, 1):
        now = datetime.now(timezone.utc)
        previous = state_by_symbol.get(symbol, {})
        attempts = int(previous.get("attempts") or 0) + 1
        try:
            print(f"[{index}/{len(pending)}] Fetching {symbol}.NS", flush=True)
            with request_deadline(YAHOO_REQUEST_TIMEOUT_SECONDS):
                info = yf.Ticker(symbol + ".NS").info
            row = analyst_target_row(symbol, info or {}, datetime.now(timezone.utc))
            if row:
                client.table("analyst_consensus_snapshots").upsert(
                    row, on_conflict="provider,symbol,provider_record_key"
                ).execute()
                status, error = "covered", None
                saved += 1
                print(f"  {symbol}: saved INR target ₹{row['target_mean']} ({row['target_estimate_count']} analysts)", flush=True)
            else:
                status, error = "no_target", None
                no_target += 1
                print(f"  {symbol}: Yahoo returned no valid INR target consensus", flush=True)
        except Exception as exc:
            status, error = "error", f"{type(exc).__name__}: {str(exc)[:500]}"
            errors += 1
            print(f"  {symbol}: ERROR {error}", flush=True)

        upsert_refresh_state(client, {
            "symbol": symbol,
            "status": status,
            "attempts": attempts,
            "last_attempt_at": now.isoformat(),
            "last_error": error,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        })
        if args.sleep > 0:
            time.sleep(args.sleep)

    final_state = fetch_all(
        client, "analyst_target_refresh_state", "symbol,status",
    )
    counts = {}
    for row in final_state:
        if row["symbol"] in by_symbol:
            counts[row["status"]] = counts.get(row["status"], 0) + 1
    print("TARGET-ONLY REFRESH SUMMARY")
    print(f"Saved this run: {saved}")
    print(f"No target returned: {no_target}")
    print(f"Request/processing errors: {errors}")
    print(f"Progress states: {counts}")
    print("Financial statements: NOT TOUCHED")


if __name__ == "__main__":
    main()
