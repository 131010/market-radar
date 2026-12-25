"""Probe NSE Integrated Filing on both legacy and current hosts using Chrome TLS impersonation."""
import json
import os
from curl_cffi import requests

COOKIE = str(os.environ.get("NSE_COOKIE") or "").replace("\r", "").replace("\n", "").strip()
HEADERS = {
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "en-US,en;q=0.9",
    "X-Requested-With": "XMLHttpRequest",
}
if COOKIE:
    HEADERS["Cookie"] = COOKIE

PARAMS = {
    "type": "Integrated Filing- Financials",
    "symbol": "RELIANCE",
    "index": "equities",
    "period_ended": "all",
    "page": 1,
    "size": 20,
}

def main():
    for host in ("https://www.nseindia.in", "https://www.nseindia.com"):
        print("HOST", host)
        session = requests.Session(impersonate="chrome")
        session.headers.update(HEADERS)
        for label, url, params in (
            ("homepage", host + "/", None),
            ("filing_page", host + "/companies-listing/corporate-integrated-filing", None),
            ("integrated_api", host + "/api/integrated-filing-results", PARAMS),
        ):
            try:
                response = session.get(url, params=params, timeout=18, allow_redirects=True)
                content_type = response.headers.get("Content-Type", "")
                detail = f"HTTP {response.status_code}; type={content_type}; bytes={len(response.content)}"
                if label == "integrated_api" and response.ok:
                    try:
                        payload = response.json()
                        data = payload.get("data") if isinstance(payload, dict) else None
                        detail += f"; keys={sorted(payload.keys()) if isinstance(payload, dict) else type(payload).__name__}; filings={len(data) if isinstance(data, list) else 'no data array'}"
                        if isinstance(data, list) and data:
                            detail += f"; first_filing_keys={sorted(data[0].keys())[:20]}"
                    except (ValueError, json.JSONDecodeError):
                        detail += "; response was not JSON"
                print(label, detail)
            except Exception as exc:
                response = getattr(exc, "response", None)
                print(label, f"FAILED {type(exc).__name__}; status={getattr(response, 'status_code', None)}; detail={str(exc)[:180]}")
        session.close()

if __name__ == "__main__":
    main()
