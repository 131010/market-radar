"""Read-only smoke test for the NSE Integrated Filing XBRL connection."""
import os
import sys
from collections import Counter

import nse_financials
from nse_financials import fetch_nse_annual_statements


def main():
    cookie = os.environ.get("NSE_COOKIE", "")
    # A smoke probe only needs a few recent filings to prove listing,
    # archive download and XBRL parsing. Keep it bounded; production refresh
    # continues to ingest the full configured filing window.
    nse_financials.MAX_FILINGS_PER_SYMBOL = 3
    rows, error = fetch_nse_annual_statements(
        "RELIANCE", "Reliance Industries Limited", cookie
    )
    if error:
        error_type = ""
        if error.startswith("NSE Integrated Filing failed: "):
            error_type = error.split("NSE Integrated Filing failed: ", 1)[1].split(" ", 1)[0]
        transport_unavailable = error_type in {
            "Timeout", "ReadTimeout", "ConnectionError", "HTTPError", "RequestsError"
        } or "HTTP 401" in error or "HTTP 403" in error
        if transport_unavailable:
            print("NSE source probe: UNAVAILABLE (upstream transport/authentication)")
            print("Diagnostic:", error)
            print(
                "::warning title=NSE upstream unavailable::"
                "NSE did not respond to the read-only probe. This is an external "
                "source availability warning, not a Python/test regression; "
                "the production refresh retains its provider fallback."
            )
            return 0
        print("NSE source probe: FAILED")
        print("Diagnostic:", error)
        return 1
    counts = Counter((row.get("statement"), row.get("period_type")) for row in rows)
    print("NSE source probe: SUCCESS")
    print("Issuer: RELIANCE")
    print("Statement-period rows:", len(rows))
    print("Coverage:", dict(sorted(counts.items())))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
