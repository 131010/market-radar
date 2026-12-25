"""Read-only smoke test for the NSE Integrated Filing XBRL connection."""
import os
import sys
from collections import Counter

from scripts.nse_financials import fetch_nse_annual_statements


def main():
    cookie = os.environ.get("NSE_COOKIE", "")
    rows, error = fetch_nse_annual_statements(
        "RELIANCE", "Reliance Industries Limited", cookie
    )
    if error:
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
