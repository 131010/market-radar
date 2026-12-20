#!/usr/bin/env python3
"""Read-only feasibility probe for IPO data sources.

GET requests only. No database access, no secrets, no writes except the JSON report in
ipo/probe-results/. Every section is isolated so one failing source cannot stop the others.
"""
import csv
import io
import json
import os
import platform
import re
import time
import traceback
import urllib.robotparser
import datetime as dt
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

ID_UA = "Mozilla/5.0 (compatible; MarketRadarFeasibilityProbe/1.0; read-only; owner=131010)"
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
OUT_DIR = os.path.join("ipo", "probe-results")


# ----------------------------------------------------------------- helpers
def snip(s, n=300):
    return re.sub(r"\s+", " ", s or "").strip()[:n]


def fetch(url, ua=ID_UA, headers=None, session=None, timeout=30):
    h = {"User-Agent": ua, "Accept": "*/*", "Accept-Language": "en-US,en;q=0.9"}
    if headers:
        h.update(headers)
    t0 = time.time()
    try:
        r = (session or requests).get(url, headers=h, timeout=timeout, allow_redirects=True)
        return r, None, round(time.time() - t0, 2)
    except Exception as e:  # noqa: BLE001
        return None, f"{type(e).__name__}: {str(e)[:250]}", round(time.time() - t0, 2)


BLOCK = re.compile(r"just a moment|cf-chl|challenge-platform|access denied|captcha|"
                   r"request unsuccessful|incapsula|pardon our interruption", re.I)


def meta(r, err, secs, head=0):
    if err:
        return {"error": err, "secs": secs}
    ct = r.headers.get("content-type", "")
    textual = any(k in ct for k in ("text", "json", "html", "xml"))
    m = {"status": r.status_code, "final_url": r.url, "content_type": ct,
         "bytes": len(r.content), "secs": secs, "server": r.headers.get("server"),
         "blocked_marker": bool(BLOCK.search(r.text[:30000])) if textual else False}
    if head and textual:
        m["head"] = snip(r.text, head)
    return m


def robots(base, test_paths):
    url = base.rstrip("/") + "/robots.txt"
    r, err, secs = fetch(url)
    out = {"url": url, **meta(r, err, secs)}
    if r is not None and r.status_code == 200 and "html" not in r.headers.get("content-type", ""):
        txt = r.text
        out["text"] = txt[:2500]
        rp = urllib.robotparser.RobotFileParser()
        rp.parse(txt.splitlines())
        out["allowed_for_*"] = {p: rp.can_fetch("*", base.rstrip("/") + p) for p in test_paths}
        out["crawl_delay"] = rp.crawl_delay("*")
    elif r is not None:
        out["note"] = "no usable robots.txt (non-200 or HTML response)"
    return out


LEGAL_LINK = re.compile(r"terms|disclaim|privacy|conditions|legal|copyright|policy", re.I)
SCAN = re.compile(r"scrap|crawl|spider|\brobot|automat|\bbots?\b|reproduc|redistribut|republish|"
                  r"re-publish|commercial|copyright|permission|prohibit|terms of (use|service)|"
                  r"\bapi\b|data feed|licen[cs]e", re.I)


def scan_text(txt, limit=12, width=170):
    hits, last_end = [], -1
    for m in SCAN.finditer(txt):
        if m.start() < last_end:
            continue
        s, e = max(0, m.start() - width), min(len(txt), m.end() + width)
        hits.append(snip(txt[s:e], 2 * width + 30))
        last_end = e
        if len(hits) >= limit:
            break
    return hits


def legal_probe(home_url, extra_urls=(), max_pages=5):
    res = {}
    r, err, secs = fetch(home_url)
    res["home"] = meta(r, err, secs)
    urls = list(extra_urls)
    if r is not None and r.status_code == 200:
        host = urlparse(home_url).netloc.replace("www.", "")
        for a in BeautifulSoup(r.text, "lxml").find_all("a", href=True):
            if LEGAL_LINK.search(a.get_text(" ", strip=True) + " " + a["href"]):
                u = urljoin(home_url, a["href"]).split("#")[0]
                if host in urlparse(u).netloc and u not in urls:
                    urls.append(u)
    res["legal_urls_found"] = urls[:12]
    res["pages"] = []
    for u in urls[:max_pages]:
        r, err, secs = fetch(u)
        p = {"url": u, **meta(r, err, secs)}
        if r is not None and r.status_code == 200:
            text = BeautifulSoup(r.text, "lxml").get_text(" ", strip=True)
            p["text_chars"] = len(text)
            p["keyword_contexts"] = scan_text(text)
        res["pages"].append(p)
    return res


def describe(obj, depth=0):
    """Compact structural description of parsed JSON."""
    if isinstance(obj, list):
        d = {"type": "list", "len": len(obj)}
        if obj and depth < 2:
            d["first_item"] = describe(obj[0], depth + 1)
        return d
    if isinstance(obj, dict):
        d = {"type": "dict", "keys": list(obj.keys())[:40]}
        if depth < 2:
            sub = {}
            for k, v in obj.items():
                if isinstance(v, (list, dict)) and len(sub) < 6:
                    sub[k] = describe(v, depth + 1)
            if sub:
                d["children"] = sub
        return d
    return {"type": type(obj).__name__}


def find_dict_lists(obj, key="symbol", found=None):
    found = [] if found is None else found
    if isinstance(obj, list):
        if obj and isinstance(obj[0], dict) and key in obj[0]:
            found.append(obj)
        for x in obj[:3]:
            find_dict_lists(x, key, found)
    elif isinstance(obj, dict):
        for v in obj.values():
            find_dict_lists(v, key, found)
    return found


# ----------------------------------------------------------------- InvestorGain
def cf_decode(hexstr):
    try:
        key = int(hexstr[:2], 16)
        raw = bytes(int(hexstr[i:i + 2], 16) ^ key for i in range(2, len(hexstr), 2))
        return raw.decode("utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        return None


GMP_RE = re.compile(r"(-?[\d,]+(?:\.\d+)?)\s*@\s*₹?\s*([\d,]+(?:\.\d+)?)")
PCT_RE = re.compile(r"\((-?[\d.]+)%\)")
UPD_RE = re.compile(r"\d{1,2}-[A-Z][a-z]{2}\s+\d{1,2}:\d{2}")


def num(s):
    return float(s.replace(",", ""))


def parse_ig_table(html):
    soup = BeautifulSoup(html, "lxml")
    stats = {"tr": 0, "ipo_rows": 0, "rows_with_cfemail": 0, "cfemail_nodes": 0,
             "decoded_ok": 0, "parsed_gmp_and_price": 0, "pct_consistent": 0, "pct_inconsistent": 0}
    rows, samples = [], []
    for tr in soup.find_all("tr"):
        stats["tr"] += 1
        a = tr.find("a", href=re.compile(r"/gmp/"))
        if not a:
            continue
        stats["ipo_rows"] += 1
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        row = {"name": a.get_text(" ", strip=True), "href": a["href"], "gmp": None}
        upd = next((UPD_RE.search(c).group(0) for c in cells if UPD_RE.search(c)), None)
        row["updated_on_text"] = upd
        nodes = tr.find_all(attrs={"data-cfemail": True})
        if nodes:
            stats["rows_with_cfemail"] += 1
        for n in nodes:
            stats["cfemail_nodes"] += 1
            d = cf_decode(n["data-cfemail"])
            if not d:
                continue
            stats["decoded_ok"] += 1
            ctx = n.parent.get_text(" ", strip=True) if n.parent else ""
            m = GMP_RE.search(d.replace("₹", ""))
            p = PCT_RE.search(ctx)
            row["decoded"] = d
            row["shown_pct_text"] = p.group(0) if p else None
            if m:
                gmp, price = num(m.group(1)), num(m.group(2))
                row["gmp"] = {"gmp_rupees": gmp, "price_ref": price,
                              "pct_computed": round(gmp / price * 100, 2) if price else None}
                stats["parsed_gmp_and_price"] += 1
                if p and price:
                    ok = abs(gmp / price * 100 - float(p.group(1))) <= 0.06
                    stats["pct_consistent" if ok else "pct_inconsistent"] += 1
        if nodes and len(samples) < 3:
            samples.append(snip(str(tr.find("td")), 900))
        rows.append(row)
    return stats, rows, samples


def probe_investorgain():
    sec = {}
    base = "https://www.investorgain.com"
    live = base + "/report/ipo-gmp-live/331/"
    sec["robots"] = robots(base, ["/report/ipo-gmp-live/331/", "/gmp/", "/cdn-cgi/", "/report/"])
    r, err, secs = fetch(live)
    sec["live_page"] = meta(r, err, secs)
    html = r.text if (r is not None and r.status_code == 200) else ""
    if html:
        stats, rows, samples = parse_ig_table(html)
        sec["parse_stats"] = stats
        sec["decoded_rows"] = [{k: v for k, v in x.items() if k != "href"} for x in rows][:45]
        sec["name_cell_html_samples"] = samples
        # data-endpoint discovery (only URLs literally present in the page source)
        # Discover only literal endpoint URLs present in the fetched HTML.
        cand = set(re.findall(r"""https?://[^"'\\s<>]+""", html))
        cand = {u for u in cand
                if ("investorgain" in urlparse(u).netloc or "chittorgarh" in urlparse(u).netloc)
                and any(token in u for token in ("data-read", "/api/", "/cloud/"))}
        sec["xhr_candidates_in_source"] = sorted(cand)[:10]
        sec["xhr_tests"] = []
        for u in sorted(cand)[:3]:
            r2, e2, s2 = fetch(u, headers={"Referer": live})
            t = {"url": u, **meta(r2, e2, s2, head=200)}
            if r2 is not None and r2.status_code == 200:
                try:
                    t["shape"] = describe(r2.json())
                except Exception:  # noqa: BLE001
                    pass
            sec["xhr_tests"].append(t)
        # one per-IPO page: does it expose a GMP history table?
        link = next((x["href"] for x in rows if x.get("gmp")), None) or (rows[0]["href"] if rows else None)
        if link:
            u = urljoin(base, link)
            r3, e3, s3 = fetch(u, headers={"Referer": live})
            d = {"url": u, **meta(r3, e3, s3)}
            if r3 is not None and r3.status_code == 200:
                soup = BeautifulSoup(r3.text, "lxml")
                tables = []
                for t in soup.find_all("table")[:6]:
                    hdr = [c.get_text(" ", strip=True) for c in t.find_all("tr")[0].find_all(["th", "td"])] if t.find_all("tr") else []
                    body = t.find_all("tr")[1:4]
                    first = []
                    for tr in body:
                        cells = []
                        for c in tr.find_all(["td", "th"]):
                            enc = c.find(attrs={"data-cfemail": True})
                            txt = c.get_text(" ", strip=True)
                            if enc:
                                txt += "  || decoded: " + str(cf_decode(enc["data-cfemail"]))
                            cells.append(snip(txt, 80))
                        first.append(cells)
                    tables.append({"header": hdr[:12], "rows_total": len(t.find_all("tr")) - 1, "first_rows": first})
                d["tables"] = tables
            sec["ipo_detail_page"] = d
    sec["legal"] = legal_probe(base, extra_urls=[base + "/article/disclaimer-and-privacy-statement/250/",
                                                 base + "/article/about-investorgaincom/1/"], max_pages=6)
    return sec


# ----------------------------------------------------------------- NSE / BSE / SEBI
def probe_nse():
    sec = {}
    base = "https://www.nseindia.com"
    sec["robots"] = robots(base, ["/api/ipo-current-issue", "/market-data/all-upcoming-issues-ipo", "/"])
    s = requests.Session()
    html_h = {"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
    r, err, secs = fetch(base + "/", ua=BROWSER_UA, headers=html_h, session=s)
    sec["home"] = meta(r, err, secs)
    sec["home"]["cookies_set"] = sorted(s.cookies.keys())
    ref = base + "/market-data/all-upcoming-issues-ipo"
    r, err, secs = fetch(ref, ua=BROWSER_UA, headers=html_h, session=s)
    sec["ipo_page"] = meta(r, err, secs)
    api_h = {"Accept": "application/json, text/plain, */*", "Referer": ref}
    endpoints = [
        ("current_issues", "/api/ipo-current-issue"),
        ("upcoming_issues", "/api/all-upcoming-issues?category=ipo"),
        ("past_issues_2026", "/api/public-past-issues?from_date=01-01-2026&to_date=20-12-2026&security_type=all"),
        ("past_issues_alt", "/api/ipo-past-issues?from_date=01-01-2026&to_date=20-12-2026"),
    ]
    sec["endpoints"] = {}
    first_item = None
    for name, path in endpoints:
        r, err, secs = fetch(base + path, ua=BROWSER_UA, headers=api_h, session=s)
        e = meta(r, err, secs, head=160)
        if r is not None and r.status_code == 200:
            try:
                j = r.json()
                e["shape"] = describe(j)
                lists = find_dict_lists(j, "symbol")
                if lists:
                    e["row_count"] = len(lists[0])
                    e["first_row_sample"] = snip(json.dumps(lists[0][0], default=str), 700)
                    if name == "current_issues" and first_item is None:
                        first_item = lists[0][0]
            except Exception:  # noqa: BLE001
                e["json_parse"] = "failed"
        sec["endpoints"][name] = e
    if first_item:
        sym = first_item.get("symbol")
        series = first_item.get("series") or "EQ"
        for name, path in [("ipo_detail", f"/api/ipo-detail?symbol={sym}&series={series}"),
                           ("subscription", f"/api/ipo-active-category?symbol={sym}")]:
            r, err, secs = fetch(base + path, ua=BROWSER_UA, headers=api_h, session=s)
            e = meta(r, err, secs, head=160)
            if r is not None and r.status_code == 200:
                try:
                    e["shape"] = describe(r.json())
                    e["sample"] = snip(json.dumps(r.json(), default=str), 900)
                except Exception:  # noqa: BLE001
                    pass
            sec["endpoints"][name + f"[{sym}]"] = e
    sec["legal"] = legal_probe(base + "/", max_pages=4)
    return sec


def probe_bse():
    sec = {}
    sec["robots_www"] = robots("https://www.bseindia.com", ["/markets/publicIssues/CurrentIssues.aspx", "/"])
    sec["robots_api"] = robots("https://api.bseindia.com", ["/BseIndiaAPI/api/"])
    hdr = {"Referer": "https://www.bseindia.com/", "Origin": "https://www.bseindia.com"}
    pages = ["https://www.bseindia.com/markets/publicIssues/CurrentIssues.aspx",
             "https://www.bseindia.com/markets/publicIssues/BSEIPO.aspx"]
    found = set()
    sec["pages"] = {}
    for p in pages:
        r, err, secs = fetch(p, ua=BROWSER_UA, headers=hdr)
        e = meta(r, err, secs)
        if r is not None and r.status_code == 200:
            srcs = [urljoin(p, x["src"]) for x in BeautifulSoup(r.text, "lxml").find_all("script", src=True)]
            e["script_count"] = len(srcs)
            blobs = [r.text]
            for u in srcs[:8]:
                if "bseindia" in u:
                    r2, e2, _ = fetch(u, ua=BROWSER_UA, headers=hdr)
                    if r2 is not None and r2.status_code == 200 and len(r2.content) < 6_000_000:
                        blobs.append(r2.text)
            for b in blobs:
                for m in re.findall(r"BseIndiaAPI/api/([A-Za-z0-9_]+)", b):
                    if re.search(r"issue|ipo|public|subscri|bidding", m, re.I):
                        found.add(m)
        sec["pages"][p] = e
    sec["api_names_discovered"] = sorted(found)[:40]
    sec["api_tests"] = {}
    for n in sorted(found)[:10]:
        u = f"https://api.bseindia.com/BseIndiaAPI/api/{n}/w"
        r, err, secs = fetch(u, ua=BROWSER_UA, headers=hdr)
        e = meta(r, err, secs, head=200)
        if r is not None and r.status_code == 200:
            try:
                e["shape"] = describe(r.json())
            except Exception:  # noqa: BLE001
                pass
        sec["api_tests"][n] = e
    sec["legal"] = legal_probe("https://www.bseindia.com/", max_pages=3)
    return sec


def probe_sebi():
    sec = {"robots": robots("https://www.sebi.gov.in", ["/sebiweb/home/HomeAction.do", "/"])}
    u = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11"
    r, err, secs = fetch(u, ua=BROWSER_UA)
    e = meta(r, err, secs)
    if r is not None and r.status_code == 200:
        links = [snip(a.get_text(" ", strip=True), 110) for a in BeautifulSoup(r.text, "lxml").find_all("a", href=True)
                 if "/filings/public-issues/" in a["href"]][:6]
        e["public_issue_links_sample"] = links
    sec["offer_documents_listing"] = e
    return sec


def probe_ipomaster():
    base = "https://ipomaster.net"
    page = base + "/ipo-gmp"
    sec = {"robots": robots(base, ["/ipo-gmp", "/gmp", "/ipo/"])}
    r, err, secs = fetch(page, ua=BROWSER_UA, headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
    sec["page"] = meta(r, err, secs)
    sec["rows"] = []
    sec["tables"] = []
    sec["detail_links"] = []
    if r is not None and r.status_code == 200:
        soup = BeautifulSoup(r.text, "lxml")
        for table in soup.find_all("table"):
            trs = table.find_all("tr")
            if not trs:
                continue
            headers = [snip(c.get_text(" ", strip=True), 80) for c in trs[0].find_all(["th", "td"])]
            rows = []
            for tr in trs[1:]:
                cells = [snip(c.get_text(" ", strip=True), 120) for c in tr.find_all(["td", "th"])]
                if cells:
                    rows.append(cells)
                    a = tr.find("a", href=True)
                    if a:
                        sec["detail_links"].append({"name": snip(a.get_text(" ", strip=True), 100),
                                                    "url": urljoin(base, a["href"])})
            if headers and any("gmp" in h.lower() for h in headers):
                sec["tables"].append({"headers": headers, "row_count": len(rows), "sample_rows": rows[:25]})
                sec["rows"].extend(rows[:25])
        sec["page_text_sample"] = snip(soup.get_text(" ", strip=True), 1200)
        sec["detail_links"] = sec["detail_links"][:25]
    sec["legal"] = legal_probe(base + "/", max_pages=4)
    return sec


def probe_alt_gmp():
    sec = {"https://ipomaster.net": probe_ipomaster()}
    for site in ["https://www.chittorgarh.com", "https://ipocentral.in", "https://ipowatch.in",
                 "https://ipopremium.in", "https://www.ipomatrix.com"]:
        d = {"robots": robots(site, ["/", "/gmp", "/ipo"])}
        d["robots"].pop("text", None) if False else None
        d["legal"] = legal_probe(site + "/", max_pages=3)
        sec[site] = d
    return sec


# ----------------------------------------------------------------- historical bhavcopy
def probe_bhavcopy():
    sec = {}
    tests = [(dt.date(2020, 12, 14), "BURGERKING"), (dt.date(2023, 12, 12), None), (dt.date(2025, 6, 11), None)]
    for d, sym in tests:
        u = f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d:%d%m%Y}.csv"
        r, err, secs = fetch(u, ua=BROWSER_UA, headers={"Referer": "https://www.nseindia.com/"})
        e = {"url": u, **meta(r, err, secs)}
        if r is not None and r.status_code == 200:
            rows = list(csv.DictReader(io.StringIO(r.text)))
            rows = [{k.strip(): (v or "").strip() for k, v in x.items()} for x in rows]
            e["rows"] = len(rows)
            e["columns"] = list(rows[0].keys()) if rows else []
            e["series_counts"] = {s: sum(1 for x in rows if x.get("SERIES") == s) for s in ("EQ", "SM", "ST", "BE", "BZ")}
            if sym:
                e["sample"] = [x for x in rows if x.get("SYMBOL") == sym][:2]
            else:
                sme = [x for x in rows if x.get("SERIES") in ("SM", "ST")][:1]
                e["sme_sample"] = sme
        sec[f"nse_{d.isoformat()}"] = e
    for u in ["https://www.bseindia.com/download/BhavCopy/Equity/EQ141220_CSV.ZIP",
              "https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20251212_F_0000.CSV"]:
        r, err, secs = fetch(u, ua=BROWSER_UA, headers={"Referer": "https://www.bseindia.com/"})
        sec["bse_" + u.rsplit("/", 1)[-1]] = {"url": u, **meta(r, err, secs)}
    return sec


# ----------------------------------------------------------------- main
def safe(out, name, fn):
    t0 = time.time()
    try:
        out["sections"][name] = fn()
    except Exception as e:  # noqa: BLE001
        out["sections"][name] = {"section_error": f"{type(e).__name__}: {e}",
                                 "trace": traceback.format_exc()[-900:]}
    out["sections"][name]["_secs"] = round(time.time() - t0, 1)
    print(f"[probe] {name}: done in {time.time() - t0:.1f}s", flush=True)


def main():
    out = {"started_at_utc": dt.datetime.utcnow().isoformat() + "Z",
           "runner": {"platform": platform.platform(), "github_run_id": os.environ.get("GITHUB_RUN_ID"),
                      "github_sha": os.environ.get("GITHUB_SHA")},
           "note": "Read-only GET probe. No database access. No secrets used.",
           "sections": {}}
    safe(out, "investorgain", probe_investorgain)
    safe(out, "nse", probe_nse)
    safe(out, "bse", probe_bse)
    safe(out, "sebi", probe_sebi)
    safe(out, "alt_gmp_sites", probe_alt_gmp)
    safe(out, "bhavcopy_history", probe_bhavcopy)
    out["finished_at_utc"] = dt.datetime.utcnow().isoformat() + "Z"
    os.makedirs(OUT_DIR, exist_ok=True)
    path = os.path.join(OUT_DIR, "probe-latest.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False, default=str)
    print(f"[probe] wrote {path} ({os.path.getsize(path)} bytes)")


if __name__ == "__main__":
    main()
