"""Read-only probe of BSE's independent financial-results RSS/XBRL route."""
from datetime import datetime, timezone
import requests

from bse_financials import RSS_URL, HEADERS, parse_feed, xbrl_instance_url, inspect_xbrl_instance, discover_announcements, inspect_pdf_attachment, PDF_HEADERS, API_HEADERS
from bse_xbrl_mapping import parse_xbrl_rows

def main():
    with requests.Session() as session:
        response = session.get(RSS_URL, headers=HEADERS, timeout=(8, 25))
        print("BSE RSS", f"HTTP {response.status_code}; bytes={len(response.content)}; type={response.headers.get('Content-Type','')}")
        response.raise_for_status()
        records = parse_feed(response.content, limit=8)
        print("RSS records", len(records))
        for params in ({"ScripCode": "545055"}, {"scripcode": "545055"}, {"ScripCode": "500325"}):
            try:
                filtered = session.get(RSS_URL, headers=HEADERS, params=params, timeout=(8, 20))
                filtered_records = parse_feed(filtered.content, limit=20) if filtered.ok else []
                print("BSE RSS FILTER", params, f"HTTP {filtered.status_code}; records={len(filtered_records)}",
                      [item.get("title") for item in filtered_records[:5]])
            except Exception as exc:
                print("BSE RSS FILTER FAILED", params, type(exc).__name__)
        for index, record in enumerate(records, 1):
            instance = xbrl_instance_url(record.get("link"))
            print(f"ITEM {index}", record.get("published"), record.get("title"), "instance=", bool(instance))
            if not instance:
                continue
            try:
                xml = session.get(instance, headers=HEADERS, timeout=(8, 25))
                print("XBRL", f"HTTP {xml.status_code}; bytes={len(xml.content)}")
                xml.raise_for_status()
                inventory = inspect_xbrl_instance(xml.content)
                mapped = parse_xbrl_rows(
                    xml.content, symbol="BSE_PROBE",
                    basis_text=(record.get("description", "") + " " + record.get("title", "")),
                    source_url=instance,
                )
                print("XBRL INVENTORY", {
                    "facts": inventory["fact_count"],
                    "contexts": inventory["context_count"],
                    "fact_names": inventory["fact_names_sample"][:25],
                    "candidate_rows": len(mapped.get("rows", [])),
                    "mapped_row_samples": [{"statement": row["statement"], "period_type": row["period_type"], "period_end": row["period_end"], "basis": row["basis"], "metric_count": len(row["data"])} for row in mapped.get("rows", [])[:4]],
                    "mapping_reason": mapped.get("reason"),
                    "periods": mapped.get("periods", []),
                })
                break
            except Exception as exc:
                print("XBRL FAILED", type(exc).__name__, str(exc)[:180])
        try:
            announcements = discover_announcements(session, limit=10, days=30)
            print("BSE ANNOUNCEMENTS", {
                "rows_checked": announcements["rows_checked"],
                "reported_total_rows": announcements["reported_total_rows"],
                "pages_requested": announcements["pages_requested"],
                "records": announcements["records"][:5],
            })
            first_record = announcements["records"][0] if announcements["records"] else None
            if first_record and first_record.get("news_id") and first_record.get("scrip_code"):
                generated_url = (
                    "https://www.bseindia.com/Msource/90D/CorpXbrlGen.aspx"
                    f"?Bsenewid={first_record['news_id']}&Scripcode={first_record['scrip_code']}"
                )
                generated = session.get(generated_url, headers=PDF_HEADERS, timeout=(8, 30))
                print("BSE GENERATED XBRL", {
                    "url": generated_url, "http_status": generated.status_code,
                    "content_type": generated.headers.get("Content-Type", ""),
                    "bytes": len(generated.content), "preview": generated.content[:160].decode("utf-8", errors="replace"),
                })
                if generated.ok and generated.content:
                    try:
                        mapped = parse_xbrl_rows(
                            generated.content, symbol="BSE_PROBE",
                            basis_text=first_record.get("subject", ""),
                            source_url=generated_url,
                        )
                        print("BSE GENERATED XBRL PARSE", {
                            "rows": len(mapped.get("rows", [])),
                            "samples": [{"statement": row["statement"], "period_type": row["period_type"],
                                         "period_end": row["period_end"], "basis": row["basis"],
                                         "metric_count": len(row["data"])} for row in mapped.get("rows", [])[:6]],
                            "reason": mapped.get("reason"),
                        })
                    except Exception as exc:
                        print("BSE GENERATED XBRL PARSE FAILED", type(exc).__name__, str(exc)[:240])
            for record in announcements["records"][:3]:
                print("BSE PDF INSPECTION", inspect_pdf_attachment(session, record))
            from diagnose_bse_financials import inspect_announcements
            targeted = inspect_announcements(session, scrip_code="545055", limit=5, days=30)
            print("BSE TARGETED DIAGNOSTIC", targeted)
            for scrip_code in ("545055", "500325"):
                for endpoint in ("QuarterlyRslts/w", "AnnualReport/w"):
                    try:
                        result = session.get(
                            "https://api.bseindia.com/BseIndiaAPI/api/" + endpoint,
                            params={"scripcode": scrip_code}, headers=API_HEADERS, timeout=(8, 25),
                        )
                        try:
                            payload = result.json()
                            keys = sorted(payload.keys()) if isinstance(payload, dict) else type(payload).__name__
                            table = payload.get("Table") if isinstance(payload, dict) else None
                            sample = table[:2] if isinstance(table, list) else str(payload)[:500]
                        except Exception:
                            keys, sample = "non-json", result.text[:500]
                        print("BSE STRUCTURED RESULTS", {
                            "endpoint": endpoint, "scrip_code": scrip_code, "http_status": result.status_code,
                            "content_type": result.headers.get("Content-Type", ""), "keys": keys, "sample": sample,
                        })
                    except Exception as exc:
                        print("BSE STRUCTURED RESULTS FAILED", endpoint, scrip_code, type(exc).__name__, str(exc)[:180])
            if targeted.get("sample_rows"):
                xml_name = targeted["sample_rows"][0].get("xml_name")
                if xml_name:
                    for suffix in ("", ".xml", ".xbrl"):
                        candidate_url = "https://www.bseindia.com/xml-data/corpfiling/AttachLive/" + xml_name + suffix
                        try:
                            candidate = session.get(candidate_url, headers=HEADERS, timeout=(8, 15))
                            print("BSE XML_NAME PATH", suffix or "(no suffix)",
                                  f"HTTP {candidate.status_code}; type={candidate.headers.get('Content-Type','')}; bytes={len(candidate.content)}; xml={candidate.content[:100].lstrip().startswith(b'<?xml')}")
                        except Exception as exc:
                            print("BSE XML_NAME PATH FAILED", suffix, type(exc).__name__)
                    for suffix in (".html", ".xml"):
                        candidate_url = "https://www.bseindia.com/XBRLFILES/IFIndasDuplicateUploadDocument/" + xml_name + suffix
                        try:
                            candidate = session.get(candidate_url, headers=HEADERS, timeout=(8, 15))
                            print("BSE XBRLFILES XML_NAME PATH", suffix,
                                  f"HTTP {candidate.status_code}; type={candidate.headers.get('Content-Type','')}; bytes={len(candidate.content)}")
                            if candidate.ok and suffix == ".html":
                                sibling = candidate_url[:-5] + ".xml"
                                xml_response = session.get(sibling, headers=HEADERS, timeout=(8, 15))
                                print("BSE XBRLFILES SIBLING XML",
                                      f"HTTP {xml_response.status_code}; type={xml_response.headers.get('Content-Type','')}; bytes={len(xml_response.content)}")
                        except Exception as exc:
                            print("BSE XBRLFILES PATH FAILED", suffix, type(exc).__name__)
        except Exception as exc:
            print("BSE ANNOUNCEMENTS FAILED", type(exc).__name__, str(exc)[:240])

if __name__ == "__main__":
    main()
