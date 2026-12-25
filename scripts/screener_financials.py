"""Read public financial statement tables from Screener.in as a last-resort fallback.

Screener reports statement values in INR crore. Convert monetary values to
absolute INR before writing them to the shared statement schema; per-share EPS
is kept in INR/share. We deliberately do not infer standalone/consolidated
basis or manufacture quarterly cash-flow figures.
"""
from calendar import monthrange
from datetime import datetime, timezone
from io import StringIO
import re

import pandas as pd
import requests

PROVIDER = "Screener.in"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
TIMEOUT_SECONDS = 25
CRORE_TO_INR = 10_000_000
PERIOD_RE = re.compile(
    r"^(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+(20\d{2})$",
    re.IGNORECASE,
)

# Screener's public summary tables expose aggregate statement lines. Preserve
# those exact aggregates and never pretend they are more granular XBRL fields.
INCOME_LABELS = {
    "sales": "Revenue",
    "expenses": "Total Expenses",
    "operating profit": "Operating Profit",
    "other income": "Other Income",
    "interest": "Finance Costs",
    "depreciation": "Depreciation",
    "profit before tax": "Profit Before Tax",
    "net profit": "Profit After Tax",
    "profit after tax": "Profit After Tax",
    "eps in rs": "Basic EPS",
}
BALANCE_LABELS = {
    "equity capital": "Equity Capital",
    "reserves": "Reserves",
    "borrowings": "Total Borrowings",
    "other liabilities": "Other Liabilities",
    # Screener's "Total Liabilities" is the balancing total of equity plus
    # liabilities. Keep the correct meaning rather than mislabel it as debt.
    "total liabilities": "Total Equity and Liabilities",
    "fixed assets": "Fixed Assets",
    "cwip": "Capital Work in Progress",
    "investments": "Investments",
    "other assets": "Other Assets",
    "total assets": "Total Assets",
}
CASH_FLOW_LABELS = {
    "cash from operating activity": "Operating Cash Flow",
    "cash from investing activity": "Investing Cash Flow",
    "cash from financing activity": "Financing Cash Flow",
    "net cash flow": "Net Change in Cash",
    "free cash flow": "Free Cash Flow",
}


def clean_label(value):
    text = str(value if value is not None else "").replace(chr(160), " ").strip()
    text = re.sub(r"\s*\+\s*$", "", text)
    return re.sub(r"\s+", " ", text).strip().casefold()


def parse_period(value):
    match = PERIOD_RE.match(str(value or "").strip())
    if not match:
        return None
    month = datetime.strptime(match.group(1).title(), "%b").month
    year = int(match.group(2))
    return f"{year:04d}-{month:02d}-{monthrange(year, month)[1]:02d}", month


def parse_number(value):
    if value is None:
        return None
    text = str(value).strip().replace(",", "").replace("₹", "")
    if not text or text.casefold() in {"nan", "none", "-", "—", "n/a"}:
        return None
    if "%" in text or re.search(r"[a-zA-Z]", text):
        return None
    negative = text.startswith("(") and text.endswith(")")
    if negative:
        text = text[1:-1].strip()
    try:
        number = float(text)
    except (TypeError, ValueError):
        return None
    if negative:
        number = -abs(number)
    return number


def table_records(table):
    if table.empty or len(table.columns) < 2:
        return {}, []
    label_column = table.columns[0]
    period_columns = []
    for column in table.columns[1:]:
        parsed = parse_period(column)
        if parsed:
            period_columns.append((column, parsed[0], parsed[1]))
    if not period_columns:
        return {}, []
    values = {}
    for _, row in table.iterrows():
        label = clean_label(row.get(label_column))
        if not label:
            continue
        for column, period_end, month in period_columns:
            number = parse_number(row.get(column))
            if number is not None:
                values.setdefault((label, period_end, month), number)
    return values, period_columns


def parse_screener_html(html, symbol, fetched_at=None):
    """Convert recognised Screener tables to shared financial statement rows."""
    if not html or not str(html).strip():
        raise ValueError("Screener returned an empty company page")
    try:
        tables = pd.read_html(StringIO(str(html)))
    except (ValueError, ImportError) as exc:
        raise ValueError(f"Screener financial tables could not be parsed: {exc}") from exc

    fetched_at = fetched_at or datetime.now(timezone.utc).isoformat()
    source_url = f"https://www.screener.in/company/{symbol}/"
    rows = []
    found = set()

    def add_table(table, statement, label_map, period_selector):
        values, period_columns = table_records(table)
        if not values:
            return
        by_period = {}
        for (label, period_end, month), value in values.items():
            display_label = label_map.get(label)
            if not display_label:
                continue
            period_type = period_selector(month)
            if not period_type:
                continue
            # EPS is INR/share; every other mapped Screener amount is INR crore.
            converted = value if display_label == "Basic EPS" else value * CRORE_TO_INR
            by_period.setdefault((period_end, period_type), {})[display_label] = converted
        for (period_end, period_type), data in by_period.items():
            if not data:
                continue
            rows.append({
                "symbol": symbol,
                "statement": statement,
                "period_type": period_type,
                "basis": "provider_default",
                "period_end": period_end,
                "currency": "INR",
                "unit": "absolute INR from Screener.in (₹ Crore converted to INR; EPS INR/share)",
                "data": data,
                "provider": PROVIDER,
                "source_url": source_url,
                "fetched_at": fetched_at,
            })
            found.add((statement, period_type))

    for table in tables:
        values, period_columns = table_records(table)
        if not values:
            continue
        labels = {label for label, _, _ in values}
        if {"sales", "net profit"}.issubset(labels) or {"sales", "profit after tax"}.issubset(labels):
            # Quarterly table: multiple months in a year or any non-March period.
            months = {month for _, _, month in period_columns}
            is_quarterly = len(months) > 1 or any(month != 3 for month in months)
            period_type = "quarterly" if is_quarterly else "annual"
            add_table(table, "income", INCOME_LABELS, lambda _month, p=period_type: p)
        elif {"equity capital", "reserves", "total liabilities", "total assets"}.issubset(labels):
            add_table(table, "balance_sheet", BALANCE_LABELS,
                      lambda month: "annual" if month == 3 else "quarterly")
        elif {"cash from operating activity", "cash from investing activity",
              "cash from financing activity"}.issubset(labels):
            add_table(table, "cash_flow", CASH_FLOW_LABELS,
                      lambda month: "annual" if month == 3 else "quarterly")

    if not rows:
        raise ValueError("Screener page loaded but no supported financial statement tables were found")
    # Deterministic order; upsert key handles duplicate periods from the page.
    rows.sort(key=lambda row: (row["statement"], row["period_type"], row["period_end"]))
    return rows


def fetch_screener_statements(symbol, session=None, timeout=TIMEOUT_SECONDS):
    """Fetch one public Screener company page and parse its financial tables."""
    session = session or requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "en-IN,en;q=0.9",
    })
    url = f"https://www.screener.in/company/{symbol}/"
    response = session.get(url, timeout=timeout)
    if response.status_code != 200:
        raise RuntimeError(f"Screener HTTP {response.status_code} for {symbol}")
    return parse_screener_html(response.text, symbol)
