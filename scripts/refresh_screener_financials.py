#!/usr/bin/env python3
"""Fill missing NSE company statement periods from Screener.in, without overwriting exchange rows.

Screener values are reported in INR crore. The page API currently accepts only
annual/quarterly period_type values; half-yearly income rows are stored in the
quarterly transport bucket with normalized_data.reporting_frequency="half_yearly".
The UI and coverage audit use that explicit metadata so they are never labelled
as quarterly results.
"""
from __future__ import annotations

import argparse
import io
import re
import sys
import time
from datetime import datetime, timezone
from calendar import monthrange
from collections import defaultdict

import pandas as pd
import requests
from bs4 import BeautifulSoup

try:
    from .financial_normalization import normalize_statement_row, SCHEMA_VERSION
except ImportError:
    from financial_normalization import normalize_statement_row, SCHEMA_VERSION

BASE_URL = "https://www.screener.in/company/{symbol}/{suffix}"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)
HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
    "Referer": "https://www.screener.in/",
}
CONFLICT_KEY = "symbol,statement,period_type,basis,period_end"
BATCH_SIZE = 100


def clean_label(value):
    label = str(value or "").replace("\xa0", " ").strip()
    label = re.sub(r"\s*\+$", "", label)
    label = re.sub(r"\s+", " ", label)
    return label.strip()


def normalize_data_label(label):
    """Give ambiguous Screener labels explicit canonical aliases."""
    value = clean_label(label)
    key = re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()
    if value.lower().strip() in {"tax %", "tax rate", "tax rate %"}:
        return "Tax Rate for Calculations"
    if key == "total liabilities":
        # Screener's balancing total includes equity capital and reserves.
        return "Total Equity and Liabilities"
    if key == "tax":
        return "Tax Provision"
    if key == "opm":
        return "OPM"
    if key.startswith("sales growth"):
        return "Sales Growth"
    if key.startswith("cfo ebitda"):
        return "CFO/EBITDA"
    if key.startswith("dividend payout"):
        return "Dividend Payout %"
    return value


def parse_number(value):
    if value is None or pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        number = float(value)
        return number if number == number else None
    text = str(value).strip().replace(",", "").replace("₹", "").replace("%", "")
    if text.lower() in {"", "-", "—", "–", "nan", "none", "n/a"}:
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    text = text.replace("x", "").strip()
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    return -number if negative else number


def parse_period_label(value):
    text = str(value or "").strip()
    if not re.fullmatch(r"[A-Za-z]{3,9}\s+\d{4}", text):
        return None
    parsed = None
    for fmt in ("%b %Y", "%B %Y"):
        try:
            parsed = datetime.strptime(text, fmt)
            break
        except ValueError:
            pass
    if parsed is None:
        return None
    last_day = monthrange(parsed.year, parsed.month)[1]
    return {
        "year": parsed.year,
        "month": parsed.month,
        "period_end": f"{parsed.year:04d}-{parsed.month:02d}-{last_day:02d}",
        "label": text,
    }


def _section_kind(section_id, heading):
    sid = str(section_id or "").strip().lower()
    title = str(heading or "").strip().lower()
    if sid == "quarters" or "quarterly results" in title or "half yearly results" in title:
        frequency = "half_yearly" if "half" in title else "quarterly"
        return "income", "quarterly", frequency
    if sid == "profit-loss" or "profit & loss" in title or "profit and loss" in title:
        return "income", "annual", "annual"
    if sid == "balance-sheet" or "balance sheet" in title:
        return "balance_sheet", None, None
    if sid == "cash-flow" or "cash flow" in title:
        return "cash_flow", None, None
    return None, None, None


def _minimum_content(statement, metrics):
    keys = set(metrics)
    if statement == "income":
        return len(keys) >= 3 and bool(keys & {"revenue", "operating_profit", "profit_before_tax", "profit_after_tax"})
    if statement == "balance_sheet":
        return len(keys) >= 3 and bool(keys & {"total_assets", "total_liabilities"})
    if statement == "cash_flow":
        return len(keys) >= 2 and bool(keys & {"operating_cash_flow", "net_change_in_cash"})
    return False


def rows_from_section(symbol, section_id, heading, table, basis, source_url, fetched_at):
    statement, fixed_period_type, frequency = _section_kind(section_id, heading)
    if not statement or table is None or table.empty or len(table.columns) < 2:
        return []

    rows = []
    for column in list(table.columns)[1:]:
        period = parse_period_label(column)
        if not period:
            continue
        if fixed_period_type:
            period_type = fixed_period_type
            reporting_frequency = frequency
        else:
            period_type = "annual" if period["month"] == 3 else "quarterly"
            reporting_frequency = period_type

        data = {}
        for _, source_row in table.iterrows():
            label = clean_label(source_row.iloc[0])
            if not label:
                continue
            normalized_label = normalize_data_label(label)
            value = parse_number(source_row[column])
            if value is not None:
                data[normalized_label] = value

        if not data:
            continue
        normalized = normalize_statement_row({
            "statement": statement,
            "currency": "INR",
            "unit": "INR crore",
            "data": data,
        })
        metrics = normalized.get("metrics") or {}
        if not _minimum_content(statement, metrics):
            continue

        normalized["reporting_frequency"] = reporting_frequency
        normalized["source_provider"] = "Screener.in"
        normalized["source_url"] = source_url
        normalized["source_section"] = str(heading or section_id)

        rows.append({
            "symbol": symbol,
            "statement": statement,
            # Half-yearly is explicitly tagged in normalized_data because the
            # existing read API currently accepts only annual/quarterly.
            "period_type": period_type,
            "basis": basis,
            "period_end": period["period_end"],
            "currency": "INR",
            "unit": "INR crore",
            "provider": "Screener.in",
            "source_url": source_url,
            "fetched_at": fetched_at,
            "data": data,
            "normalized_data": normalized,
            "normalization_version": SCHEMA_VERSION,
        })
    return rows


def parse_screener_html(symbol, html, basis="screener_standalone", source_url=None, fetched_at=None):
    soup = BeautifulSoup(html, "html.parser")
    fetched_at = fetched_at or datetime.now(timezone.utc).isoformat()
    source_url = source_url or BASE_URL.format(
        symbol=symbol, suffix="consolidated/" if "consolidated" in basis else ""
    )
    output = []
    found_sections = []
    for section in soup.select("section"):
        heading_node = section.find(["h2", "h3"])
        table_node = section.find("table")
        if not heading_node or not table_node:
            continue
        heading = heading_node.get_text(" ", strip=True)
        statement, _, _ = _section_kind(section.get("id"), heading)
        if not statement:
            continue
        found_sections.append(heading)
        try:
            frames = pd.read_html(io.StringIO(str(table_node)), displayed_only=False)
        except (ValueError, ImportError):
            continue
        if not frames:
            continue
        output.extend(rows_from_section(
            symbol, section.get("id"), heading, frames[0], basis, source_url, fetched_at
        ))
    return output, found_sections


def _get_page(session, symbol, consolidated=False, timeout=10):
    suffix = "consolidated/" if consolidated else ""
    url = BASE_URL.format(symbol=symbol, suffix=suffix)
    response = session.get(url, headers=HEADERS, timeout=(8, timeout))
    return response, url


def _existing_period_key(row):
    nd = row.get("normalized_data") or {}
    frequency = nd.get("reporting_frequency") or row.get("period_type")
    return (
        row.get("symbol"), row.get("statement"), row.get("period_type"),
        row.get("period_end"), frequency,
    )

def _period_identity_key(row):
    # Database uniqueness does not include reporting_frequency. This key is
    # used to protect an existing exchange period even if Screener calls it
    # half-yearly and the exchange row is tagged quarterly.
    return (
        row.get("symbol"), row.get("statement"),
        row.get("period_type"), row.get("period_end"),
    )


def _is_exchange_provider(provider):
    text = str(provider or "").lower()
    return "nse" in text or "bse" in text


def _state_provider(existing, provider):
    values = {part.strip() for part in str(existing or "").split(",") if part.strip()}
    values.add(provider)
    return ", ".join(sorted(values))


def process_company(client, stock, state, existing_rows, session, delay=1.0):
    symbol = stock["symbol"]
    existing_basis = [str(row.get("basis") or "") for row in existing_rows]
    use_consolidated = any("consolidated" in value.lower() for value in existing_basis)
    basis = "screener_consolidated" if use_consolidated else "screener_standalone"

    fetched_at = datetime.now(timezone.utc).isoformat()
    try:
        response, url = _get_page(session, symbol, consolidated=use_consolidated)
        if response.status_code in (403, 429):
            time.sleep(2)
            response, url = _get_page(session, symbol, consolidated=use_consolidated)
        if use_consolidated and (response.status_code == 404 or not response.ok):
            response, url = _get_page(session, symbol, consolidated=False)
            basis = "screener_standalone"
    except Exception as exc:
        error = f"Screener.in request failed: {type(exc).__name__}: {str(exc)[:220]}"
        update = {
            "symbol": symbol, "status": "error", "last_attempt_at": fetched_at,
            "provider": _state_provider(state.get("provider"), "Screener.in"),
            "statements_written": 0, "error": error,
        }
        client.table("company_financial_refresh_state").upsert(update, on_conflict="symbol").execute()
        return {
            "symbol": symbol, "status": "error", "rows_written": 0,
            "error": error, "last_attempt_at": fetched_at,
            "last_success_at": state.get("last_success_at"), "provider": update["provider"],
        }
    if not response.ok:
        error = f"Screener.in returned HTTP {response.status_code} for {url}"
        update = {
            "symbol": symbol, "status": "error", "last_attempt_at": fetched_at,
            "provider": _state_provider(state.get("provider"), "Screener.in"),
            "statements_written": 0, "error": error,
        }
        client.table("company_financial_refresh_state").upsert(update, on_conflict="symbol").execute()
        return {
            "symbol": symbol, "status": "error", "rows_written": 0,
            "error": error, "last_attempt_at": fetched_at,
            "last_success_at": state.get("last_success_at"), "provider": update["provider"],
        }

    new_rows, found_sections = parse_screener_html(
        symbol, response.text, basis=basis, source_url=url, fetched_at=fetched_at
    )
    if use_consolidated and not new_rows:
        response, url = _get_page(session, symbol, consolidated=False)
        if response.ok:
            basis = "screener_standalone"
            new_rows, found_sections = parse_screener_html(
                symbol, response.text, basis=basis, source_url=url, fetched_at=fetched_at
            )
    rows_to_write = []
    for row in new_rows:
        key = _existing_period_key(row)
        identity = _period_identity_key(row)
        same_period = [old for old in existing_rows if _period_identity_key(old) == identity]
        # Never replace an exchange filing for the same statement period,
        # even if the frequency metadata differs.
        if any(_is_exchange_provider(old.get("provider")) for old in same_period):
            continue
        same_basis = [old for old in same_period if str(old.get("basis") or "") == str(row.get("basis") or "")]
        if same_basis:
            same_screener = [old for old in same_basis if str(old.get("provider") or "").lower().startswith("screener")]
            # The database conflict key has no reporting_frequency column.
            # Do not overwrite a different-frequency row under that same key.
            if not any(_existing_period_key(old) == key for old in same_screener):
                continue
        rows_to_write.append(row)

    if rows_to_write:
        for start in range(0, len(rows_to_write), BATCH_SIZE):
            client.table("company_financial_statements").upsert(
                rows_to_write[start:start + BATCH_SIZE], on_conflict=CONFLICT_KEY
            ).execute()

    combined = existing_rows + rows_to_write
    try:
        from .audit_financial_coverage import build_ledger
    except ImportError:
        from audit_financial_coverage import build_ledger
    one_company_ledger = build_ledger([stock], [state] if state else [], combined)
    coverage = one_company_ledger["companies"][0]
    missing = coverage.get("missing_categories") or []
    if rows_to_write:
        status = "partial" if missing else "success"
        error = (
            "Screener.in supplied additional statement periods. Still missing core categories: "
            + ", ".join(missing) if missing else None
        )
    elif new_rows:
        status = "partial" if missing else "success"
        error = (
            "Screener.in data was already present or exchange-source periods were retained. "
            + ("Still missing core categories: " + ", ".join(missing) if missing else "")
        )
    else:
        status = "no_data"
        error = (
            "Screener.in page loaded but no usable statement tables/periods were found. "
            "Sections detected: " + (", ".join(found_sections) or "none") +
            ". This remains an unresolved free-source coverage gap."
        )

    now = datetime.now(timezone.utc).isoformat()
    update = {
        "symbol": symbol,
        "status": status,
        "last_attempt_at": now,
        "provider": _state_provider(state.get("provider"), "Screener.in"),
        "statements_written": len(rows_to_write),
        "error": error,
    }
    if rows_to_write:
        update["last_success_at"] = now
    client.table("company_financial_refresh_state").upsert(update, on_conflict="symbol").execute()

    return {
        "symbol": symbol, "status": status, "rows_written": len(rows_to_write),
        "sections": found_sections, "missing": missing, "error": error,
        "last_attempt_at": now, "last_success_at": update.get("last_success_at", state.get("last_success_at")),
        "provider": update["provider"],
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--limit", type=int, default=0, help="0 processes every currently incomplete company")
    parser.add_argument("--delay", type=float, default=1.0, help="seconds between company page requests")
    parser.add_argument("--symbols", default="", help="optional comma-separated symbol allow-list")
    args = parser.parse_args()

    try:
        from .audit_financial_coverage import build_ledger, read_all
        from .mdlib import supabase_client
    except ImportError:
        from audit_financial_coverage import build_ledger, read_all
        from mdlib import supabase_client
    client = supabase_client()
    stocks = read_all(
        client, "stocks", "symbol,company_name,security_type,active,exchange", "symbol"
    )
    stocks = [
        stock for stock in stocks
        if stock.get("active") is True and str(stock.get("exchange") or "").upper() == "NSE"
    ]
    states = read_all(client, "company_financial_refresh_state",
                      "symbol,status,last_success_at,last_attempt_at,error,provider,statements_written", "symbol")
    statements = read_all(client, "company_financial_statements",
                           "id,symbol,statement,period_type,period_end,provider,basis,unit,normalized_data", "id")
    ledger = build_ledger(stocks, states, statements)
    state_by_symbol = {item["symbol"]: item for item in states}
    stock_by_symbol = {item["symbol"]: item for item in stocks}
    rows_by_symbol = defaultdict(list)
    for row in statements:
        rows_by_symbol[row["symbol"]].append(row)

    candidates = [
        item for item in ledger["companies"]
        if item.get("status") in {"partial", "no_data", "error", "not_attempted", "not_available"}
        and item.get("missing_categories")
    ]
    allow = {part.strip().upper() for part in args.symbols.split(",") if part.strip()}
    if allow:
        candidates = [item for item in candidates if item["symbol"].upper() in allow]
    total_candidates = len(candidates)
    if args.limit > 0:
        candidates = candidates[:args.limit]

    print(f"Active NSE companies: {ledger['universe_count']}; incomplete candidates: {total_candidates}; selected: {len(candidates)}")
    session = requests.Session()
    session.headers.update(HEADERS)
    results = []
    for index, item in enumerate(candidates, 1):
        symbol = item["symbol"]
        result = process_company(
            client, stock_by_symbol[symbol], state_by_symbol.get(symbol, {}),
            rows_by_symbol.get(symbol, []), session, delay=args.delay,
        )
        results.append(result)
        print(f"[{index}/{len(candidates)}] {symbol}: {result['status']}; rows={result['rows_written']}; missing={result.get('missing', [])}; error={result.get('error')}", flush=True)
        time.sleep(max(0.0, args.delay))

    counts = defaultdict(int)
    written = 0
    for result in results:
        counts[result["status"]] += 1
        written += result["rows_written"]
    print("SCREENER BACKFILL SUMMARY", {
        "candidates_total": total_candidates,
        "processed": len(results),
        "rows_written": written,
        "statuses": dict(counts),
    })


if __name__ == "__main__":
    main()
