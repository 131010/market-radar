import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from ipo.ingest import parse_date, parse_band, retention_ok, listing_gain, is_ipo_row, compact_issue_size, attach_gmp, company_key, fetch_gmp, fetch_gmp_for_open, fetch_eji_listing_open, normalise_bse_row, classify_issue, normalise_open, parse_gmp_timestamp, gmp_freshness, fetch_ipoguru_gmp, merge_gmp_feeds, record_gmp_history, attach_history, fetch_yahoo_listing_open, record_listing_history, calculate_gmp_accuracy, record_listing_history, calculate_gmp_accuracy, record_listing_history, calculate_gmp_accuracy

class IPOIngestTests(unittest.TestCase):
    def test_nse_dates(self):
        self.assertEqual(parse_date("20-DEC-2026"),date(2026,12,20))
        self.assertEqual(parse_date("2026-12-20"),date(2026,12,20))
        self.assertIsNone(parse_date("-"))
    def test_price_band(self):
        self.assertEqual(parse_band("Rs.774 to Rs.819"),(774.0,819.0))
        self.assertEqual(parse_band("₹108"),(108.0,108.0))
        self.assertEqual(parse_band("-"),(None,None))
    def test_30_day_window(self):
        today=date(2026,12,20)
        self.assertTrue(retention_ok(date(2026,11,21),today))
        self.assertFalse(retention_ok(date(2026,11,20),today))
        self.assertTrue(retention_ok(date(2026,12,20),today))
        self.assertFalse(retention_ok(date(2026,11,19),today))
        self.assertFalse(retention_ok(date(2026,12,21),today))
    def test_only_ipo_records(self):
        self.assertTrue(is_ipo_row({"companyName":"Example Limited","issueType":"Fresh Issue"}))
        self.assertTrue(is_ipo_row({"companyName":"Example InvIT Trust","issueType":"Fresh Issue"}))
        self.assertFalse(is_ipo_row({"companyName":"Example Limited","issueType":"NCD"}))

    def test_compact_issue_size(self):
        self.assertEqual(compact_issue_size("Rs. 6,999.84 Lakhs"), "₹70.00 Cr")
        self.assertEqual(compact_issue_size("Initial public offer of 86,418,887 Equity Shares (including anchor allocation)"), "864.19 lakh shares")

    def test_gmp_attaches_only_current_values(self):
        rows = [{"symbol":"ABC","company_name":"ABC Limited"},{"symbol":"XYZ","company_name":"XYZ Limited"}]
        attach_gmp(rows, {"ABC":{"gmp":12.5,"gmp_pct":5.0,"implied_price":262.5,"as_of":"2026-12-20T10:00:00","source":"investorgain.com"}, "NAME:XYZ":{"gmp":None}})
        self.assertEqual(rows[0]["gmp"], 12.5)
        self.assertEqual(rows[0]["gmp_implied_price"], 262.5)
        self.assertIsNone(rows[1]["gmp"])
        self.assertIsNone(rows[1]["gmp_as_of"])

    def test_company_key_ignores_legal_suffixes(self):
        self.assertEqual(company_key("Watrana Rentals Limited"), "WATRANARENTALS")
        self.assertEqual(company_key("Watrana Rentals"), "WATRANARENTALS")

    def test_gmp_fetch_accepts_sme_rows_without_symbols(self):
        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {"status":"success","data":[{
                    "name":"Watrana Rentals",
                    "symbol":None,
                    "gmp":45.0,
                    "gmpPct":18.37,
                    "impliedPrice":290.0,
                    "asOf":"2026-12-20T10:00:00",
                    "source":"investorgain.com"
                }]}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result = fetch_gmp(None)
        rows = [{"symbol":"WATRANA","company_name":"Watrana Rentals Limited"}]
        attach_gmp(rows, result)
        self.assertEqual(rows[0]["gmp"], 45.0)
        self.assertEqual(rows[0]["gmp_pct"], 18.37)
        self.assertEqual(rows[0]["gmp_implied_price"], 290.0)

    def test_exact_issue_gmp_lookup_uses_symbol_and_open_date(self):
        class FakeResponse:
            status_code = 200
            def raise_for_status(self):
                return None
            def json(self):
                return {"status":"success","data":{"symbol":"ABC","latest":{
                    "gmp":22.0,"gmpPct":8.8,"impliedPrice":272.0,
                    "asOf":"2026-12-20T10:00:00","source":"investorgain.com"
                }}}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()) as get:
                result = fetch_gmp_for_open(None, [{
                    "symbol":"ABC","company_name":"ABC Limited","start_date":"2026-12-17"
                }])
        self.assertEqual(result["ABC"]["gmp"], 22.0)
        self.assertEqual(result["ABC"]["implied_price"], 272.0)
        self.assertEqual(get.call_args.kwargs["params"], {"openDate":"2026-12-17"})
        self.assertTrue(get.call_args.args[0].endswith("/api/ipo/ABC/gmp"))

    def test_exact_issue_gmp_lookup_keeps_missing_values_blank(self):
        class FakeResponse:
            status_code = 200
            def raise_for_status(self):
                return None
            def json(self):
                return {"status":"success","data":{"symbol":"ABC","latest":{"gmp":None}}}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result = fetch_gmp_for_open(None, [{"symbol":"ABC","start_date":"2026-12-17"}])
        self.assertEqual(result, {})

    def test_eji_listing_price_fallback_reads_nse_listing_open(self):
        class FakeResponse:
            def raise_for_status(self):
                return None
            def json(self):
                return {"status":"success","data":{"listing":{"open":125.5}}}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result = fetch_eji_listing_open("ABC", date(2026,12,18))
        self.assertEqual(result, 125.5)

    def test_invits_and_reits_are_classified_not_filtered(self):
        self.assertTrue(is_ipo_row({"companyName":"NDR InvIT Trust","issueType":"InvIT"}))
        self.assertEqual(classify_issue({"companyName":"NDR InvIT Trust"}), "InvIT")
        self.assertEqual(classify_issue({"companyName":"Example REIT"}), "REIT")

    def test_bse_pre_apply_row_normalisation(self):
        with patch("ipo.ingest.TODAY", date(2026, 12, 20)):
            row = normalise_bse_row({"Scrip_Name":"Apar Advertisers Limited","Start_Dt":"2026-12-22T00:00:00","End_Dt":"2026-12-24T00:00:00","eXCHANGE_PLATFORM":"SME","Price_Band":"Rs. 71 - 75","Lot_Size":1600})
        self.assertEqual(row["exchange"], "BSE")
        self.assertEqual(row["segment"], "SME")
        self.assertEqual(row["status"], "pre_apply")
        self.assertEqual(row["price_low"], 71.0)
        self.assertEqual(row["lot_size"], 1600)
        self.assertEqual(row["min_investment"], 120000.0)

    def test_nse_upcoming_pre_apply_is_retained(self):
        class FakeSession: pass
        with patch("ipo.ingest.TODAY", date(2026, 12, 20)), patch("ipo.ingest.get_json", return_value={}):
            rows = normalise_open(FakeSession(), [], [{"companyName":"Ecofuel Systems India Limited","symbol":"ECOFUEL","issueStartDate":"21-Dec-2026","issueEndDate":"23-Dec-2026","issuePrice":"Rs. 90 - 95"}])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["status"], "pre_apply")

    def test_cross_listed_bse_issue_merges_with_nse_issue(self):
        class FakeSession: pass
        bse = {"Scrip_Name":"Example Limited","Start_Dt":"2026-12-20T00:00:00","End_Dt":"2026-12-22T00:00:00","eXCHANGE_PLATFORM":"Mainboard","Price_Band":"100 - 110"}
        with patch("ipo.ingest.TODAY", date(2026, 12, 20)), patch("ipo.ingest.get_json", return_value={}):
            rows = normalise_open(FakeSession(), [], [{"companyName":"Example Limited","symbol":"EXAMPLE","issueStartDate":"20-Dec-2026","issueEndDate":"22-Dec-2026","issuePrice":"100 - 110"}], [bse])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["exchange"], "BSE/NSE")
        self.assertEqual(rows[0]["exchanges"], ["BSE", "NSE"])
    def test_listing_gain(self):
        self.assertEqual(listing_gain(100,125),(25,25.0))
        self.assertEqual(listing_gain(100,90),(-10,-10.0))
        self.assertEqual(listing_gain(None,90),(None,None))


    def test_gmp_freshness_uses_source_timestamp(self):
        now=datetime(2026,12,20,12,0,tzinfo=timezone.utc)
        self.assertEqual(gmp_freshness("2026-12-20T10:00:00+00:00",now)[0],"fresh")
        self.assertEqual(gmp_freshness("2026-12-19T18:00:00+00:00",now)[0],"delayed")
        self.assertEqual(gmp_freshness("2026-12-18T10:00:00+00:00",now)[0],"stale")
        self.assertEqual(gmp_freshness(None,now)[0],"unknown")

    def test_ipoguru_bulk_feed_normalisation(self):
        class FakeResponse:
            def raise_for_status(self): return None
            def json(self):
                return {"success":True,"data":[{"name":"Example IPO Limited",
                    "web_url":"https://www.ipoguru.in/ipo/example",
                    "gmp":{"price":"12.5","percentage":"5.0","estimated_listing_price":262.5,
                           "updated_at":"2026-12-20T10:00:00Z"}}]}
        with patch.dict("os.environ",{"IPOGURU_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get",return_value=FakeResponse()) as get:
                result=fetch_ipoguru_gmp()
        self.assertEqual(result["NAME:EXAMPLEIPO"]["gmp"],12.5)
        self.assertEqual(result["NAME:EXAMPLEIPO"]["source"],"IPO Guru")
        self.assertIn("X-API-KEY",get.call_args.kwargs["headers"])

    def test_newest_timestamped_gmp_feed_wins(self):
        old={"gmp":10,"as_of":"2026-12-19T10:00:00Z","source":"EJI"}
        new={"gmp":12,"as_of":"2026-12-20T10:00:00Z","source":"IPO Guru"}
        self.assertEqual(merge_gmp_feeds({"NAME:ABC":old},{"NAME:ABC":new})["NAME:ABC"]["gmp"],12)

    def test_history_deduplicates_source_timestamp(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        now=datetime(2026,12,20,12,0,tzinfo=timezone.utc)
        rows=[{"symbol":"ABC","company_name":"ABC Limited","segment":"Mainboard","gmp":10,
            "gmp_pct":5,"gmp_as_of":"2026-12-20T10:00:00Z","gmp_source":"EJI"}]
        with TemporaryDirectory() as d:
            path=Path(d)/"history.json"
            record_gmp_history(rows,path,now)
            saved=record_gmp_history(rows,path,now+timedelta(minutes=30))
            self.assertEqual(len(saved["ABC"]),1)
            attach_history(rows,saved)
            self.assertEqual(rows[0]["gmp_history"][0]["gmp"],10)

    def test_yahoo_listing_open_exact_date(self):
        class FakeResponse:
            def raise_for_status(self): return None
            def json(self):
                stamp=int(datetime(2026,12,18,tzinfo=timezone.utc).timestamp())
                return {"chart":{"result":[{"timestamp":[stamp],
                    "indicators":{"quote":[{"open":[125.5]}]}}]}}
        with patch("ipo.ingest.requests.get",return_value=FakeResponse()):
            self.assertEqual(fetch_yahoo_listing_open("ABC",date(2026,12,18)),125.5)


    def test_gmp_accuracy_uses_only_pre_listing_quote(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        rows=[{"company_name":"Example Limited","symbol":"ABC","segment":"Mainboard",
            "issue_price":100,"listing_date":"2026-12-18","listing_price":120,
            "listing_price_basis":"NSE bhavcopy","listing_gain":20,"listing_gain_pct":20}]
        observations=[
            {"symbol":"ABC","as_of":"2026-12-17T10:00:00+05:30","gmp":12},
            {"symbol":"ABC","as_of":"2026-12-18T10:00:00+05:30","gmp":40}
        ]
        with TemporaryDirectory() as d:
            archive=record_listing_history(rows,Path(d)/"listing-history.json")
            summary=calculate_gmp_accuracy(archive,observations)
        self.assertEqual(summary["sample_size"],1)
        self.assertEqual(summary["directional_accuracy_pct"],100.0)
        self.assertEqual(summary["avg_absolute_error_per_share"],8.0)

    def test_listing_history_archive_updates_existing_listing(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            path=Path(d)/"listing-history.json"
            row={"symbol":"ABC","listing_date":"2026-12-18","listing_price":120,
                 "listing_gain":20,"listing_gain_pct":20}
            first=record_listing_history([row],path)
            row["listing_price"]=121
            second=record_listing_history([row],path)
        self.assertEqual(len(second),1)
        self.assertEqual(second[0]["listing_price"],121)


    def test_gmp_accuracy_uses_only_pre_listing_quote(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        rows=[{"company_name":"Example Limited","symbol":"ABC","segment":"Mainboard",
            "issue_price":100,"listing_date":"2026-12-18","listing_price":120,
            "listing_price_basis":"NSE bhavcopy","listing_gain":20,"listing_gain_pct":20}]
        observations=[
            {"symbol":"ABC","as_of":"2026-12-17T10:00:00+05:30","gmp":12},
            {"symbol":"ABC","as_of":"2026-12-18T10:00:00+05:30","gmp":40}
        ]
        with TemporaryDirectory() as d:
            archive=record_listing_history(rows,Path(d)/"listing-history.json")
            summary=calculate_gmp_accuracy(archive,observations)
        self.assertEqual(summary["sample_size"],1)
        self.assertEqual(summary["directional_accuracy_pct"],100.0)
        self.assertEqual(summary["avg_absolute_error_per_share"],8.0)

    def test_listing_history_archive_updates_existing_listing(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            path=Path(d)/"listing-history.json"
            row={"symbol":"ABC","listing_date":"2026-12-18","listing_price":120,
                 "listing_gain":20,"listing_gain_pct":20}
            record_listing_history([row],path)
            row["listing_price"]=121
            second=record_listing_history([row],path)
        self.assertEqual(len(second),1)
        self.assertEqual(second[0]["listing_price"],121)


    def test_gmp_accuracy_uses_only_pre_listing_quote(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        rows=[{"company_name":"Example Limited","symbol":"ABC","segment":"Mainboard",
            "issue_price":100,"listing_date":"2026-12-18","listing_price":120,
            "listing_price_basis":"NSE bhavcopy","listing_gain":20,"listing_gain_pct":20}]
        observations=[
            {"symbol":"ABC","as_of":"2026-12-17T10:00:00+05:30","gmp":12},
            {"symbol":"ABC","as_of":"2026-12-18T10:00:00+05:30","gmp":40}
        ]
        with TemporaryDirectory() as d:
            archive=record_listing_history(rows,Path(d)/"listing-history.json")
            summary=calculate_gmp_accuracy(archive,observations)
        self.assertEqual(summary["sample_size"],1)
        self.assertEqual(summary["directional_accuracy_pct"],100.0)
        self.assertEqual(summary["avg_absolute_error_per_share"],8.0)

    def test_listing_history_archive_updates_existing_listing(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            path=Path(d)/"listing-history.json"
            row={"symbol":"ABC","listing_date":"2026-12-18","listing_price":120,
                 "listing_gain":20,"listing_gain_pct":20}
            record_listing_history([row],path)
            row["listing_price"]=121
            second=record_listing_history([row],path)
        self.assertEqual(len(second),1)
        self.assertEqual(second[0]["listing_price"],121)


    def test_attach_gmp_derives_missing_percentage_and_implied_price(self):
        rows=[{"symbol":"ABC","company_name":"ABC Limited","price_high":200}]
        attach_gmp(rows,{"ABC":{"gmp":10,"gmp_pct":None,"implied_price":None,
            "as_of":"2026-12-20T10:00:00Z","source":"EJI"}})
        self.assertEqual(rows[0]["gmp_pct"],5.0)
        self.assertEqual(rows[0]["gmp_implied_price"],210.0)

if __name__=="__main__": unittest.main()
