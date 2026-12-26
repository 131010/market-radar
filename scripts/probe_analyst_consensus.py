"""Coverage probe for IndianAPI analyst-view fields.

Reads 10 companies and prints field names, types and coverage only.
It prints no rating values and writes nothing to the database.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

URL = "https://stock.indianapi.in/stock"
SAMPLE = [
    "Reliance Industries", "TCS", "HDFC Bank", "Infosys",        # large
    "Federal Bank", "Persistent Systems", "Ashok Leyland",       # mid
    "CDSL", "Cyient", "Sonata Software",                         # small
]
FIELDS = ("analystView", "recosBar")


def shape(value, depth=0):
    """Describe structure without exposing any values."""
    if depth > 4:
        return "..."
    if isinstance(value, dict):
        return {k: shape(v, depth + 1) for k, v in value.items()}
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value else []
    return type(value).__name__


def fetch(name, key):
    url = f"{URL}?{urllib.parse.urlencode({'name': name})}"
    req = urllib.request.Request(url, headers={"X-Api-Key": key, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as res:
        return json.load(res)


def main():
    key = os.environ.get("INDIANAPI_KEY", "").strip()
    if not key:
        sys.exit("INDIANAPI_KEY is not set")
    covered = 0
    shown = set()
    for name in SAMPLE:
        try:
            data = fetch(name, key)
        except urllib.error.HTTPError as err:
            if err.code in (400, 401, 429):
                sys.exit(f"Stopped: HTTP {err.code} (check the key and quota)")
            print(f"{name}: HTTP {err.code}")
            continue
        except (urllib.error.URLError, TimeoutError, ValueError) as err:
            print(f"{name}: request failed ({type(err).__name__})")
            continue
        finally:
            time.sleep(1.5)
        if not isinstance(data, dict):
            print(f"{name}: unexpected response type")
            continue
        present = [f for f in FIELDS if data.get(f)]
        covered += bool(present)
        print(f"{name}: matched={data.get('companyName')!r} fields={present or 'none'}")
        for field in present:
            if field not in shown:
                shown.add(field)
                print(f"  shape of {field}: {json.dumps(shape(data[field]))}")
    print(f"Coverage: {covered}/{len(SAMPLE)}")
    if not covered:
        sys.exit("No analyst fields returned for any sample company")


if __name__ == "__main__":
    main()
