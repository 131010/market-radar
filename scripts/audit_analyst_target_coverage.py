"""Audit analyst target-price coverage for the complete active NSE issuer universe.

This is read-only: it does not refresh providers or modify Supabase records.
"""
import csv
import json
import os
from datetime import datetime, timezone

import mdlib

NON_COMPANY_SECURITY_TYPES = {
    "etf", "index", "mutual_fund", "fund", "debt", "bond", "commodity",
}
PAGE_SIZE = 500


def is_company_security(stock):
    source = str(stock.get("master_source") or "").strip().lower()
    security_type = str(stock.get("security_type") or "").strip().lower()
    name = str(stock.get("company_name") or "").strip().lower()
    return not (
        source == "nse_etf"
        or security_type in NON_COMPANY_SECURITY_TYPES
        or name.endswith(" etf")
    )


def fetch_all(client, table, columns, filters=()):
    rows, start = [], 0
    while True:
        query = client.table(table).select(columns)
        for method, args in filters:
            query = getattr(query, method)(*args)
        page = query.order("symbol").range(start, start + PAGE_SIZE - 1).execute().data or []
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        start += PAGE_SIZE


def main():
    client = mdlib.supabase_client()
    stocks = fetch_all(
        client, "stocks",
        "symbol,company_name,security_type,master_source",
        (("eq", ("exchange", "NSE")), ("eq", ("active", True))),
    )
    eligible = [s for s in stocks if is_company_security(s)]
    eligible_by_symbol = {s["symbol"]: s for s in eligible}

    snapshots = fetch_all(
        client, "analyst_consensus_snapshots",
        "symbol,provider,snapshot_date,captured_at,currency,target_mean,target_estimate_count,quality_status",
    )
    latest = {}
    for row in snapshots:
        symbol = row.get("symbol")
        if symbol not in eligible_by_symbol or row.get("provider") != "yahoo":
            continue
        stamp = str(row.get("captured_at") or row.get("snapshot_date") or "")
        if symbol not in latest or stamp > str(latest[symbol].get("captured_at") or latest[symbol].get("snapshot_date") or ""):
            latest[symbol] = row

    covered, missing, invalid = [], [], []
    for symbol, stock in sorted(eligible_by_symbol.items()):
        row = latest.get(symbol)
        valid = False
        if row:
            try:
                valid = (
                    float(row.get("target_mean") or 0) > 0
                    and int(row.get("target_estimate_count") or 0) > 0
                    and str(row.get("currency") or "").upper() == "INR"
                )
            except (TypeError, ValueError):
                valid = False
        item = {
            "symbol": symbol,
            "company_name": stock.get("company_name") or "",
            "target_mean": row.get("target_mean") if row else "",
            "currency": row.get("currency") if row else "",
            "analyst_count": row.get("target_estimate_count") if row else "",
            "snapshot_date": row.get("snapshot_date") if row else "",
            "captured_at": row.get("captured_at") if row else "",
            "quality_status": row.get("quality_status") if row else "",
        }
        if valid:
            covered.append(item)
        elif row:
            invalid.append(item)
            missing.append(item)
        else:
            missing.append(item)

    total = len(eligible)
    summary = {
        "audited_at": datetime.now(timezone.utc).isoformat(),
        "eligible_active_nse_issuers": total,
        "with_valid_inr_target_consensus": len(covered),
        "missing_or_invalid_target_consensus": len(missing),
        "invalid_latest_snapshot": len(invalid),
        "coverage_percent": round(100 * len(covered) / total, 2) if total else 0,
        "note": "Coverage is based on the latest Yahoo snapshot per symbol and requires positive target_mean, positive target_estimate_count, and INR currency. Missing means no qualifying stored snapshot; it does not prove the provider has no target.",
    }
    os.makedirs("analyst-target-audit", exist_ok=True)
    with open("analyst-target-audit/summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2)
    for name, rows in (("covered.csv", covered), ("missing.csv", missing)):
        with open(f"analyst-target-audit/{name}", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list((rows or [{}])[0].keys()))
            writer.writeheader()
            writer.writerows(rows)
    print(json.dumps(summary, indent=2))
    print("Missing/invalid symbols: " + ",".join(x["symbol"] for x in missing))


if __name__ == "__main__":
    main()
