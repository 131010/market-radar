"""Probe which free sources return company financials from GitHub's servers.
Run via the 'Probe financial sources' workflow (manual). Writes a report to the Actions summary; changes nothing."""
import os, time, requests
from datetime import datetime

SYMS = ["TCS", "RELIANCE", "HDFCBANK", "TATASTEEL", "KELLTONTEC"]
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36", "Accept-Language": "en-US,en;q=0.9"}
rows = []
def add(src, what, ok, detail):
    rows.append((src, what, "OK" if ok else "FAIL", str(detail)[:1200]))

def filing_sort_date(item):
    raw = str(item.get("toDate") or item.get("fromDate") or "")
    for fmt in ("%d-%b-%Y", "%d-%B-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt)
        except ValueError:
            pass
    return datetime.min

try:
    import yfinance as yf
    for s in SYMS:
        try:
            t = yf.Ticker(s + ".NS")
            for label, df in (("income annual", t.income_stmt), ("balance annual", t.balance_sheet), ("cashflow annual", t.cashflow), ("income quarterly", t.quarterly_income_stmt)):
                n = 0 if df is None else df.shape[1]
                add("Yahoo", f"{s} {label}", n > 0, f"{n} periods" + (f", {df.columns.min().date()} to {df.columns.max().date()}" if n else ""))
        except Exception as e:
            add("Yahoo", s, False, e)
        time.sleep(1)
except Exception as e:
    add("Yahoo", "import yfinance", False, e)

try:
    se = requests.Session()
    se.headers.update(UA)
    r = se.get("https://www.nseindia.com", timeout=20)
    add("NSE", "homepage", r.ok, r.status_code)
    for s in SYMS[:3]:
        r = se.get("https://www.nseindia.com/api/corporates-financial-results",
                   params={"index": "equities", "symbol": s, "period": "Quarterly"},
                   headers={"Referer": "https://www.nseindia.com/companies-listing/corporate-filings-financial-results"}, timeout=25)
        payload = r.json() if r.ok else None
        if isinstance(payload, list):
            payload.sort(key=filing_sort_date, reverse=True)
        n = len(payload) if isinstance(payload, list) else "-"
        add("NSE", f"{s} financial results", r.ok and n != "-", f"HTTP {r.status_code}, {n} filings; newest={payload[0].get(chr(116)+chr(111)+chr(68)+chr(97)+chr(116)+chr(101)) if isinstance(payload,list) and payload else None}; oldest={payload[-1].get(chr(116)+chr(111)+chr(68)+chr(97)+chr(116)+chr(101)) if isinstance(payload,list) and payload else None}")
        if s == "RELIANCE" and isinstance(payload, list) and payload:
            sample = payload[0]
            safe_fields = {}
            for key, value in sample.items():
                key_lower = str(key).lower()
                if any(token in key_lower for token in ("file", "xbrl", "pdf", "attach", "date", "period", "subject", "result", "url", "broadcast")):
                    safe_fields[str(key)] = str(value)[:240]
            add("NSE", "financial result sample fields", True, safe_fields)
            xbrl_url = sample.get("xbrl")
            if xbrl_url:
                try:
                    x = requests.get(xbrl_url, headers={**UA, "Referer": "https://www.nseindia.com/"}, timeout=25)
                    add("NSE XBRL archive", "download sample", x.ok, f"HTTP {x.status_code}, {len(x.content)} bytes, {x.headers.get(chr(67)+chr(111)+chr(110)+chr(116)+chr(101)+chr(110)+chr(116)+chr(45)+chr(84)+chr(121)+chr(112)+chr(101), chr(117)+chr(110)+chr(107)+chr(110)+chr(111)+chr(119)+chr(110))}")
                    if x.ok and x.content:
                        from nse_xbrl import FilingResult
                        from nse_financials import filing_rows_from_filings
                        filing = FilingResult.from_xbrl(
                            x.content.decode("utf-8-sig", errors="replace"),
                            symbol="RELIANCE", company_name="Reliance Industries Limited",
                            seq_id=str(sample.get("seq_Id") or ""),
                            is_audited=str(sample.get("audited") or "").lower() == "audited",
                            is_consolidated=str(sample.get("consolidated") or "").lower() == "consolidated",
                            xbrl_url=xbrl_url,
                        )
                        parsed_rows = filing_rows_from_filings("RELIANCE", [filing])
                        add("NSE XBRL archive", "parse sample", bool(parsed_rows), f"period_end={getattr(filing, 'period_end', None)}, ytd_end={getattr(filing, 'ytd_end', None)}, rows={len(parsed_rows)}, statements={sorted({row['statement'] for row in parsed_rows})}")
                except Exception as e:
                    add("NSE XBRL archive", "download/parse sample", False, f"{type(e).__name__}: {e}")
except Exception as e:
    add("NSE", "request", False, e)

annual_symbol = "RELIANCE"
if annual_symbol:
    try:
        annual_response = requests.get("https://www.nseindia.com/api/corporates-financial-results",
            params={"index": "equities", "symbol": annual_symbol, "period": "Annual"}, headers={**UA, "Referer": "https://www.nseindia.com/companies-listing/corporate-filings-financial-results"}, timeout=25)
        annual_payload = annual_response.json() if annual_response.ok else None
        if isinstance(annual_payload, list):
            annual_payload.sort(key=filing_sort_date, reverse=True)
        annual_count = len(annual_payload) if isinstance(annual_payload, list) else "-"
        add("NSE", "RELIANCE annual financial results", annual_response.ok and annual_count != "-", f"HTTP {annual_response.status_code}, {annual_count} filings; newest={annual_payload[0].get(chr(116)+chr(111)+chr(68)+chr(97)+chr(116)+chr(101)) if isinstance(annual_payload,list) and annual_payload else None}; oldest={annual_payload[-1].get(chr(116)+chr(111)+chr(68)+chr(97)+chr(116)+chr(101)) if isinstance(annual_payload,list) and annual_payload else None}")
        if isinstance(annual_payload, list) and annual_payload:
            annual_sample = annual_payload[0]
            annual_url = annual_sample.get("xbrl")
            if annual_url:
                annual_xbrl = requests.get(annual_url, headers={**UA, "Referer": "https://www.nseindia.com/"}, timeout=25)
                from nse_xbrl import FilingResult
                from nse_financials import filing_rows_from_filings
                annual_filing = FilingResult.from_xbrl(annual_xbrl.content.decode("utf-8-sig", errors="replace"),
                    symbol="RELIANCE", company_name="Reliance Industries Limited",
                    seq_id=str(annual_sample.get("seq_Id") or ""),
                    is_audited=str(annual_sample.get("audited") or "").lower() == "audited",
                    is_consolidated=str(annual_sample.get("consolidated") or "").lower() == "consolidated", xbrl_url=annual_url)
                annual_rows = filing_rows_from_filings(annual_symbol, [annual_filing]) if annual_xbrl.ok else []
                add("NSE XBRL archive", "annual parse", annual_xbrl.ok and bool(annual_rows),
                    f"HTTP {annual_xbrl.status_code}, bytes={len(annual_xbrl.content)}, rows={len(annual_rows)}, statements={sorted({row['statement'] for row in annual_rows})}, period={annual_sample.get('toDate')}")
    except Exception as e:
        add("NSE", "annual filing probe", False, f"{type(e).__name__}: {e}")
try:
    announcements = se.get("https://www.nseindia.com/api/corporate-announcements",
        params={"index": "equities", "symbol": "RELIANCE"},
        headers={"Referer": "https://www.nseindia.com/market-data/corporate-actions-equity"}, timeout=25)
    announcement_payload = announcements.json() if announcements.ok else None
    announcement_count = len(announcement_payload) if isinstance(announcement_payload, list) else "-"
    add("NSE", "RELIANCE corporate announcements", announcements.ok and announcement_count != "-",
        f"HTTP {announcements.status_code}, {announcement_count} records")
    if isinstance(announcement_payload, list) and announcement_payload:
        candidates = [item for item in announcement_payload
                      if any(term in str(item.get("desc") or "").lower()
                             for term in ("financial result", "integrated filing", "financial statement"))]
        candidates.sort(key=lambda item: str(item.get("sort_date") or ""), reverse=True)
        add("NSE", "financial-related announcement matches", True,
            f"{len(candidates)} records; newest={candidates[0].get('sort_date') if candidates else None}; oldest={candidates[-1].get('sort_date') if candidates else None}")
        if candidates:
            sample_announcement = candidates[0]
            fields = {key: str(value)[:300] for key, value in sample_announcement.items()}
            add("NSE", "newest financial announcement sample", True, fields)
            attachment = sample_announcement.get("attchmntFile")
            if attachment:
                pdf = requests.get(attachment, headers={**UA, "Referer": "https://www.nseindia.com/"}, timeout=25)
                add("NSE", "financial announcement attachment", pdf.ok, f"HTTP {pdf.status_code}, bytes={len(pdf.content)}, type={pdf.headers.get('Content-Type','')}, pdf={pdf.content[:5] == b'%PDF-'}")
                if pdf.ok and pdf.content[:5] == b"%PDF-":
                    from io import BytesIO
                    from pypdf import PdfReader
                    from bse_pdf_statements import extract_statement_pages
                    pages = extract_statement_pages(PdfReader(BytesIO(pdf.content)))
                    add("NSE", "financial PDF statement extraction", bool(pages),
                        [{"page": page["page"], "statement": page["statement"], "basis": page["basis"],
                          "line_items": page["line_item_count"], "mapping_coverage": page["mapping_coverage"],
                          "period_evidence": page["period_evidence"]} for page in pages[:12]])
except Exception as e:
    add("NSE", "corporate announcements", False, f"{type(e).__name__}: {e}")
for name, url in (("homepage", "https://www.bseindia.com/"), ("api host", "https://api.bseindia.com/BseIndiaAPI/api/")):
    try:
        r = requests.get(url, headers=UA, timeout=20)
        add("BSE", name, r.status_code < 400, f"HTTP {r.status_code}")
    except Exception as e:
        add("BSE", name, False, e)

md = "## Financial source probe\n\n| Source | Check | Result | Detail |\n|---|---|---|---|\n" + "\n".join("| " + " | ".join(x) + " |" for x in rows)
print(md)
if os.environ.get("GITHUB_STEP_SUMMARY"):
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as f:
        f.write(md + "\n")
