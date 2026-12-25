"""Build a per-company financial coverage ledger from the existing Supabase records.

This is an audit of existing data only: it does not call NSE/Yahoo or change any
financial statement rows. Every active NSE security is represented, including
ETFs (marked not applicable) and companies that have never been attempted.
"""
import json
import os
import sys
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mdlib  # noqa: E402

PAGE_SIZE = 500
# Core reporting categories used for completeness. Quarterly balance sheets and
# cash flows are retained when available, but are not mandatory because they are
# not consistently published as separate quarterly statements.
EXPECTED = (
    ("income", "annual"),
    ("income", "periodic"),
    ("balance_sheet", "annual"),
    ("cash_flow", "annual"),
)
OPTIONAL = (
    ("balance_sheet", "quarterly"),
    ("cash_flow", "quarterly"),
)
ALL_CATEGORIES = (
    ("income", "annual"),
    ("income", "quarterly"),
    ("income", "half_yearly"),
    ("balance_sheet", "annual"),
    ("balance_sheet", "quarterly"),
    ("cash_flow", "annual"),
    ("cash_flow", "quarterly"),
)
LABELS = {
    ("income", "annual"): "Annual income statement",
    ("income", "periodic"): "Quarterly or half-yearly income statement",
    ("income", "quarterly"): "Quarterly income statement",
    ("income", "half_yearly"): "Half-yearly income statement",
    ("balance_sheet", "annual"): "Annual balance sheet",
    ("balance_sheet", "quarterly"): "Quarterly balance sheet",
    ("cash_flow", "annual"): "Annual cash flow",
    ("cash_flow", "quarterly"): "Quarterly cash flow",
}


def read_all(client, table, columns, order_column):
    rows, last_value = [], None
    while True:
        query = client.table(table).select(columns)
        if last_value is not None:
            query = query.gt(order_column, last_value)
        page = (
            query.order(order_column).range(0, PAGE_SIZE - 1).execute().data or []
        )
        rows.extend(page)
        if len(page) < PAGE_SIZE:
            return rows
        last_value = page[-1][order_column]

def build_ledger(stocks, states, statement_rows):
    state_by_symbol = {r["symbol"]: r for r in states if r.get("symbol")}
    coverage = defaultdict(lambda: defaultdict(list))
    providers_by_symbol = defaultdict(set)
    for row in statement_rows:
        symbol = row.get("symbol")
        key = (row.get("statement"), row.get("period_type"))
        normalized = row.get("normalized_data") or {}
        if row.get("statement") == "income" and normalized.get("reporting_frequency") == "half_yearly":
            key = ("income", "half_yearly")
        if symbol and key in ALL_CATEGORIES:
            coverage[symbol][key].append(row.get("period_end"))
            if row.get("provider"):
                providers_by_symbol[symbol].add(str(row["provider"]))

    companies, counts = [], defaultdict(int)
    for stock in stocks:
        symbol = stock.get("symbol")
        if not symbol:
            continue
        security_type = str(stock.get("security_type") or "").lower()
        company_name = str(stock.get("company_name") or "")
        is_fund = security_type in {"etf", "index", "mutual_fund", "fund"}
        # NSE rights-entitlement symbols (for example, WCART-RE) are temporary
        # trading entitlements, not operating issuers with financial statements.
        is_rights_entitlement = (
            str(symbol).upper().endswith("-RE")
            or company_name.strip().upper().endswith("-RE")
            or "RIGHTS ENTITLEMENT" in company_name.upper()
        )
        state = state_by_symbol.get(symbol, {})
        available = coverage[symbol]
        periodic_income = bool(available.get(("income", "quarterly")) or available.get(("income", "half_yearly")))
        present = [
            key for key in EXPECTED
            if (periodic_income if key == ("income", "periodic") else bool(available.get(key)))
        ]
        missing = [
            key for key in EXPECTED
            if not (periodic_income if key == ("income", "periodic") else bool(available.get(key)))
        ]
        optional_missing = [key for key in OPTIONAL if not available.get(key)]
        periods = {
            key[0] + "_" + key[1]: {
                "count": len(available.get(key, [])),
                "latest_period_end": max((x for x in available.get(key, []) if x), default=None),
            }
            for key in ALL_CATEGORIES
        }
        periodic_dates = [
            x for category in (("income", "quarterly"), ("income", "half_yearly"))
            for x in available.get(category, []) if x
        ]
        periods["income_periodic"] = {
            "count": len(periodic_dates),
            "latest_period_end": max(periodic_dates, default=None),
        }
        last_status = str(state.get("status") or "").lower()
        error = (state.get("error") or "").strip()
        if is_fund:
            status = "not_applicable"
            reason = "This is an ETF/fund/index, not an operating company; company financial statements are not applicable."
        elif is_rights_entitlement:
            status = "not_applicable"
            reason = "This is a rights entitlement security, not an operating issuer; company financial statements are not applicable."
        elif len(present) == len(EXPECTED):
            status = "covered"
            quarterly_count = len(available.get(("income", "quarterly"), []))
            half_yearly_count = len(available.get(("income", "half_yearly"), []))
            if half_yearly_count and not quarterly_count:
                periodic_label = "half-yearly income"
            elif quarterly_count and half_yearly_count:
                periodic_label = "quarterly and half-yearly income"
            else:
                periodic_label = "quarterly income"
            reason = "All 4 core statement categories have stored data: annual income, " + periodic_label + ", annual balance sheet and annual cash flow."
            if half_yearly_count and not quarterly_count:
                reason += " The company reports half-yearly results; no separate quarterly income series is present in the available source."
            if optional_missing:
                reason += " Quarterly balance sheet/cash-flow statements are not consistently supplied as separate quarterly filings; missing optional categories: " + ", ".join(LABELS[k] for k in optional_missing) + "."
            if last_status in {"partial", "error"} and error:
                reason += " The latest refresh had an error, but previously stored statements remain available."
        elif present:
            status = "partial"
            missing_labels = [LABELS[k] for k in missing]
            reason = "Stored data exists for " + str(len(present)) + " of 4 core categories. No rows are currently stored for: " + ", ".join(missing_labels) + "."
            if error:
                reason += " Latest provider diagnostic: " + error[:700]
            elif last_status == "no_data":
                reason += " The latest provider attempt returned no additional rows for those categories."
            else:
                reason += " The configured NSE XBRL and Yahoo fallback ingestion did not store usable rows for these categories."
            if "screener.in" not in str(state.get("provider") or "").lower() and "screener" not in error.lower():
                reason += " The Screener.in last-resort fallback has not yet been attempted for this company."
            reason += " This is an unresolved source-coverage gap, not proof that the company has not filed accounts."
        elif not state:
            status = "not_attempted"
            reason = "No refresh attempt is recorded yet; this company remains in the unprocessed coverage queue."
        elif last_status == "no_data" and "skipped for this run after repeated outages" in error.lower():
            status = "error"
            reason = "The NSE Integrated Filing source was unavailable from the refresh runner, so NSE was skipped for this run; the Yahoo Finance fallback returned no statement rows. This is an unresolved provider-access gap, not evidence that the company has not filed accounts. Diagnostic: " + error[:600]
            if "screener.in" not in str(state.get("provider") or "").lower() and "screener" not in error.lower():
                reason += " The Screener.in last-resort fallback has not yet been attempted."
        elif last_status == "no_data" and "screener.in" not in str(state.get("provider") or "").lower() and "screener" not in error.lower():
            status = "not_available"
            reason = error[:700] if error else "The previous NSE XBRL and Yahoo Finance attempt returned no statement rows."
            reason += " The Screener.in last-resort fallback has not yet been attempted, so the absence of financial data is not confirmed."
        elif last_status == "no_data":
            status = "no_data"
            reason = error[:900] if error else "The latest NSE XBRL, Yahoo Finance and Screener.in checks returned no reportable statement rows. This does not prove that the company has never filed accounts."
        elif last_status in {"error", "partial"}:
            status = last_status
            reason = error[:900] if error else "The latest provider refresh failed before any usable statement rows were stored."
        else:
            status = "not_available"
            reason = error[:900] if error else "No statement rows are stored and the refresh state does not contain a more specific provider reason."
        counts[status] += 1
        companies.append({
            "symbol": symbol,
            "company_name": stock.get("company_name") or symbol,
            "security_type": security_type or "unspecified",
            "status": status,
            "reason": reason,
            "categories_available": len(present),
            "categories_expected": len(EXPECTED),
            "optional_categories_available": len(OPTIONAL) - len(optional_missing),
            "optional_categories_expected": len(OPTIONAL),
            "missing_categories": [k[0] + "_" + k[1] for k in missing],
            "missing_optional_categories": [k[0] + "_" + k[1] for k in optional_missing],
            "periods": periods,
            "last_attempt_at": state.get("last_attempt_at"),
            "last_success_at": state.get("last_success_at"),
            "provider": ", ".join(sorted(providers_by_symbol.get(symbol, set()))) or None,
            "attempted_providers": state.get("provider"),
            "refresh_status": last_status or None,
            "statements_written": state.get("statements_written"),
        })
    companies.sort(key=lambda x: (x["company_name"].casefold(), x["symbol"]))
    return {
        "schema_version": 1,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "universe_count": len(companies),
        "summary": dict(counts),
        "expected_categories": [k[0] + "_" + k[1] for k in EXPECTED],
        "optional_categories": [k[0] + "_" + k[1] for k in OPTIONAL],
        "companies": companies,
    }


def main():
    client = mdlib.supabase_client()
    stocks = read_all(
        client, "stocks",
        "symbol,company_name,security_type,active,exchange",
        "symbol",
    )
    stocks = [
        r for r in stocks
        if r.get("active") is True and str(r.get("exchange") or "").upper() == "NSE"
    ]
    states = read_all(
        client, "company_financial_refresh_state",
        "symbol,status,error,last_attempt_at,last_success_at,provider,statements_written",
        "symbol",
    )
    statement_rows = read_all(
        client, "company_financial_statements",
        "id,symbol,statement,period_type,period_end,provider,basis,unit,normalized_data",
        "id",
    )
    ledger = build_ledger(stocks, states, statement_rows)
    output = Path(os.environ.get("FINANCIAL_COVERAGE_OUTPUT", "financial_coverage.json"))
    output.write_text(json.dumps(ledger, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("Financial coverage audit")
    print("Active NSE securities:", ledger["universe_count"])
    print("Coverage statuses:", json.dumps(ledger["summary"], sort_keys=True))
    print("Output:", output)


if __name__ == "__main__":
    main()
