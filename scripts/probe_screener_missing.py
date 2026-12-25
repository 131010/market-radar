"""Read-only coverage probe for Screener pages of NSE securities missing statement rows."""
import re
import time
import io
import pandas as pd
import requests
from bs4 import BeautifulSoup
from curl_cffi import requests as browser_requests

SYMBOLS = ["AARADHYA", "AARNAV", "AJPACK", "ABH", "MEHTAHITEC", "RELIANCE"]
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    "Accept": "text/html,application/xhtml+xml",
    "Accept-Language": "en-US,en;q=0.9",
}

def main():
    api = "https://india-market-radar.hanshulrao789.workers.dev/company-financials"
    for period_type in ("annual", "quarterly", "half_yearly"):
        try:
            api_response = requests.get(api, params={"symbol": "AARADHYA", "statement": "income", "period_type": period_type}, headers=HEADERS, timeout=20)
            payload = api_response.json() if api_response.ok else {}
            print("FINANCIAL API PERIOD PROBE", {
                "period_type": period_type, "status": api_response.status_code,
                "statement_rows": len(payload.get("statements", [])) if isinstance(payload, dict) else None,
                "error": payload.get("error") if isinstance(payload, dict) else None,
            }, flush=True)
        except Exception as exc:
            print("FINANCIAL API PERIOD PROBE FAILED", period_type, type(exc).__name__, str(exc)[:160], flush=True)
    for symbol in SYMBOLS:
        url = f"https://www.screener.in/company/{symbol}/"
        try:
            response = requests.get(url, headers=HEADERS, timeout=25)
            if response.status_code in (403, 429):
                response = browser_requests.get(url, headers=HEADERS, timeout=25, impersonate="chrome")
            title = re.search(r"<title[^>]*>(.*?)</title>", response.text, re.I | re.S)
            try:
                tables = pd.read_html(io.StringIO(response.text), displayed_only=False) if response.ok else []
            except Exception as exc:
                tables = []
                parse_error = f"{type(exc).__name__}: {str(exc)[:160]}"
            else:
                parse_error = None
            soup = BeautifulSoup(response.text, "html.parser")
            section_summary = []
            for section in soup.select("section"):
                heading = section.find(["h2", "h3"])
                table = section.find("table")
                if heading and table:
                    section_summary.append({"id": section.get("id"), "heading": heading.get_text(" ", strip=True)})
            summary = []
            for table in tables[:15]:
                if table.empty or len(table.columns) < 2:
                    continue
                labels = [str(value) for value in table.iloc[:, 0].head(8).tolist()]
                columns = [str(value) for value in table.columns[:8]]
                summary.append({"rows": len(table), "columns": columns, "sample_labels": labels})
            if symbol in ("AARADHYA", "AARNAV") and len(tables) >= 9:
                for table_index in (1, 2, 7, 8):
                    table = tables[table_index]
                    print("SCREENER FINANCIAL TABLE", {
                        "symbol": symbol, "table_index": table_index,
                        "columns": [str(value) for value in table.columns],
                        "rows": table.fillna("").to_dict("records"),
                    }, flush=True)
            print("SCREENER PROBE", {
                "symbol": symbol, "status": response.status_code, "url": response.url,
                "bytes": len(response.content), "title": title.group(1)[:140] if title else None,
                "tables": len(tables), "sections": section_summary, "table_summary": summary, "parse_error": parse_error,
            }, flush=True)
        except Exception as exc:
            print("SCREENER PROBE FAILED", symbol, type(exc).__name__, str(exc)[:200], flush=True)
        time.sleep(1)

if __name__ == "__main__":
    main()
