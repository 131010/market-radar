"""Cross-check normalised annual financials against Screener consolidated statements.

Screener values are in INR crore. NSE XBRL values are stored in absolute INR,
so comparisons are converted to crore only when the normalised payload explicitly
identifies its value unit as INR. No unit is inferred from provider_native data.
"""
import io
import json
import re
import sys
import time

import pandas as pd
import requests

sys.path.insert(0, "scripts")
import mdlib

PERIOD_END = "2026-03-31"
SCREENER_PERIOD = "Mar 2026"
TOLERANCE_CRORE = 2.0
RELATIVE_TOLERANCE = 0.015
COMPANIES = [
    ("RELIANCE", "Reliance Industries"),
    ("TCS", "Tata Consultancy Services"),
    ("INFY", "Infosys"),
    ("HDFCBANK", "HDFC Bank"),
    ("ICICIBANK", "ICICI Bank"),
    ("SBIN", "State Bank of India"),
    ("ITC", "ITC"),
    ("LT", "Larsen & Toubro"),
    ("BHARTIARTL", "Bharti Airtel"),
    ("MARUTI", "Maruti Suzuki"),
    ("ASIANPAINT", "Asian Paints"),
    ("SUNPHARMA", "Sun Pharma"),
    ("HINDUNILVR", "Hindustan Unilever"),
    ("KOTAKBANK", "Kotak Mahindra Bank"),
    ("POWERGRID", "Power Grid Corporation"),
]

CHECKS = {
    "balance_sheet": {
        "share_capital": ("Equity Capital",),
        "reserves": ("Reserves",),
        "total_assets": ("Total Assets",),
    },
    "income": {
        "profit_before_tax": ("Profit before tax", "Profit Before Tax"),
        "profit_after_tax": ("Net Profit", "Profit After Tax"),
    },
    "cash_flow": {
        "operating_cash_flow": ("Cash from Operating Activity",),
        "investing_cash_flow": ("Cash from Investing Activity",),
        "financing_cash_flow": ("Cash from Financing Activity",),
        "net_change_in_cash": ("Net Cash Flow",),
    },
}


def norm_label(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).lower()).strip()


def number(value):
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    raw = str(value).strip().replace(",", "").replace("₹", "")
    if raw in ("", "-", "—", "–", "nan", "None"):
        return None
    negative = raw.startswith("(") and raw.endswith(")")
    raw = raw.strip("() ").replace("%", "")
    match = re.search(r"-?\d+(?:\.\d+)?", raw)
    if not match:
        return None
    result = float(match.group(0))
    return -abs(result) if negative else result


def screener_tables(symbol, basis):
    suffix = "consolidated/" if basis == "nse_consolidated" else ""
    url = f"https://www.screener.in/company/{symbol}/{suffix}"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
        "Accept": "text/html,application/xhtml+xml",
        "Accept-Language": "en-US,en;q=0.9",
    }
    response = requests.get(url, headers=headers, timeout=30)
    if response.status_code in (403, 429):
        # Screener may rate-limit generic CI egress; retry with a browser-like
        # TLS fingerprint using curl_cffi, already installed with yfinance.
        from curl_cffi import requests as browser_requests
        response = browser_requests.get(url, headers=headers, timeout=30, impersonate="chrome")
    response.raise_for_status()
    tables = pd.read_html(io.StringIO(response.text), displayed_only=False)
    extracted = {}
    for statement, metric_map in CHECKS.items():
        for df in tables:
            if df.empty or len(df.columns) < 2:
                continue
            columns = list(df.columns)
            flattened_columns = [str(col).lower() for col in columns]
            # Screener pages also contain quarterly tables with a Mar 2026
            # column. Require a long annual history (Mar 2015 + Mar 2026) so
            # quarterly March values can never be compared with annual rows.
            has_annual_history = (
                any("mar 2015" in col or "mar 2016" in col for col in flattened_columns)
                and any(SCREENER_PERIOD.lower() in col for col in flattened_columns)
            )
            if not has_annual_history:
                continue
            date_index = next((i for i, col in enumerate(columns)
                               if SCREENER_PERIOD.lower() in str(col).lower()), None)
            if date_index is None:
                continue
            labels = [norm_label(x) for x in df.iloc[:, 0].tolist()]
            wanted = {norm_label(alias) for aliases in metric_map.values() for alias in aliases}
            if not wanted.intersection(labels):
                continue
            values = {}
            for metric, aliases in metric_map.items():
                for alias in aliases:
                    target = norm_label(alias)
                    for row_index, label in enumerate(labels):
                        if label == target:
                            values[metric] = number(df.iloc[row_index, date_index])
                            break
                    if metric in values:
                        break
            if values:
                extracted[statement] = values
                break
    return url, extracted


def db_rows(client, symbol):
    rows = []
    start = 0
    while True:
        page = (client.table("company_financial_statements")
                .select("symbol,statement,period_type,basis,period_end,currency,unit,provider,normalized_data")
                .eq("symbol", symbol).eq("period_type", "annual")
                .eq("period_end", PERIOD_END)
                .range(start, start + 99).execute().data or [])
        rows.extend(page)
        if len(page) < 100:
            break
        start += 100
    # Prefer explicitly consolidated NSE filings; never silently compare a
    # standalone filing with Screener's consolidated figures.
    best_selected, best_basis = {}, None
    for basis in ("nse_consolidated", "nse_standalone"):
        selected = {}
        for row in rows:
            if row.get("basis") == basis:
                selected[row["statement"]] = row
        if len(selected) > len(best_selected):
            best_selected, best_basis = selected, basis
        if len(selected) == len(CHECKS):
            return selected, basis
    return best_selected, best_basis


def main():
    client = mdlib.supabase_client()
    report = {
        "period_end": PERIOD_END,
        "screener_period": SCREENER_PERIOD,
        "unit": "INR crore",
        "tolerance": {"absolute_crore": TOLERANCE_CRORE, "relative": RELATIVE_TOLERANCE},
        "companies": [],
    }
    for symbol, name in COMPANIES:
        item = {"symbol": symbol, "company": name, "checks": [], "status": "FAIL"}
        try:
            stored, basis = db_rows(client, symbol)
            if not basis:
                raise ValueError("No annual NSE consolidated or standalone rows for the validation period")
            item["basis"] = basis
            url, screener = screener_tables(symbol, basis)
            item["screener_url"] = url
            for statement, metrics in CHECKS.items():
                if statement not in screener:
                    item["checks"].append({"statement": statement, "status": "MISSING_SCREENER_TABLE"})
                    continue
                row = stored.get(statement)
                if not row:
                    item["checks"].append({"statement": statement, "status": "MISSING_CONSOLIDATED_NSE_ROW"})
                    continue
                normalized = row.get("normalized_data") or {}
                if normalized.get("value_unit") != "INR":
                    item["checks"].append({"statement": statement, "status": "UNSUPPORTED_OR_UNKNOWN_UNIT",
                                           "source_unit": normalized.get("value_unit")})
                    continue
                source_metrics = normalized.get("metrics") or {}
                for metric, aliases in metrics.items():
                    expected = screener[statement].get(metric)
                    actual_raw = source_metrics.get(metric)
                    # Screener aggregates modern Ind AS "Other Equity" under
                    # its historical "Reserves" line. Use it only when a
                    # separate reserves metric is absent; never sum both.
                    if metric == "reserves" and actual_raw is None:
                        actual_raw = source_metrics.get("other_equity")
                    if expected is None or actual_raw is None:
                        item["checks"].append({"statement": statement, "metric": metric,
                                               "status": "MISSING_VALUE", "screener": expected,
                                               "normalised_present": actual_raw is not None})
                        continue
                    actual = float(actual_raw) / 10_000_000
                    allowed = max(TOLERANCE_CRORE, abs(expected) * RELATIVE_TOLERANCE)
                    delta = abs(actual - expected)
                    item["checks"].append({
                        "statement": statement, "metric": metric,
                        "screener_crore": expected, "normalised_crore": round(actual, 4),
                        "absolute_difference_crore": round(delta, 4),
                        "tolerance_crore": round(allowed, 4),
                        "status": "PASS" if delta <= allowed else "MISMATCH",
                    })
            valid = [c for c in item["checks"] if c.get("status") in ("PASS", "MISMATCH")]
            item["status"] = "PASS" if valid and len(valid) == sum(
                1 for c in item["checks"] if c.get("status") == "PASS"
            ) and all(c.get("status") == "PASS" for c in item["checks"]) else "FAIL"
        except Exception as exc:
            item["error"] = f"{type(exc).__name__}: {str(exc)[:300]}"
        report["companies"].append(item)
        print(json.dumps(item, ensure_ascii=False), flush=True)
        time.sleep(1)
    passed = sum(1 for x in report["companies"] if x["status"] == "PASS")
    comparable = [
        x for x in report["companies"]
        if len(x["checks"]) == sum(len(v) for v in CHECKS.values())
        and all(c.get("status") in ("PASS", "MISMATCH") for c in x["checks"])
    ]
    mismatch_companies = sum(
        1 for x in comparable if any(c.get("status") == "MISMATCH" for c in x["checks"])
    )
    not_comparable = len(report["companies"]) - len(comparable)
    report["summary"] = {
        "companies_attempted": len(report["companies"]),
        "companies_tested": len(comparable),
        "companies_passed": passed,
        "companies_with_mismatches": mismatch_companies,
        "companies_not_comparable": not_comparable,
        "status": "PASS" if passed >= 10 and mismatch_companies == 0 else "FAIL",
    }
    report_json = json.dumps(report, ensure_ascii=False, indent=2)
    with open("screener-financial-validation-report.json", "w", encoding="utf-8") as handle:
        handle.write(report_json + "\n")
    print("SCREENER_VALIDATION_REPORT=" + json.dumps(report, ensure_ascii=False), flush=True)
    summary = report["summary"]
    with open(__import__("os").environ.get("GITHUB_STEP_SUMMARY", "/dev/null"), "a", encoding="utf-8") as handle:
        handle.write(f"## Screener validation: {summary['status']}\n\n")
        handle.write(f"- Companies passed: {summary['companies_passed']} / {summary['companies_tested']} comparable\n")
        handle.write(f"- Companies not comparable: {summary['companies_not_comparable']}\n")
        handle.write(f"- Period: {PERIOD_END} (Screener {SCREENER_PERIOD})\n")
        handle.write("- Unit: INR crore; absolute tolerance ₹2 crore or 1.5%, whichever is higher.\n")
    if report["summary"]["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
