"""Read-only probe: how far back does BSE result-announcement history go per company?

Purpose
-------
The BSE pilot (scripts/bse_financials.py) only looks at the last 7 days. A
historical loader needs three answers first, none of which can be assumed:

1. What date span does the announcements API accept in one request?
   (--calibrate tests one company across growing windows.)
2. For a sample of companies, how many fiscal years of "Result" announcements
   with an attachment can actually be discovered?
3. Does the API throttle or block this runner when walking back many windows?

This script performs GET requests only. It never writes to Supabase. Request
volume is capped, requests are paced, and the run stops after repeated
consecutive failures instead of hammering the source.

Fiscal-year bucketing uses the dissemination date (Indian FY: Apr-Mar, labelled
by the March year-end). It is a discovery metric, not a reporting-period
classifier; period classification belongs to the later parse stage.
"""
import argparse
import json
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

import requests

try:
    from scripts.diagnose_bse_financials import API_URL, HEADERS, TIMEOUT, _safe_attachment_url
except ModuleNotFoundError:
    from diagnose_bse_financials import API_URL, HEADERS, TIMEOUT, _safe_attachment_url

PAGE_SIZE = 50
MAX_FAILURES_IN_A_ROW = 3
DEFAULT_MAX_REQUESTS = 150
CALIBRATION_WINDOWS = (7, 30, 90, 180, 365)


class BudgetExhausted(Exception):
    """Raised when the per-run request cap is reached."""


class RequestBudget:
    def __init__(self, max_requests):
        self.max_requests = max_requests
        self.used = 0
        self.failures_in_a_row = 0

    def spend(self):
        if self.used >= self.max_requests:
            raise BudgetExhausted(f"request cap of {self.max_requests} reached")
        self.used += 1

    def ok(self):
        self.failures_in_a_row = 0

    def failed(self):
        self.failures_in_a_row += 1
        return self.failures_in_a_row >= MAX_FAILURES_IN_A_ROW


def date_windows(start, end, window_days):
    """Yield (from, to) inclusive windows covering [start, end], newest first."""
    if window_days < 1:
        raise ValueError("window_days must be >= 1")
    cursor = end
    while cursor >= start:
        window_start = max(start, cursor - timedelta(days=window_days - 1))
        yield window_start, cursor
        cursor = window_start - timedelta(days=1)


def fiscal_year(value):
    """Indian fiscal year label (year of the March year-end) for a date."""
    return value.year + 1 if value.month >= 4 else value.year


def parse_dissemination_date(text):
    text = str(text or "").strip()
    for candidate in (text[:19], text[:10]):
        for fmt in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.strptime(candidate, fmt).date()
            except ValueError:
                continue
    return None


def _payload_rows(response):
    try:
        payload = response.json()
    except ValueError as exc:
        preview = " ".join((getattr(response, "text", "") or "").split())[:160]
        raise RuntimeError(f"BSE API did not return JSON (preview={preview!r})") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("Table"), list):
        keys = list(payload)[:12] if isinstance(payload, dict) else type(payload).__name__
        raise RuntimeError(f"Unexpected BSE JSON shape; keys={keys}")
    total = None
    table1 = payload.get("Table1") or []
    if table1 and isinstance(table1[0], dict):
        try:
            total = int(table1[0].get("ROWCNT") or table1[0].get("rowcnt"))
        except (TypeError, ValueError):
            total = None
    return [row for row in payload["Table"] if isinstance(row, dict)], total


def fetch_window(session, scrip, start, end, budget, sleep=1.0, max_pages=20):
    """Fetch every page of Result announcements for one scrip and one window.

    Returns (records, reported_total). Raises on request/shape errors so the
    caller can apply its circuit breaker.
    """
    records, page, reported_total = [], 1, None
    while page <= max_pages:
        budget.spend()
        params = {
            "pageno": page, "strCat": "Result",
            "strPrevDate": start.strftime("%Y%m%d"), "strScrip": str(scrip),
            "strSearch": "P", "strToDate": end.strftime("%Y%m%d"),
            "strType": "C", "subcategory": "-1",
        }
        response = session.get(API_URL, params=params, headers=HEADERS, timeout=TIMEOUT)
        response.raise_for_status()
        rows, total = _payload_rows(response)
        if page == 1:
            reported_total = total
        for row in rows:
            filename = str(row.get("ATTACHMENTNAME") or "").strip()
            records.append({
                "scrip": str(row.get("SCRIP_CD") or scrip),
                "company": str(row.get("SLONGNAME") or ""),
                "subject": str(row.get("HEADLINE") or row.get("NEWSSUB") or "")[:200],
                "date": str(row.get("DissemDT") or row.get("NEWS_DT") or ""),
                "news_id": str(row.get("NEWSID") or ""),
                "attachment": filename or None,
                "attachment_url": _safe_attachment_url(filename),
            })
        if not rows or (reported_total is not None and page * PAGE_SIZE >= reported_total) or len(rows) < PAGE_SIZE:
            break
        page += 1
        if sleep:
            time.sleep(sleep)
    return records, reported_total


def dedupe(records):
    seen, unique = set(), []
    for record in records:
        key = record["news_id"] or (record["scrip"], record["date"], record["subject"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(record)
    return unique


def summarize(records):
    """Per-scrip discovery summary from raw announcement records."""
    by_scrip = defaultdict(list)
    for record in dedupe(records):
        by_scrip[record["scrip"]].append(record)
    summary = {}
    for scrip, items in sorted(by_scrip.items()):
        dated = [(parse_dissemination_date(i["date"]), i) for i in items]
        dates = sorted(d for d, _ in dated if d)
        per_fy = defaultdict(lambda: {"announcements": 0, "with_attachment": 0})
        for when, item in dated:
            if not when:
                continue
            bucket = per_fy[fiscal_year(when)]
            bucket["announcements"] += 1
            bucket["with_attachment"] += 1 if item["attachment_url"] else 0
        covered = sorted(fy for fy, v in per_fy.items() if v["with_attachment"])
        summary[scrip] = {
            "company": next((i["company"] for i in items if i["company"]), ""),
            "announcements": len(items),
            "earliest": dates[0].isoformat() if dates else None,
            "latest": dates[-1].isoformat() if dates else None,
            "fiscal_years_with_attachment": covered,
            "fiscal_year_count": len(covered),
            "per_fiscal_year": {str(fy): per_fy[fy] for fy in sorted(per_fy)},
        }
    return summary


def calibrate(session, scrip, today, budget, sleep=1.0):
    """Learn the API's real span limit: compare row counts for growing windows."""
    results = []
    for days in CALIBRATION_WINDOWS:
        start = today - timedelta(days=days - 1)
        try:
            records, total = fetch_window(session, scrip, start, today, budget, sleep=sleep, max_pages=3)
            results.append({"window_days": days, "rows_seen": len(dedupe(records)),
                            "reported_total": total, "error": None})
        except BudgetExhausted:
            raise
        except Exception as exc:
            results.append({"window_days": days, "rows_seen": None, "reported_total": None,
                            "error": f"{type(exc).__name__}: {str(exc)[:160]}"})
        if sleep:
            time.sleep(sleep)
    return results


def probe_scrip(session, scrip, today, years, window_days, budget, sleep=1.0):
    """Walk back `years` years in windows. Stops early on repeated failures."""
    start = today - timedelta(days=int(365.25 * years))
    records, errors, windows = [], [], 0
    for window_start, window_end in date_windows(start, today, window_days):
        windows += 1
        try:
            window_records, _ = fetch_window(session, scrip, window_start, window_end, budget, sleep=sleep)
            records.extend(window_records)
            budget.ok()
        except BudgetExhausted:
            errors.append("request budget exhausted")
            break
        except Exception as exc:
            errors.append(f"{window_start}..{window_end}: {type(exc).__name__}: {str(exc)[:160]}")
            if budget.failed():
                errors.append("stopped: repeated consecutive failures (possible throttling/blocking)")
                break
        if sleep:
            time.sleep(sleep)
    return records, {"windows_attempted": windows, "errors": errors}


def load_sample_from_db(count):
    """Pick BSE codes of active equities that list on BSE (read-only)."""
    try:
        from scripts import mdlib
    except ModuleNotFoundError:
        import mdlib
    client = mdlib.supabase_client()
    rows = (client.table("stocks").select("symbol,bse_code")
            .eq("active", True).eq("security_type", "equity")
            .not_.is_("bse_code", "null").order("symbol").range(0, 4999).execute().data or [])
    codes = [r["bse_code"] for r in rows if str(r.get("bse_code") or "").isdigit()]
    step = max(1, len(codes) // max(1, count))
    return codes[::step][:count]


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--scrips", default="", help="comma-separated numeric BSE scrip codes")
    parser.add_argument("--sample-from-db", type=int, default=0, help="read N evenly spaced bse_codes from Supabase")
    parser.add_argument("--years", type=int, default=6)
    parser.add_argument("--window-days", type=int, default=90)
    parser.add_argument("--calibrate", action="store_true", help="test API span limits on the first scrip")
    parser.add_argument("--max-requests", type=int, default=DEFAULT_MAX_REQUESTS)
    parser.add_argument("--sleep", type=float, default=1.0)
    args = parser.parse_args()

    scrips = [s.strip() for s in args.scrips.split(",") if s.strip().isdigit()]
    if args.sample_from_db:
        scrips.extend(c for c in load_sample_from_db(args.sample_from_db) if c not in scrips)
    if not scrips:
        parser.error("provide --scrips and/or --sample-from-db")

    today = datetime.now(timezone.utc).date()
    budget = RequestBudget(args.max_requests)
    report = {"checked_at": datetime.now(timezone.utc).isoformat(), "database_writes": 0}
    with requests.Session() as session:
        if args.calibrate:
            report["calibration"] = {"scrip": scrips[0], "windows": calibrate(session, scrips[0], today, budget, args.sleep)}
        else:
            all_records, diagnostics = [], {}
            for scrip in scrips:
                if budget.used >= budget.max_requests:
                    diagnostics[scrip] = {"errors": ["skipped: request budget exhausted"], "windows_attempted": 0}
                    continue
                records, info = probe_scrip(session, scrip, today, args.years, args.window_days, budget, args.sleep)
                all_records.extend(records)
                diagnostics[scrip] = info
            summary = summarize(all_records)
            report["companies"] = summary
            report["diagnostics"] = diagnostics
            report["companies_probed"] = len(scrips)
            report["companies_with_5_plus_fiscal_years"] = sum(1 for v in summary.values() if v["fiscal_year_count"] >= 5)
    report["requests_used"] = budget.used
    print(json.dumps(report, indent=2, default=str))
    try:
        from scripts import mdlib
    except ModuleNotFoundError:
        import mdlib
    lines = ["### BSE historical probe (read-only)", f"- requests used: {budget.used}/{budget.max_requests}"]
    if "calibration" in report:
        for w in report["calibration"]["windows"]:
            lines.append(f"- window {w['window_days']}d: rows={w['rows_seen']} total={w['reported_total']} error={w['error']}")
    else:
        lines.append(f"- companies probed: {report['companies_probed']}; with 5+ fiscal years of attachments: {report['companies_with_5_plus_fiscal_years']}")
        for scrip, v in report["companies"].items():
            lines.append(f"- {scrip} {v['company']}: {v['fiscal_year_count']} FYs ({v['earliest']}..{v['latest']})")
    mdlib.write_summary("\n".join(lines))


if __name__ == "__main__":
    main()
