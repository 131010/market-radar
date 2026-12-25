#!/usr/bin/env python3
"""Fetch and normalise IPO data from NSE's public IPO endpoints."""
from __future__ import annotations
import csv, io, json, os, re, sys, time, zipfile
from html import unescape
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

BASE="https://www.nseindia.in"
OUT=Path("ipo/data.json")
HISTORY_OUT=Path("ipo/gmp-history.json")
LISTING_HISTORY_OUT=Path("ipo/listing-history.json")
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/124.0 Safari/537.36"
TODAY=datetime.now(ZoneInfo("Asia/Kolkata")).date()

def parse_date(value):
    if not value or str(value).strip() in {"-","—","NA","N/A"}: return None
    value=str(value).strip()
    for fmt in ("%d-%b-%Y","%d-%B-%Y","%d-%m-%Y","%Y-%m-%d","%Y-%m-%d %H:%M:%S","%Y-%m-%dT%H:%M:%S","%d-%b-%y"):
        try: return datetime.strptime(value,fmt).date()
        except ValueError: pass
    try: return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
    except ValueError: return None

def number(value):
    if value is None or str(value).strip() in {"","-","—","NA","N/A"}: return None
    try: return float(str(value).replace(",","").replace("₹","").replace("%","").strip())
    except (TypeError,ValueError): return None

def parse_band(value):
    if not value: return None,None
    nums=re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?",str(value).replace(",",""))
    if not nums: return None,None
    vals=[float(x) for x in nums]
    return (vals[0],vals[-1]) if len(vals)>1 else (vals[0],vals[0])

def retention_ok(end_date,today=None):
    today=today or TODAY
    return end_date is not None and timedelta(0)<=today-end_date<timedelta(days=30)

def listing_gain(issue_price,listing_price):
    if issue_price is None or listing_price is None or issue_price<=0: return None,None
    gain=round(listing_price-issue_price,2)
    return gain,round(gain/issue_price*100,2)

def make_session():
    s=requests.Session()
    s.headers.update({"User-Agent":UA,"Accept":"application/json, text/plain, */*","Accept-Language":"en-IN,en;q=0.9","Referer":BASE+"/market-data/all-upcoming-issues-ipo"})
    s.get(BASE+"/market-data/all-upcoming-issues-ipo",timeout=25)
    return s

def get_json(s,path,params=None):
    r=s.get(BASE+path,params=params,timeout=30);r.raise_for_status()
    d=r.json()
    if isinstance(d,dict) and d.get("error"): raise RuntimeError(str(d["error"])[:250])
    return d

def as_list(data):
    if isinstance(data,list): return data
    if isinstance(data,dict):
        for k in ("data","records","result"):
            if isinstance(data.get(k),list): return data[k]
    return []

def subscription_categories(detail):
    out=[];seen=set();candidates=[]
    if isinstance(detail,dict):
        active=detail.get("activeCat")
        if isinstance(active,dict): candidates.extend(active.get("dataList") or [])
        candidates.extend(detail.get("bidDetails") or [])
    for row in candidates:
        if not isinstance(row,dict): continue
        name=row.get("category")
        if not name or str(name).lower()=="category" or "total" in str(name).lower(): continue
        key=str(name).strip()
        if key in seen: continue
        seen.add(key);times=number(row.get("noOfTotalMeant"))
        if times is None: times=number(row.get("noOfTime"))
        out.append({"name":key,"times":round(times,2) if times is not None else None})
    return out

BHAVCOPY_CACHE = {}

def _open_from_rows(rows, symbol, series):
    for row in rows:
        if not isinstance(row, dict):
            continue
        sym = str(row.get("SYMBOL") or row.get("TckrSymb") or "").strip().upper()
        ser = str(row.get("SERIES") or row.get("SctySrs") or "").strip().upper()
        if sym != str(symbol).strip().upper():
            continue
        if ser and ser not in {series.upper(), "EQ", "SM"}:
            continue
        op = number(row.get("OPEN_PRICE") or row.get("OpnPric") or row.get("OPEN") or row.get("open"))
        if op is not None:
            return round(op, 2)
    return None

def fetch_listing_open(s, symbol, listing, series):
    """Get the actual NSE listing-day opening price from the exchange bhavcopy."""
    if not symbol or not listing:
        return None
    cache_key = listing.isoformat()
    if cache_key not in BHAVCOPY_CACHE:
        found = {}
        ddmmyyyy = listing.strftime("%d%m%Y")
        yyyymmdd = listing.strftime("%Y%m%d")
        headers = {"User-Agent": UA, "Accept": "*/*", "Referer": "https://www.nseindia.com/"}
        urls = [
            f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{ddmmyyyy}.csv",
            f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{yyyymmdd}_F_0000.csv.zip",
        ]
        for url in urls:
            try:
                response = s.get(url, headers=headers, timeout=20)
                if response.status_code != 200 or not response.content:
                    continue
                if url.endswith(".zip"):
                    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                        name = next((n for n in archive.namelist() if n.lower().endswith(".csv")), None)
                        if not name:
                            continue
                        content = archive.read(name).decode("utf-8-sig", errors="replace")
                else:
                    content = response.content.decode("utf-8-sig", errors="replace")
                reader = csv.DictReader(io.StringIO(content))
                found = {}
                for raw_row in reader:
                    row = {str(k).strip(): (v.strip() if isinstance(v, str) else v)
                           for k, v in raw_row.items() if k is not None}
                    sym = str(row.get("SYMBOL") or row.get("TckrSymb") or "").strip().upper()
                    if sym:
                        found[sym] = row
                if found:
                    break
            except Exception as exc:
                print(f"Bhavcopy lookup skipped for {listing}: {exc}", file=sys.stderr)
        BHAVCOPY_CACHE[cache_key] = found
    row = BHAVCOPY_CACHE[cache_key].get(str(symbol).strip().upper())
    if row:
        value = _open_from_rows([row], symbol, series)
        if value is not None:
            return value
    # Fallback to NSE's current historical endpoint; the older /historical/cm route is retired.
    try:
        hist_url = "https://www.nseindia.com/api/historicalOR/cm/equity"
        date_text = listing.strftime("%d-%m-%Y")
        response = s.get(hist_url, params={"symbol": symbol, "series": json.dumps([series]),
                            "from": date_text, "to": date_text},
                         headers={"Referer": f"https://www.nseindia.com/get-quotes/equity?symbol={symbol}"},
                         timeout=15)
        if response.ok:
            data = response.json()
            rows = data.get("data", []) if isinstance(data, dict) else []
            for item in rows:
                if isinstance(item, dict):
                    opening = number(item.get("CH_OPENING_PRICE") or item.get("OPEN") or item.get("open"))
                    if opening is not None:
                        return round(opening, 2)
    except Exception as exc:
        print(f"Historical listing-price lookup skipped for {symbol}: {exc}", file=sys.stderr)
    return None

def fetch_eji_listing_open(symbol, listing):
    """Legacy testable helper; not used in production to protect EJI GMP quota."""
    if os.environ.get("GITHUB_ACTIONS") == "true" and os.environ.get("IPO_GMP_TEST_MODE") != "1":
        print("EJI listing-price fallback disabled in production; API budget is reserved for GMP.")
        return None
    api_key = os.environ.get("EJI_API_KEY", "").strip()
    if not api_key or not symbol or not listing:
        return None
    try:
        response = requests.get(
            f"https://fin.ejiapi.com/api/ipo/{symbol}/performance",
            params={"openDate": listing.isoformat()},
            headers={"x-api-key": api_key, "Accept": "application/json"},
            timeout=20,
        )
        response.raise_for_status()
        body = response.json()
        data = body.get("data") if isinstance(body, dict) else None
        listing_data = data.get("listing") if isinstance(data, dict) else None
        opening = number(listing_data.get("open")) if isinstance(listing_data, dict) else None
        return round(opening, 2) if opening is not None else None
    except Exception as exc:
        print(f"EJI listing-price fallback skipped for {symbol}: {type(exc).__name__}: {exc}", file=sys.stderr)
        return None

def is_ipo_row(row):
    name = str(row.get("companyName") or row.get("company") or "").strip()
    issue_type = str(row.get("issueType") or row.get("Issue_Type") or "").strip()
    text = name + " " + issue_type
    # InvITs and REITs are valid listed-market public issues; classify rather than drop them.
    if re.search(r"\b(FPO|NCD|debenture|rights issue|municipal bond)\b", text, re.I):
        return False
    return True

def classify_issue(row):
    text = " ".join(str(row.get(k) or "") for k in ("companyName", "company", "issueType", "securityType", "Issue_Type", "Scrip_Name"))
    if re.search(r"\bInvITs?\b|Infrastructure Investment Trust", text, re.I): return "InvIT"
    if re.search(r"\bREITs?\b|Real Estate Investment Trust", text, re.I): return "REIT"
    return "IPO"

def normalise_bse_row(row):
    name = str(row.get("Scrip_Name") or row.get("Company_Name") or row.get("Issuer_Name") or "").strip()
    if not name: return None
    start = parse_date(row.get("Start_Dt") or row.get("Issue_Start_Date") or row.get("Open_Date"))
    end = parse_date(row.get("End_Dt") or row.get("Issue_End_Date") or row.get("Close_Date"))
    if not start or not end or end < TODAY: return None
    platform = str(row.get("eXCHANGE_PLATFORM") or row.get("Exchange_Platform") or "").upper()
    symbol = str(row.get("Symbol") or row.get("Scrip_Code") or row.get("ScripCode") or "").strip()
    band = row.get("Price_Band") or row.get("PriceBand") or row.get("Issue_Price")
    low, high = parse_band(band)
    lot = number(row.get("Lot_Size") or row.get("LotSize") or row.get("Market_Lot") or row.get("Minimum_Lot"))
    issue_size_raw = row.get("Issue_Size") or row.get("IssueSize") or row.get("Issue_Size_Rs")
    issue_kind = classify_issue(row)
    return {"company_name":name,"symbol":symbol or None,"segment":"SME" if "SME" in platform else "Mainboard",
      "exchange":"BSE","exchanges":["BSE"],"start_date":start.isoformat(),"end_date":end.isoformat(),
      "price_low":low,"price_high":high,"price_band":band,"lot_size":int(lot) if lot else None,
      "min_investment":round(high*lot,2) if high and lot else None,
      "issue_type":row.get("Issue_Type") or issue_kind,"issue_category":issue_kind,
      "status":"pre_apply" if start > TODAY else "open","issue_size":compact_issue_size(issue_size_raw),
      "issue_size_raw":issue_size_raw,"subscription_total":None,"subscription_categories":[],
      "source_url":"https://www.bseindia.com/markets/PublicIssues/IPOIssues_new.aspx?id=1&Type=p"}

def compact_issue_size(value):
    if not value:
        return None
    text = str(value).replace('"', "").strip()
    amount = re.search(r"Rs\.?\s*([\d,.]+)\s*(million|mn|lakhs?|lakh|crore|cr)\b", text, re.I)
    if amount:
        n = number(amount.group(1))
        unit = amount.group(2).lower()
        if n is not None:
            crore = n / 10 if unit in {"million", "mn"} else n / 100 if unit in {"lakh", "lakhs"} else n
            return f"₹{crore:,.2f} Cr"
    share_text = re.split(r"\(\s*including anchor", text, flags=re.I)[0]
    shares = re.findall(r"([\d,]+)\s+Equity Shares", share_text, re.I)
    if shares:
        total = sum(number(x) or 0 for x in shares)
        if total:
            return f"{total/100000:,.2f} lakh shares"
    return text[:64] + ("…" if len(text) > 64 else "")

def company_key(value):
    """Normalise issuer names across exchange/API legal-name suffix differences."""
    key = re.sub(r"[^A-Z0-9]", "", str(value or "").upper())
    for suffix in ("LIMITED", "LTD", "PRIVATE", "PVT", "INDIA", "INCORPORATED", "INC"):
        if key.endswith(suffix):
            key = key[:-len(suffix)]
    return key


def parse_gmp_timestamp(value):
    if not value: return None
    raw=str(value).strip()
    try:
        dt=datetime.fromisoformat(raw.replace("Z","+00:00"))
        if dt.tzinfo is None: dt=dt.replace(tzinfo=ZoneInfo("Asia/Kolkata"))
        return dt.astimezone(timezone.utc)
    except (TypeError,ValueError):
        pass
    formats=(("%d %b %Y, %I:%M %p IST",True),("%d %b, %I:%M %p IST",False),
             ("%d %b %Y %I:%M %p IST",True),("%d %b, %I:%M %p",False))
    for fmt,has_year in formats:
        try:
            dt=datetime.strptime(raw,fmt)
            if not has_year: dt=dt.replace(year=TODAY.year)
            return dt.replace(tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
        except ValueError:
            continue
    return None

def gmp_freshness(value, now=None):
    stamp=parse_gmp_timestamp(value)
    if stamp is None: return "unknown",None
    now=now or datetime.now(timezone.utc)
    age=max(0.0,(now-stamp).total_seconds()/3600)
    return ("fresh" if age<=6 else "delayed" if age<=24 else "stale"),round(age,2)

def extract_latest_gmp_quote(payload):
    """Unwrap EJI nested response shapes and choose the newest dated quote."""
    if not isinstance(payload, dict):
        return None
    if number(payload.get("gmp")) is not None:
        return payload
    for key in ("latest", "quote", "current", "data"):
        child=payload.get(key)
        if isinstance(child, dict):
            found=extract_latest_gmp_quote(child)
            if found is not None:
                return found
    history=payload.get("history")
    if isinstance(history, list):
        candidates=[point for point in history if isinstance(point,dict) and number(point.get("gmp")) is not None]
        if candidates:
            def stamp(point):
                return parse_gmp_timestamp(point.get("asOf") or point.get("as_of") or point.get("updatedAt") or point.get("updated_at"))
            dated=[point for point in candidates if stamp(point)]
            return max(dated,key=stamp) if dated else candidates[-1]
    return None

def should_fetch_eji_gmp(event=None):
    """Reserve EJI requests for scheduled or explicitly manual data refreshes.

    Push-triggered UI/code deployments should not consume the ten-request
    daily GMP allowance; the next scheduled refresh will fetch current quotes.
    Local runs remain enabled unless explicitly running under a push event.
    """
    event = event if event is not None else os.environ.get("GITHUB_EVENT_NAME", "")
    if os.environ.get("GITHUB_ACTIONS") == "true":
        return event in {"schedule", "workflow_dispatch"}
    return event != "push"


def should_fetch_ipoguru_gmp(now=None, event=None, path=HISTORY_OUT):
    """Call on schedule/manual runs, or once on a code push if unused today.

    The persisted eight-request daily budget is the hard limit. A push is
    allowed up to two opportunistic calls only when fewer than two IPO Guru
    requests have been reserved today; later pushes leave the remaining budget
    for scheduled runs.
    """
    event = event if event is not None else os.environ.get("GITHUB_EVENT_NAME", "")
    if event == "workflow_dispatch":
        return True
    now = now or datetime.now(timezone.utc)
    if event == "push":
        try:
            saved=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        except (OSError,ValueError):
            saved={}
        usage=saved.get("provider_usage",{}) if isinstance(saved,dict) else {}
        if not isinstance(usage,dict) or usage.get("date") != now.date().isoformat():
            return True
        counts=usage.get("counts",{}) if isinstance(usage,dict) else {}
        try:
            used=max(0,int(counts.get("IPO_GURU",0) or 0))
        except (TypeError,ValueError):
            used=0
        return used < 2
    if event != "schedule":
        return False
    return now.hour % 3 == 0


def clean_feed_text(value):
    """Strip the small HTML fragments returned by InvestorGain's public feed."""
    raw=unescape(str(value or ""))
    return re.sub(r"\s+"," ",re.sub(r"<[^>]*>"," ",raw)).strip()


def fetch_investorgain_gmp():
    """Read InvestorGain's public bulk GMP table as a no-key fallback to EJI.

    This is the same publisher as the EJI-derived primary feed, but uses the
    public JSON endpoint behind InvestorGain's client-rendered GMP table.
    It is intentionally one bulk request, never one request per IPO.
    """
    fy_start=TODAY.year if TODAY.month>=4 else TODAY.year-1
    fy=f"{fy_start}-{str(fy_start+1)[-2:]}"
    url=(f"https://webnodejs.investorgain.com/cloud/v2/report/data-read/331/1/"
         f"{TODAY.month}/{TODAY.year}/{fy}/0/all")
    headers={
        "User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36",
        "Accept":"application/json",
        "Referer":"https://www.investorgain.com/report/live-ipo-gmp/331/ipo/",
        "Origin":"https://www.investorgain.com"
    }
    response=requests.get(url,params={"search":""},headers=headers,timeout=25)
    response.raise_for_status()
    body=response.json()
    rows=body.get("reportTableData") if isinstance(body,dict) else None
    if not isinstance(rows,list):
        raise RuntimeError("InvestorGain public GMP feed returned an unexpected response")
    print("INVESTORGAIN_RESPONSE " + json.dumps({
        "count":len(rows),
        "sample":[{k:row.get(k) for k in ("Name","GMP","Updated-On","~ipo_status1","~Srt_Open","~Srt_Close")}
                  for row in rows[:5] if isinstance(row,dict)]
    },ensure_ascii=False,default=str))
    result={}
    for row in rows:
        if not isinstance(row,dict): continue
        name=clean_feed_text(row.get("Name") or row.get("name") or row.get("Company"))
        name_key=company_key(name)
        if not name_key: continue
        raw_gmp=clean_feed_text(row.get("GMP"))
        match=re.search(r"₹?\s*([+-]?\d+(?:\.\d+)?)\s*\(([-+]?\d+(?:\.\d+)?)\s*%\)",raw_gmp)
        if not match:
            match=re.search(r"₹?\s*([+-]?\d+(?:\.\d+)?)",raw_gmp)
        value=number(match.group(1)) if match else None
        if value is None: continue
        percent=number(match.group(2)) if match and match.lastindex and match.lastindex>=2 else None
        raw_stamp=clean_feed_text(row.get("Updated-On") or row.get("Updated On") or row.get("UpdatedOn"))
        if raw_stamp and "IST" not in raw_stamp.upper():
            raw_stamp += " IST"
        stamp=parse_gmp_timestamp(raw_stamp)
        path=row.get("~urlrewrite_folder_name")
        source_url=("https://www.investorgain.com"+str(path)) if path else "https://www.investorgain.com/report/live-ipo-gmp/331/ipo/"
        result["NAME:"+name_key]={
            "gmp":round(value,2),"gmp_pct":percent,"implied_price":None,
            "as_of":stamp.isoformat() if stamp else raw_stamp or None,
            "source":"InvestorGain","source_url":source_url
        }
    print(f"InvestorGain public GMP feed parsed {len(result)} quoted issues from {len(rows)} rows.")
    return result


def fetch_ipoguru_gmp():
    """Fetch IPO Guru's independent bulk GMP snapshot when a key is configured."""
    api_key=os.environ.get("IPOGURU_API_KEY","").strip()
    if not api_key:
        print("IPOGURU_API_KEY is not configured; only EJI (InvestorGain-derived) GMP is available.", file=sys.stderr)
        return {}
    if not should_fetch_ipoguru_gmp():
        print("IPO Guru request skipped to stay within the free-tier daily quota.")
        return {}
    if not reserve_provider_request("IPO_GURU",8):
        return {}
    response=requests.get("https://www.ipoguru.in/api/v2/gmp",
        headers={"X-API-KEY":api_key,"Accept":"application/json"},timeout=25)
    response.raise_for_status()
    status_code=getattr(response,"status_code",200)
    body=response.json()
    if not isinstance(body,dict) or body.get("success") is not True or not isinstance(body.get("data"),list):
        raise RuntimeError(f"IPO Guru GMP API returned an unexpected response (HTTP {status_code}; keys={sorted(body) if isinstance(body,dict) else type(body).__name__})")
    rows=body["data"]
    print("IPO_GURU_RESPONSE " + json.dumps({
        "status":status_code,"count":len(rows),
        "sample":[{"keys":sorted(str(k) for k in row.keys()),
                   "name":row.get("name") or row.get("display_name") or row.get("company_name"),
                   "gmp_keys":sorted(str(k) for k in row.get("gmp",{}).keys()) if isinstance(row.get("gmp"),dict) else [],
                   "gmp":row.get("gmp")} for row in rows[:5] if isinstance(row,dict)]
    },ensure_ascii=False,default=str))
    result={}
    for row in rows:
        if not isinstance(row,dict): continue
        block=row.get("gmp") if isinstance(row.get("gmp"),dict) else {}
        if isinstance(block.get("latest"),dict):
            block=block["latest"]
        raw_value=block.get("price")
        if raw_value is None: raw_value=block.get("price_value")
        if raw_value is None: raw_value=block.get("gmp")
        value=number(raw_value)
        name=row.get("name") or row.get("display_name") or row.get("company_name") or row.get("company") or row.get("slug")
        name_key=company_key(name)
        if value is None or not name_key: continue
        raw_as_of=block.get("updated_at") or block.get("updated_at_label") or block.get("as_of") or block.get("timestamp")
        parsed_as_of=parse_gmp_timestamp(raw_as_of)
        raw_pct=block.get("percentage")
        if raw_pct is None: raw_pct=block.get("gmp_pct")
        implied=block.get("estimated_listing_price")
        if implied is None: implied=block.get("implied_price")
        # Preserve provider timestamps and attribution; never stamp fetch time.
        result["NAME:"+name_key]={"gmp":round(value,2),
            "gmp_pct":number(raw_pct),
            "implied_price":number(implied),
            "as_of":parsed_as_of.isoformat() if parsed_as_of else raw_as_of,
            "source":"IPO Guru",
            "source_url":row.get("web_url") or "https://www.ipoguru.in/ipo-gmp"}
    print(f"IPO Guru GMP feed parsed {len(result)} quoted issues from {len(rows)} returned rows.")
    return result

def merge_gmp_feeds(primary, secondary):
    """Keep the newest source-timestamped quote for each key.

    A dated quote always outranks an undated quote. If both are dated, the
    later source timestamp wins regardless of which endpoint returned it.
    If neither is dated, retain the primary value rather than guessing.
    """
    merged=dict(primary or {})
    for key,candidate in (secondary or {}).items():
        if not isinstance(candidate,dict) or number(candidate.get("gmp")) is None:
            continue
        current=merged.get(key)
        if not isinstance(current,dict) or number(current.get("gmp")) is None:
            merged[key]=candidate
            continue
        current_stamp=parse_gmp_timestamp(current.get("as_of"))
        candidate_stamp=parse_gmp_timestamp(candidate.get("as_of"))
        if candidate_stamp and (not current_stamp or candidate_stamp>current_stamp):
            merged[key]=candidate
    return merged

def record_gmp_history(rows, path=HISTORY_OUT, now=None):
    """Persist timestamped GMP observations; deduplicate repeated source timestamps."""
    now=now or datetime.now(timezone.utc)
    try: saved=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError,ValueError): saved={}
    observations=saved.get("observations",[]) if isinstance(saved,dict) else []
    if not isinstance(observations,list): observations=[]
    cutoff=now-timedelta(days=365)
    observations=[p for p in observations if isinstance(p,dict) and
        (parse_gmp_timestamp(p.get("captured_at")) or now)>=cutoff]
    for row in rows:
        if row.get("gmp") is None: continue
        symbol=str(row.get("symbol") or "").strip().upper()
        identity=symbol or ("NAME:"+company_key(row.get("company_name")))
        if not identity: continue
        point={"key":identity,"company_name":row.get("company_name"),"symbol":symbol or None,
            "captured_at":now.isoformat(),"as_of":row.get("gmp_as_of"),"gmp":round(float(row["gmp"]),2),
            "gmp_pct":row.get("gmp_pct"),"source":row.get("gmp_source"),"segment":row.get("segment")}
        stamp=point["as_of"] or point["captured_at"]
        found=next((i for i,p in enumerate(observations) if p.get("key")==identity and
            (p.get("as_of") or p.get("captured_at"))==stamp and p.get("source")==point["source"]),None)
        if found is None: observations.append(point)
        else: observations[found]=point
    observations.sort(key=lambda p:p.get("captured_at",""))
    provider_usage=saved.get("provider_usage") if isinstance(saved,dict) else None
    by_key={}
    for point in observations: by_key.setdefault(point["key"],[]).append(point)
    for key,points in by_key.items():
        if len(points)>1500:
            keep={id(p) for p in points[-1500:]}
            observations=[p for p in observations if p.get("key")!=key or id(p) in keep]
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    history_payload={"version":1,"retention_days":365,"observations":observations}
    if isinstance(provider_usage,dict):
        history_payload["provider_usage"]=provider_usage
    tmp.write_text(json.dumps(history_payload,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
    return by_key

def attach_history(rows, history):
    for row in rows:
        symbol=str(row.get("symbol") or "").strip().upper()
        identity=symbol or ("NAME:"+company_key(row.get("company_name")))
        points=(history or {}).get(identity,[])
        row["gmp_history"]=[{"as_of":p.get("as_of"),"captured_at":p.get("captured_at"),
            "gmp":p.get("gmp"),"gmp_pct":p.get("gmp_pct"),"source":p.get("source")} for p in points[-180:]]
    return rows

def reserve_provider_request(provider, daily_limit, path=HISTORY_OUT, now=None):
    """Persist a per-UTC-day API request budget across scheduled workflow runs."""
    if os.environ.get("IPO_GMP_TEST_MODE") == "1" or os.environ.get("GITHUB_ACTIONS") != "true":
        return True
    now=now or datetime.now(timezone.utc)
    day=now.date().isoformat()
    try:
        saved=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError,ValueError):
        saved={}
    if not isinstance(saved,dict):
        saved={}
    usage=saved.get("provider_usage",{})
    if not isinstance(usage,dict) or usage.get("date") != day:
        usage={"date":day,"counts":{}}
    counts=usage.setdefault("counts",{})
    try:
        used=max(0,int(counts.get(provider,0) or 0))
    except (TypeError,ValueError):
        used=0
    if used >= daily_limit:
        print(f"{provider} daily API budget exhausted ({used}/{daily_limit}); skipping request.")
        return False
    counts[provider]=used+1
    saved["version"]=saved.get("version",1)
    saved["retention_days"]=saved.get("retention_days",365)
    saved["observations"]=saved.get("observations",[])
    saved["provider_usage"]=usage
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".usage.tmp")
    tmp.write_text(json.dumps(saved,ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
    print(f"{provider} daily API budget reserved: {used+1}/{daily_limit}.")
    return True

def load_gmp_history_feed(path=HISTORY_OUT):
    """Return the latest source-timestamped GMP per identity from saved history.

    Provider snapshots can be quota-limited or temporarily omit otherwise
    known issues. Reuse the last observed quote in that case, preserving its
    original source timestamp so the UI marks it delayed/stale rather than
    pretending it is live.
    """
    try:
        saved=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError,ValueError):
        return {}
    observations=saved.get("observations",[]) if isinstance(saved,dict) else []
    latest={}
    for point in observations:
        if not isinstance(point,dict) or number(point.get("gmp")) is None:
            continue
        key=str(point.get("key") or "").strip().upper()
        if not key:
            symbol=str(point.get("symbol") or "").strip().upper()
            key=symbol or ("NAME:"+company_key(point.get("company_name")))
        if not key:
            continue
        stamp=parse_gmp_timestamp(point.get("as_of")) or parse_gmp_timestamp(point.get("captured_at"))
        if stamp is None:
            continue
        candidate={"gmp":number(point.get("gmp")),"gmp_pct":number(point.get("gmp_pct")),
            "as_of":point.get("as_of") or point.get("captured_at"),
            "source":point.get("source") or "Saved GMP history",
            "source_url":"https://www.ipoguru.in/ipo-gmp" if point.get("source")=="IPO Guru" else "https://www.investorgain.com/",
            "history_fallback":True}
        current=latest.get(key)
        current_stamp=(parse_gmp_timestamp(current.get("as_of")) if current else None)
        if current is None or (current_stamp is None or stamp>current_stamp):
            latest[key]=candidate
    return latest

def fetch_yahoo_listing_open(symbol, listing):
    """Fallback to the exact listing-day daily opening print on Yahoo Finance."""
    if not symbol or not listing or listing>TODAY: return None
    start=int(datetime.combine(listing,datetime.min.time(),tzinfo=timezone.utc).timestamp())
    end=start+3*86400
    for suffix in (".NS",".BO"):
        try:
            ticker=str(symbol).strip().upper()+suffix
            response=requests.get("https://query1.finance.yahoo.com/v8/finance/chart/"+ticker,
                params={"period1":start,"period2":end,"interval":"1d"},
                headers={"User-Agent":UA,"Accept":"application/json"},timeout=15)
            response.raise_for_status()
            result=((response.json().get("chart") or {}).get("result") or [None])[0]
            if not isinstance(result,dict): continue
            quote=(((result.get("indicators") or {}).get("quote") or [{}])[0])
            for stamp,opening in zip(result.get("timestamp") or [],quote.get("open") or []):
                if datetime.fromtimestamp(stamp,ZoneInfo("Asia/Kolkata")).date()==listing:
                    value=number(opening)
                    if value is not None: return round(value,2)
        except Exception as exc:
            print(f"Yahoo listing-price fallback skipped for {symbol}{suffix}: {type(exc).__name__}: {str(exc)[:140]}",file=sys.stderr)
    return None

def fetch_gmp(s, open_rows=None):
    """Fetch latest EJI GMP and emit safe, issuer-level diagnostics for open IPOs."""
    api_key = os.environ.get("EJI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("EJI_API_KEY secret is not configured")
    if not reserve_provider_request("EJI",10):
        return {}
    response = requests.get("https://fin.ejiapi.com/api/ipo/gmp",
        params={"days": 90}, headers={"x-api-key": api_key, "Accept": "application/json"},
        timeout=30)
    response.raise_for_status()
    body = response.json()
    if not isinstance(body, dict) or body.get("status") != "success":
        raise RuntimeError("EJI GMP API returned an unsuccessful response")
    rows = body.get("data")
    if not isinstance(rows, list):
        raise RuntimeError("EJI GMP API response did not contain a data list")
    print(f"EJI bulk response: rows={len(rows)}, top_level_keys={sorted(str(k) for k in body.keys())}.")
    open_symbols = {str(x.get("symbol") or "").strip().upper() for x in (open_rows or [])}
    open_names = {company_key(x.get("company_name")) for x in (open_rows or [])}
    for raw in rows:
        if not isinstance(raw, dict):
            continue
        raw_symbol = str(raw.get("symbol") or "").strip().upper()
        raw_name = company_key(raw.get("name") or raw.get("company"))
        if raw_symbol in open_symbols or (raw_name and raw_name in open_names):
            latest_raw = raw.get("latest") if isinstance(raw.get("latest"), dict) else raw
            print("EJI_BULK_CANDIDATE " + json.dumps({
                "symbol": raw.get("symbol"), "name": raw.get("name") or raw.get("company"),
                "row_keys": sorted(str(k) for k in raw.keys()),
                "latest_keys": sorted(str(k) for k in latest_raw.keys()) if isinstance(latest_raw, dict) else [],
                "gmp": latest_raw.get("gmp") if isinstance(latest_raw, dict) else None,
                "as_of": latest_raw.get("asOf") if isinstance(latest_raw, dict) else None,
                "source": latest_raw.get("source") if isinstance(latest_raw, dict) else None
            }, ensure_ascii=False, default=str))
    result = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        symbol = str(row.get("symbol") or "").strip().upper()
        latest = extract_latest_gmp_quote(row) or row
        gmp = number(latest.get("gmp"))
        if gmp is None:
            continue
        item = {
            "gmp": round(gmp, 2),
            "gmp_pct": number(latest.get("gmpPct") if latest.get("gmpPct") is not None else latest.get("gmp_pct") if latest.get("gmp_pct") is not None else row.get("gmpPct")),
            "implied_price": number(latest.get("impliedPrice") if latest.get("impliedPrice") is not None else latest.get("implied_price") if latest.get("implied_price") is not None else row.get("impliedPrice")),
            "as_of": latest.get("asOf") or latest.get("as_of") or latest.get("updatedAt") or latest.get("updated_at") or row.get("asOf"),
            "source": latest.get("source") or row.get("source") or "EJI API (unofficial)"
        }
        # The bulk response can contain more than one row for an issuer.
        # Never let a later, older row replace a newer source-timestamped quote.
        keys = ([symbol] if symbol else [])
        name_key = company_key(row.get("name") or row.get("company"))
        if name_key:
            keys.append("NAME:" + name_key)
        for key in keys:
            result = merge_gmp_feeds(result, {key: item})
    return result

def fetch_gmp_for_open(s, rows, known_quotes=None, max_requests=1):
    """Fetch exact-issue GMP only when the bulk feed has no matching quote.

    EJI's free tier allows only ten requests per day. The bulk endpoint is
    refreshed on each scheduled run; avoid spending another request per IPO
    when that snapshot already contains a usable symbol- or issuer-matched
    quote. Exact lookups are reserved for issues missing from the bulk feed.
    """
    api_key = os.environ.get("EJI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("EJI_API_KEY secret is not configured")
    known_quotes = known_quotes or {}
    result = {}
    requests_made = 0
    for row in rows:
        symbol = str(row.get("symbol") or "").strip().upper()
        name_key = company_key(row.get("company_name"))
        if (symbol and number((known_quotes.get(symbol) or {}).get("gmp")) is not None) or (
            name_key and number((known_quotes.get("NAME:" + name_key) or {}).get("gmp")) is not None
        ):
            continue
        if not symbol:
            continue
        if requests_made >= max(0, int(max_requests)):
            break
        params = {}
        if row.get("start_date"):
            params["openDate"] = row["start_date"]
        try:
            if not reserve_provider_request("EJI",10):
                break
            # EJI's free plan is limited to one request per minute. The bulk
            # snapshot has just been requested by main(), so wait before the
            # single exact-issue fallback allowed in this run.
            if os.environ.get("IPO_GMP_TEST_MODE") != "1":
                time.sleep(60)
            requests_made += 1
            response = requests.get(
                "https://fin.ejiapi.com/api/ipo/" + requests.utils.quote(symbol, safe="") + "/gmp",
                params=params,
                headers={"x-api-key": api_key, "Accept": "application/json"},
                timeout=20,
            )
            if response.status_code == 404:
                print(f"EJI_EXACT symbol={symbol} status=404 open_date={params.get('openDate')}")
                continue
            response.raise_for_status()
            body = response.json()
            data_preview = body.get("data") if isinstance(body, dict) else None
            latest_preview = data_preview.get("latest") if isinstance(data_preview, dict) and isinstance(data_preview.get("latest"), dict) else data_preview
            print("EJI_EXACT " + json.dumps({
                "symbol": symbol, "status": response.status_code,
                "body_keys": sorted(str(k) for k in body.keys()) if isinstance(body, dict) else [],
                "data_keys": sorted(str(k) for k in data_preview.keys()) if isinstance(data_preview, dict) else [],
                "latest_keys": sorted(str(k) for k in latest_preview.keys()) if isinstance(latest_preview, dict) else [],
                "gmp": latest_preview.get("gmp") if isinstance(latest_preview, dict) else None,
                "as_of": latest_preview.get("asOf") if isinstance(latest_preview, dict) else None,
                "source": latest_preview.get("source") if isinstance(latest_preview, dict) else None,
                "open_date": params.get("openDate")
            }, ensure_ascii=False, default=str))
            if not isinstance(body, dict) or body.get("status") != "success":
                continue
            data = body.get("data")
            if not isinstance(data, dict):
                continue
            latest = extract_latest_gmp_quote(data)
            if latest is None:
                print(f"EJI_EXACT symbol={symbol} returned no usable current/history GMP quote.")
                continue
            gmp = number(latest.get("gmp"))
            if gmp is None:
                continue
            result[symbol] = {
                "gmp": round(gmp, 2),
                "gmp_pct": number(latest.get("gmpPct")),
                "implied_price": number(latest.get("impliedPrice")),
                "as_of": latest.get("asOf") or latest.get("as_of") or latest.get("updatedAt") or latest.get("updated_at"),
                "source": latest.get("source") or body.get("source") or "EJI API (unofficial)",
            }
        except Exception as exc:
            print(f"EJI GMP lookup skipped for {symbol}: {type(exc).__name__}: {str(exc)[:180]}")
    return result


def attach_gmp(rows, gmp_by_symbol):
    matched = 0
    for row in rows:
        name_key=company_key(row.get("company_name"))
        candidates=[gmp_by_symbol.get(str(row.get("symbol") or "").strip().upper()),
            gmp_by_symbol.get("NAME:"+name_key) if name_key else None]
        candidates=[x for x in candidates if isinstance(x,dict)]
        item=max(candidates,key=lambda x:parse_gmp_timestamp(x.get("as_of")) or datetime.min.replace(tzinfo=timezone.utc)) if candidates else None
        row["gmp"] = item.get("gmp") if item else None
        issue_price=number(row.get("price_high") or row.get("issue_price"))
        derived_pct=round(row["gmp"]/issue_price*100,2) if row["gmp"] is not None and issue_price and issue_price>0 else None
        derived_implied=round(issue_price+row["gmp"],2) if row["gmp"] is not None and issue_price else None
        row["gmp_pct"] = item.get("gmp_pct") if item and item.get("gmp_pct") is not None else derived_pct
        row["gmp_implied_price"] = item.get("implied_price") if item and item.get("implied_price") is not None else derived_implied
        row["gmp_as_of"] = item.get("as_of") if item else None
        row["gmp_source"] = item.get("source") if item else None
        row["gmp_source_url"] = item.get("source_url") if item else None
        freshness,age=gmp_freshness(item.get("as_of")) if item else ("unavailable",None)
        row["gmp_freshness"] = freshness
        row["gmp_age_hours"] = age
        if item and item.get("gmp") is not None:
            matched += 1
    return matched

def normalise_open(s, current, upcoming, bse_issues=None, invits=None, reits=None):
    merged = {}
    # Keep active issues and future issues (Pre-Apply); exclude issues whose
    # bidding window has already ended.
    for row in (current or []) + (upcoming or []) + (invits or []) + (reits or []):
        if not isinstance(row, dict) or not is_ipo_row(row): continue
        start = parse_date(row.get("issueStartDate") or row.get("orderStartDate") or row.get("ipoStartDate"))
        end = parse_date(row.get("issueEndDate") or row.get("orderEndDate") or row.get("ipoEndDate"))
        if end and end < TODAY: continue
        if row in (upcoming or []) and (not start or not end): continue
        sym = row.get("symbol") or row.get("oldSymbol") or row.get("companyName") or row.get("company")
        if not sym: continue
        row = dict(row); row["_start"] = start; row["_end"] = end
        key = company_key(row.get("companyName") or row.get("company") or sym) or str(sym).upper()
        if key not in merged: merged[key] = row
        else:
            for field, value in row.items():
                if merged[key].get(field) in (None, "") and value not in (None, ""): merged[key][field] = value

    result = []
    for key, row in merged.items():
        start = row.get("_start") or parse_date(row.get("issueStartDate") or row.get("orderStartDate") or row.get("ipoStartDate"))
        end = row.get("_end") or parse_date(row.get("issueEndDate") or row.get("orderEndDate") or row.get("ipoEndDate"))
        if end and end < TODAY: continue
        segment = "SME" if str(row.get("series", "")).upper() in {"SME", "SM"} or str(row.get("segment", "")).upper() == "SME" else "Mainboard"
        issue_kind = classify_issue(row)
        sym = str(row.get("symbol") or row.get("oldSymbol") or row.get("companyName") or row.get("company") or key)
        low, high = parse_band(row.get("issuePrice") or row.get("priceRange"))
        detail = {}
        if issue_kind == "IPO":
            try: detail = get_json(s, "/api/ipo-detail", {"symbol":sym,"series":"SME" if segment == "SME" else "EQ"})
            except Exception as exc: print(f"Detail lookup skipped for {sym}: {exc}", file=sys.stderr)
        cats = subscription_categories(detail); total = None
        active = detail.get("activeCat") if isinstance(detail, dict) else {}
        for cat in active.get("dataList", []) if isinstance(active, dict) else []:
            if isinstance(cat, dict) and "total" in str(cat.get("category", "")).lower(): total = number(cat.get("noOfTotalMeant")); break
        if total is None: total = number(row.get("noOfTotalMeantcons")) or number(row.get("noOfTime"))
        info = detail.get("issueInfo", {}) if isinstance(detail, dict) else {}; info_values = {}
        for item in info.get("dataList", []) if isinstance(info, dict) else []:
            if isinstance(item, dict):
                title = str(item.get("title") or item.get("label") or "").strip(); value = item.get("value")
                if title and value not in (None, ""): info_values.setdefault(title.lower(), str(value).strip())
        bid_lot = info_values.get("bid lot") or info_values.get("lot size")
        match = re.search(r"\d[\d,]*", bid_lot) if bid_lot else None
        lot = number(match.group(0)) if match else number(row.get("lotSize") or row.get("lot_size"))
        issue_size = info_values.get("issue size")
        result.append({"company_name":row.get("companyName") or row.get("company") or sym,"symbol":sym,
          "segment":segment,"exchange":"NSE","exchanges":["NSE"],
          "start_date":start.isoformat() if start else None,"end_date":end.isoformat() if end else None,
          "price_low":low,"price_high":high,"price_band":row.get("issuePrice") or row.get("priceRange") or None,
          "lot_size":int(lot) if lot else None,"min_investment":round(high*lot,2) if high and lot else None,
          "issue_type":row.get("issueType") or issue_kind,"issue_category":issue_kind,
          "status":"pre_apply" if start and start > TODAY else "open",
          "issue_size":compact_issue_size(issue_size),"issue_size_raw":issue_size,
          "subscription_total":round(total,2) if total is not None else None,"subscription_categories":cats,
          "source_url":BASE+"/market-data/all-upcoming-issues-ipo"})

    # BSE's public issue endpoint includes BSE Mainboard and SME. Merge cross-listed
    # issues by normalized company name so each issuer appears only once.
    for raw in bse_issues or []:
        if not isinstance(raw, dict): continue
        bse = normalise_bse_row(raw)
        if not bse: continue
        key = company_key(bse["company_name"])
        existing = next((x for x in result if company_key(x["company_name"]) == key), None)
        if existing:
            exchanges = set(existing.get("exchanges") or [existing.get("exchange", "NSE")]); exchanges.add("BSE")
            existing["exchanges"] = sorted(exchanges); existing["exchange"] = "/".join(existing["exchanges"])
            for field in ("symbol","price_low","price_high","price_band","lot_size","start_date","end_date"):
                if existing.get(field) in (None, "") and bse.get(field) not in (None, ""): existing[field] = bse[field]
            if existing.get("status") != "open" and bse["status"] == "open": existing["status"] = "open"
        else: result.append(bse)
    return sorted(result, key=lambda x:(x["start_date"] or "9999",x["company_name"].lower()))

def normalise_closed(s,past):
    result=[];seen=set()
    for row in past:
        if not is_ipo_row(row): continue
        security_type=str(row.get("securityType","")).upper()
        if security_type and not re.search(r"(EQ|BE|SME|MAIN|EQUITY)",security_type): continue
        end=parse_date(row.get("ipoEndDate") or row.get("issueEndDate"))
        if not retention_ok(end): continue
        sym=row.get("symbol") or row.get("oldSymbol");listing=parse_date(row.get("listingDate"))
        dedupe=(str(sym or "").upper(),end.isoformat(),str(row.get("companyName") or row.get("company") or "").strip().lower())
        if dedupe in seen: continue
        seen.add(dedupe)
        segment="SME" if str(row.get("securityType","")).upper()=="SME" else "Mainboard"
        low,high=parse_band(row.get("priceRange") or row.get("issuePrice"));issue=number(row.get("issuePrice"))
        if issue is None: issue=high
        listing_price=fetch_listing_open(s,sym,listing,"SM" if segment=="SME" else "EQ") if listing and listing<=TODAY else None
        listing_price_source="NSE bhavcopy" if listing_price is not None else None
        if listing_price is None and listing and listing<=TODAY:
            listing_price=fetch_yahoo_listing_open(sym,listing)
            if listing_price is not None: listing_price_source="Yahoo Finance historical daily open"
        # Do not spend the scarce EJI daily request budget on closed-IPO
        # listing-price fallbacks. GMP is the priority feed; NSE bhavcopy and
        # Yahoo are used for listing prices.
        gain,gain_pct=listing_gain(issue,listing_price)
        start=parse_date(row.get("ipoStartDate"))
        result.append({"company_name":row.get("companyName") or row.get("company") or sym or "Unknown IPO","symbol":sym,
          "segment":segment,"exchange":"NSE","start_date":start.isoformat() if start else None,"end_date":end.isoformat(),
          "issue_price":issue,"price_low":low,"price_high":high,"listing_date":listing.isoformat() if listing else None,
          "listing_price":listing_price,"listing_price_basis":listing_price_source,
          "listing_gain":gain,"listing_gain_pct":gain_pct,"source_url":BASE+"/market-data/all-upcoming-issues-ipo"})
    return sorted(result,key=lambda x:x["end_date"],reverse=True)


def record_listing_history(rows, path=LISTING_HISTORY_OUT):
    """Keep a durable archive of verified listing-day opening prices."""
    try: saved=json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except (OSError,ValueError): saved={}
    records=saved.get("listings",[]) if isinstance(saved,dict) else []
    if not isinstance(records,list): records=[]
    index={(str(x.get("symbol") or "").upper(),x.get("listing_date")):i
        for i,x in enumerate(records) if isinstance(x,dict)}
    for row in rows:
        if row.get("listing_price") is None or not row.get("listing_date"): continue
        key=(str(row.get("symbol") or "").upper(),row.get("listing_date"))
        record={k:row.get(k) for k in ("company_name","symbol","segment","exchange","issue_price",
            "listing_date","listing_price","listing_price_basis","listing_gain","listing_gain_pct")}
        if key in index: records[index[key]]=record
        else: index[key]=len(records);records.append(record)
    records.sort(key=lambda x:x.get("listing_date") or "")
    cutoff=(TODAY-timedelta(days=5*365)).isoformat()
    records=[x for x in records if x.get("listing_date") and x["listing_date"]>=cutoff]
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(".tmp")
    tmp.write_text(json.dumps({"version":1,"retention_years":5,"listings":records},ensure_ascii=False,indent=2),encoding="utf-8")
    tmp.replace(path)
    return records

def calculate_gmp_accuracy(listings, observations):
    """Compare the last timestamped GMP before 10:00 IST on listing day with actual opening gain."""
    samples=[]
    for listing in listings:
        if listing.get("listing_price") is None or listing.get("listing_gain") is None: continue
        symbol=str(listing.get("symbol") or "").strip().upper()
        if not symbol: continue
        listing_day=parse_date(listing.get("listing_date"))
        if not listing_day: continue
        # IPO listing price discovery runs through the pre-open session and
        # the official opening price is set at 10:00 IST. A GMP snapshot
        # before 10:00 on listing day is therefore still pre-listing.
        cutoff=datetime.combine(listing_day,datetime.min.time().replace(hour=10),
            tzinfo=ZoneInfo("Asia/Kolkata")).astimezone(timezone.utc)
        candidates=[]
        for point in observations:
            if str(point.get("symbol") or "").strip().upper()!=symbol or point.get("gmp") is None: continue
            stamp=parse_gmp_timestamp(point.get("as_of") or point.get("captured_at"))
            if stamp and stamp<cutoff: candidates.append((stamp,point))
        if not candidates: continue
        _,point=max(candidates,key=lambda x:x[0])
        predicted=float(point["gmp"]);actual=float(listing["listing_gain"])
        direction=(predicted>0 and actual>0) or (predicted<0 and actual<0) or (predicted==0 and actual==0)
        samples.append({"symbol":symbol,"segment":listing.get("segment"),
            "gmp":round(predicted,2),"actual_listing_gain":round(actual,2),
            "absolute_error":round(abs(predicted-actual),2),"direction_correct":direction})
    if not samples:
        return {"sample_size":0,"directional_accuracy_pct":None,
            "avg_absolute_error_per_share":None,"by_segment":{}}
    by_segment={}
    for segment in ("Mainboard","SME"):
        group=[x for x in samples if x.get("segment")==segment]
        if group:
            by_segment[segment]={"sample_size":len(group),
                "directional_accuracy_pct":round(sum(x["direction_correct"] for x in group)/len(group)*100,2),
                "avg_absolute_error_per_share":round(sum(x["absolute_error"] for x in group)/len(group),2)}
    return {"sample_size":len(samples),
        "directional_accuracy_pct":round(sum(x["direction_correct"] for x in samples)/len(samples)*100,2),
        "avg_absolute_error_per_share":round(sum(x["absolute_error"] for x in samples)/len(samples),2),
        "by_segment":by_segment,"method":"Latest timestamped GMP strictly before 10:00 IST on listing day vs actual listing-day opening premium; retrospective only."}

def main():
    s=make_session();errors=[];results={}
    specs=[("current","/api/ipo-current-issue",None),("upcoming","/api/all-upcoming-issues",{"category":"ipo"}),
      ("past","/api/public-past-issues",{"from_date":(TODAY-timedelta(days=60)).strftime("%d-%m-%Y"),"to_date":TODAY.strftime("%d-%m-%Y"),"security_type":"all"}),
      ("invits","/api/all-upcoming-issues",{"category":"invits"}),("reits","/api/all-upcoming-issues",{"category":"reits"})]
    for label,path,params in specs:
        try: results[label]=as_list(get_json(s,path,params));print(f"{label}: {len(results[label])} rows")
        except Exception as exc: results[label]=[];errors.append(f"{label}: {type(exc).__name__}: {str(exc)[:250]}");print(errors[-1],file=sys.stderr)
    bse_issues=[]
    try:
        bse_session=requests.Session()
        bse_session.headers.update({"User-Agent":"Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/155.0.0.0 Safari/537.36","Accept":"application/json, text/plain, */*","Accept-Language":"en-US,en;q=0.9","Referer":"https://www.bseindia.com/","Origin":"https://www.bseindia.com","Sec-CH-UA":'"Google Chrome";v="155", "Chromium";v="155", "Not?A_Brand";v="99"',"Sec-CH-UA-Mobile":"?0","Sec-CH-UA-Platform":'"Windows"'})
        response=bse_session.get("https://api.bseindia.com/BseIndiaAPI/api/GetPublicIssue_par_updated/w",
            params={"flag":"1","status":"","exchange":"","ir_flag":"IPO"},timeout=30)
        response.raise_for_status()
        body=response.json()
        bse_issues=body.get("Table",[]) if isinstance(body,dict) else []
        if not isinstance(bse_issues,list): bse_issues=[]
        print(f"BSE public issues: {len(bse_issues)} rows")
        if not bse_issues: errors.append("BSE public issues: endpoint returned no Table rows")
    except Exception as exc:
        errors.append(f"BSE public issues: {type(exc).__name__}: {str(exc)[:250]}")
        print(errors[-1],file=sys.stderr)
    if not any(results.values()) and not bse_issues: raise RuntimeError("All NSE and BSE IPO endpoints failed; preserving last good data file")
    open_rows=normalise_open(s,results["current"],results["upcoming"],bse_issues,results["invits"],results["reits"])
    closed_rows=normalise_closed(s,results["past"])
    gmp_status="unavailable";gmp_by_symbol={};exact_gmp={}
    try:
        print('OPEN_IPO_ISSUERS ' + json.dumps([{'name': x.get('company_name'), 'symbol': x.get('symbol'), 'start_date': x.get('start_date')} for x in open_rows], ensure_ascii=False, default=str))
        if should_fetch_eji_gmp():
            eji_feed=fetch_gmp(s, open_rows)
            exact_gmp=fetch_gmp_for_open(s,open_rows,eji_feed)
            # Never let an older per-IPO response overwrite a newer bulk snapshot.
            # Both feeds are reconciled by the provider's source timestamp.
            eji_feed=merge_gmp_feeds(eji_feed,exact_gmp)
            gmp_by_symbol=merge_gmp_feeds(gmp_by_symbol,eji_feed)
            print(f"EJI GMP feed loaded {len(eji_feed)} keyed records ({len(exact_gmp)} exact-symbol lookups).")
        else:
            print("EJI GMP fetch skipped on push event to preserve the daily API quota.")
    except Exception as exc:
        message=f"EJI GMP: {type(exc).__name__}: {str(exc)[:220]}"
        errors.append(message);print(message,file=sys.stderr)
    try:
        investorgain_feed=fetch_investorgain_gmp()
        gmp_by_symbol=merge_gmp_feeds(gmp_by_symbol,investorgain_feed)
        if investorgain_feed: print(f"InvestorGain public GMP feed loaded {len(investorgain_feed)} issues.")
    except Exception as exc:
        message=f"InvestorGain public GMP: {type(exc).__name__}: {str(exc)[:220]}"
        errors.append(message);print(message,file=sys.stderr)
    try:
        # On code pushes, IPO Guru may refresh up to twice if quota remains;
        # scheduled/manual runs retain the rest of the daily allowance.
        ipoguru_feed=fetch_ipoguru_gmp()
        gmp_by_symbol=merge_gmp_feeds(gmp_by_symbol,ipoguru_feed)
        if ipoguru_feed: print(f"IPO Guru GMP feed loaded {len(ipoguru_feed)} issues.")
    except Exception as exc:
        message=f"IPO Guru GMP: {type(exc).__name__}: {str(exc)[:220]}"
        errors.append(message);print(message,file=sys.stderr)
    # If the live feeds omit an issue (or IPO Guru is skipped by its daily
    # quota), retain the latest saved observation with its original timestamp.
    # Newer live provider quotes always win; old observations remain visibly stale.
    saved_gmp=load_gmp_history_feed()
    gmp_by_symbol=merge_gmp_feeds(gmp_by_symbol,saved_gmp)
    print(f"Saved GMP history fallback available for {len(saved_gmp)} issue identities.")
    matched_open=attach_gmp(open_rows,gmp_by_symbol)
    attach_gmp(closed_rows,gmp_by_symbol)
    print(f"Open IPO GMP matched: {matched_open}/{len(open_rows)} (EJI exact symbol lookups: {len(exact_gmp)}).")
    fresh_count=sum(1 for x in open_rows if x.get("gmp") is not None and x.get("gmp_freshness")=="fresh")
    delayed_count=sum(1 for x in open_rows if x.get("gmp") is not None and x.get("gmp_freshness")=="delayed")
    stale_count=sum(1 for x in open_rows if x.get("gmp") is not None and x.get("gmp_freshness")=="stale")
    if gmp_by_symbol:
        gmp_status=f"Matched {matched_open}/{len(open_rows)} open issues; {fresh_count} fresh, {delayed_count} delayed, {stale_count} stale. EJI and optional IPO Guru feeds; unofficial."
    else:
        gmp_status="No GMP provider returned usable data; values are left unavailable."
    history_by_key=record_gmp_history(open_rows+closed_rows)
    attach_history(open_rows,history_by_key);attach_history(closed_rows,history_by_key)
    listing_archive=record_listing_history(closed_rows)
    all_gmp_observations=[point for points in history_by_key.values() for point in points]
    gmp_accuracy=calculate_gmp_accuracy(listing_archive,all_gmp_observations)
    payload={"generated_at_utc":datetime.now(timezone.utc).isoformat(),"as_of_date":TODAY.isoformat(),
      "source":"NSE/BSE public issue endpoints; EJI and optional IPO Guru GMP feeds (unofficial)",
      "open":open_rows,"closed":closed_rows,
      "gmp_accuracy":gmp_accuracy,
      "gmp_summary":{"matched":sum(1 for x in open_rows if x.get("gmp") is not None),
        "fresh":sum(1 for x in open_rows if x.get("gmp_freshness")=="fresh"),
        "delayed":sum(1 for x in open_rows if x.get("gmp_freshness")=="delayed"),
        "stale":sum(1 for x in open_rows if x.get("gmp_freshness")=="stale"),
        "missing":sum(1 for x in open_rows if x.get("gmp") is None)},
      "source_errors":errors,"notes":{"closed_visibility_days":30,
        "listing_gain_basis":"Listing-day opening price less issue price; upper price band is used if final issue price is not published.",
        "gmp":gmp_status,
        "gmp_warning":"GMP is unofficial, off-exchange, unverified and may be wrong, late or missing. Always inspect the source timestamp.",
        "gmp_history":"Timestamped observations retained for 365 days; duplicate source timestamps are deduplicated.",
        "gmp_sources":"EJI (InvestorGain-derived) and optional IPO Guru API. IPO Guru attribution is required when its API is enabled.",
        "open_statuses":"Open issues are accepting bids; Pre-Apply issues are upcoming and not yet accepting bids.",
        "exchange_coverage":"NSE and BSE Mainboard/SME issues, plus NSE InvIT/REIT category feeds."}}
    OUT.parent.mkdir(parents=True,exist_ok=True);tmp=OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload,ensure_ascii=False,indent=2),encoding="utf-8");tmp.replace(OUT)
    print(f"Wrote {OUT}: open={len(payload['open'])}, closed={len(payload['closed'])}, errors={len(errors)}")

if __name__=="__main__": main()
