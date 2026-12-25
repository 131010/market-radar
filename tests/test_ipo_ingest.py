import json
import unittest
from datetime import date, datetime, timedelta, timezone
from unittest.mock import patch
from ipo.ingest import parse_date, parse_band, retention_ok, listing_gain, is_ipo_row, compact_issue_size, attach_gmp, company_key, fetch_gmp, fetch_gmp_for_open, fetch_investorgain_gmp, fetch_eji_listing_open, normalise_bse_row, classify_issue, normalise_open, normalise_closed, parse_gmp_timestamp, gmp_freshness, fetch_ipoguru_gmp, should_fetch_ipoguru_gmp, should_fetch_eji_gmp, merge_gmp_feeds, record_gmp_history, attach_history, load_gmp_history_feed, reserve_provider_request, fetch_yahoo_listing_open, record_listing_history, calculate_gmp_accuracy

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

    def test_eji_bulk_feed_keeps_newest_duplicate_quote(self):
        class FakeResponse:
            def raise_for_status(self): return None
            def json(self):
                return {"status":"success","data":[
                    {"name":"Carlsberg India","symbol":"CARLSBERG",
                     "gmp":90,"gmpPct":21.18,"impliedPrice":515,
                     "asOf":"2026-12-20T04:12:00"},
                    {"name":"Carlsberg India Limited","symbol":"CARLSBERG",
                     "gmp":106,"gmpPct":24.94,"impliedPrice":531,
                     "asOf":"2026-12-17T08:02:00"}
                ]}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result = fetch_gmp(None)
        self.assertEqual(result["CARLSBERG"]["gmp"], 90)
        self.assertEqual(result["NAME:CARLSBERG"]["gmp"], 90)
        self.assertEqual(result["NAME:CARLSBERG"]["as_of"], "2026-12-20T04:12:00")

    def test_eji_bulk_feed_accepts_flat_and_nested_timestamp_fields(self):
        class FakeResponse:
            def raise_for_status(self): return None
            def json(self):
                return {"status":"success","data":[
                    {"name":"Example Limited","symbol":"EXAMPLE","gmp":12,
                     "asOf":"2026-12-20T10:00:00"},
                    {"name":"Nested Limited","symbol":"NESTED","latest":{
                     "gmp":15,"gmpPct":5,"impliedPrice":315,
                     "asOf":"2026-12-20T11:00:00","source":"investorgain.com"}}
                ]}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result=fetch_gmp(None)
        self.assertEqual(result["EXAMPLE"]["as_of"], "2026-12-20T10:00:00")
        self.assertEqual(result["NESTED"]["gmp"], 15)
        self.assertEqual(result["NESTED"]["as_of"], "2026-12-20T11:00:00")

    def test_exact_issue_lookup_skips_symbols_already_covered_by_bulk_feed(self):
        bulk={"ABC":{"gmp":22.0,"as_of":"2026-12-25T10:00:00Z"}}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get") as get:
                result=fetch_gmp_for_open(None,[{
                    "symbol":"ABC","company_name":"ABC Limited","start_date":"2026-12-25"
                }],bulk)
        self.assertEqual(result,{})
        get.assert_not_called()

    def test_exact_issue_lookup_is_capped_to_one_request_per_run(self):
        class FakeResponse:
            status_code=200
            def raise_for_status(self): return None
            def json(self):
                return {"status":"success","data":{"latest":{
                    "gmp":10,"asOf":"2026-12-25T10:00:00Z"
                }}}
        rows=[
            {"symbol":"ABC","company_name":"ABC Limited","start_date":"2026-12-25"},
            {"symbol":"XYZ","company_name":"XYZ Limited","start_date":"2026-12-25"}
        ]
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key","IPO_GMP_TEST_MODE":"1"}):
            with patch("ipo.ingest.requests.get",return_value=FakeResponse()) as get:
                result=fetch_gmp_for_open(None,rows)
        self.assertEqual(list(result),["ABC"])
        self.assertEqual(get.call_count,1)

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

    def test_exact_issue_gmp_lookup_unwraps_double_nested_latest(self):
        class FakeResponse:
            status_code = 200
            def raise_for_status(self): return None
            def json(self):
                return {"status":"success","data":{"symbol":"ABC","history":[],
                    "latest":{"symbol":"ABC","history":[],"latest":{
                        "gmp":24.5,"gmpPct":9.8,"impliedPrice":274.5,
                        "asOf":"2026-12-25T12:02:00","source":"investorgain.com"}}}}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result=fetch_gmp_for_open(None,[{"symbol":"ABC","start_date":"2026-12-28"}])
        self.assertEqual(result["ABC"]["gmp"],24.5)
        self.assertEqual(result["ABC"]["as_of"],"2026-12-25T12:02:00")

    def test_exact_issue_gmp_uses_newest_dated_history_if_latest_is_empty(self):
        class FakeResponse:
            status_code = 200
            def raise_for_status(self): return None
            def json(self):
                return {"status":"success","data":{"symbol":"ABC","history":[],
                    "latest":{"history":[
                        {"gmp":18,"asOf":"2026-12-24T08:00:00","source":"investorgain.com"},
                        {"gmp":21,"asOf":"2026-12-25T08:00:00","source":"investorgain.com"}],
                        "latest":{"gmp":None}}}}
        with patch.dict("os.environ", {"EJI_API_KEY":"test-key"}):
            with patch("ipo.ingest.requests.get", return_value=FakeResponse()):
                result=fetch_gmp_for_open(None,[{"symbol":"ABC","start_date":"2026-12-28"}])
        self.assertEqual(result["ABC"]["gmp"],21)
        self.assertEqual(result["ABC"]["as_of"],"2026-12-25T08:00:00")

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

    def test_eji_requests_are_skipped_on_push_but_allowed_on_schedule_and_manual(self):
        with patch.dict("os.environ", {"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"push"}):
            self.assertFalse(should_fetch_eji_gmp())
        with patch.dict("os.environ", {"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"schedule"}):
            self.assertTrue(should_fetch_eji_gmp())
        with patch.dict("os.environ", {"GITHUB_ACTIONS":"true","GITHUB_EVENT_NAME":"workflow_dispatch"}):
            self.assertTrue(should_fetch_eji_gmp())

    def test_ipoguru_push_uses_only_an_unused_daily_request(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        now=datetime(2026,12,25,10,0,tzinfo=timezone.utc)
        with TemporaryDirectory() as d:
            path=Path(d)/"gmp-history.json"
            self.assertTrue(should_fetch_ipoguru_gmp(now,event="push",path=path))
            path.write_text(json.dumps({"provider_usage":{
                "date":"2026-12-25","counts":{"IPO_GURU":1}
            }}),encoding="utf-8")
            self.assertTrue(should_fetch_ipoguru_gmp(now,event="push",path=path))
            path.write_text(json.dumps({"provider_usage":{
                "date":"2026-12-25","counts":{"IPO_GURU":2}
            }}),encoding="utf-8")
            self.assertFalse(should_fetch_ipoguru_gmp(now,event="push",path=path))

    def test_ipoguru_free_tier_schedule_is_limited_to_eight_calls_daily(self):
        from datetime import datetime, timezone
        self.assertTrue(should_fetch_ipoguru_gmp(datetime(2026,12,21,0,17,tzinfo=timezone.utc),"schedule"))
        self.assertTrue(should_fetch_ipoguru_gmp(datetime(2026,12,21,21,17,tzinfo=timezone.utc),"schedule"))
        self.assertFalse(should_fetch_ipoguru_gmp(datetime(2026,12,21,1,17,tzinfo=timezone.utc),"schedule"))
        self.assertTrue(should_fetch_ipoguru_gmp(datetime(2026,12,21,0,59,tzinfo=timezone.utc),"schedule"))
        self.assertFalse(should_fetch_ipoguru_gmp(datetime(2026,12,21,2,17,tzinfo=timezone.utc),"schedule"))
        self.assertTrue(should_fetch_ipoguru_gmp(datetime(2026,12,21,1,47,tzinfo=timezone.utc),"workflow_dispatch"))
        # One push may use the daily Guru request if no call has been made yet.
        self.assertTrue(should_fetch_ipoguru_gmp(datetime(2026,12,21,0,17,tzinfo=timezone.utc),"push"))

    def test_investorgain_public_bulk_feed_parses_html_quote_and_timestamp(self):
        class FakeResponse:
            status_code=200
            def raise_for_status(self): return None
            def json(self):
                return {"reportTableData":[{
                    "Name":'<a href="/ipo/conceptia-ipo/">Conceptia Technologies</a>',
                    "GMP":"&#8377;<b>20</b> (24.69%)",
                    "Updated-On":"25 Dec, 10:30 AM",
                    "~urlrewrite_folder_name":"/ipo/conceptia-ipo/"
                }]}
        with patch("ipo.ingest.requests.get",return_value=FakeResponse()) as get:
            result=fetch_investorgain_gmp()
        quote=result["NAME:CONCEPTIATECHNOLOGIES"]
        self.assertEqual(quote["gmp"],20.0)
        self.assertEqual(quote["gmp_pct"],24.69)
        self.assertEqual(quote["source"],"InvestorGain")
        self.assertIn("data-read/331/",get.call_args.args[0])

    def test_ipoguru_bulk_feed_normalisation(self):
        class FakeResponse:
            def raise_for_status(self): return None
            def json(self):
                return {"success":True,"data":[{"name":"Example IPO Limited",
                    "web_url":"https://www.ipoguru.in/ipo/example",
                    "gmp":{"price":"12.5","percentage":"5.0%","estimated_listing_price":262.5,
                           "updated_at_label":"20 Dec, 11:05 AM IST"}}]}
        with patch.dict("os.environ",{"IPOGURU_API_KEY":"test-key"}):
            with patch("ipo.ingest.should_fetch_ipoguru_gmp",return_value=True):
                with patch("ipo.ingest.requests.get",return_value=FakeResponse()) as get:
                    result=fetch_ipoguru_gmp()
        self.assertEqual(result["NAME:EXAMPLEIPO"]["gmp"],12.5)
        self.assertEqual(result["NAME:EXAMPLEIPO"]["source"],"IPO Guru")
        self.assertEqual(result["NAME:EXAMPLEIPO"]["gmp_pct"],5.0)
        self.assertTrue(result["NAME:EXAMPLEIPO"]["as_of"].startswith("2026-12-20T"))
        self.assertIn("X-API-KEY",get.call_args.kwargs["headers"])
        self.assertNotIn("params",get.call_args.kwargs)

    def test_eji_response_parser_unwraps_nested_latest_and_history(self):
        from ipo.ingest import extract_latest_gmp_quote
        nested={"latest":{"history":[
            {"gmp":18,"asOf":"2026-12-24T08:00:00"},
            {"gmp":21,"asOf":"2026-12-25T08:00:00"}],
            "latest":{"gmp":None}}}
        quote=extract_latest_gmp_quote(nested)
        self.assertEqual(quote["gmp"],21)
        self.assertEqual(quote["asOf"],"2026-12-25T08:00:00")

    def test_recording_gmp_history_preserves_provider_quota_ledger(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d:
            path=Path(d)/"history.json"
            path.write_text(json.dumps({"version":1,"retention_days":365,"observations":[],
                "provider_usage":{"date":"2026-12-25","counts":{"EJI":5}}}),encoding="utf-8")
            record_gmp_history([],path,datetime(2026,12,25,10,tzinfo=timezone.utc))
            saved=json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(saved["provider_usage"]["counts"]["EJI"],5)

    def test_closed_ipo_listing_fallback_does_not_spend_eji_gmp_quota(self):
        row={"symbol":"ABC","companyName":"ABC Limited","securityType":"EQ",
             "ipoEndDate":"2026-12-20","listingDate":"2026-12-23","issuePrice":"100"}
        with patch("ipo.ingest.TODAY",date(2026,12,25)), \
             patch("ipo.ingest.fetch_listing_open",return_value=None), \
             patch("ipo.ingest.fetch_yahoo_listing_open",return_value=None), \
             patch("ipo.ingest.fetch_eji_listing_open",side_effect=AssertionError("must not call EJI")):
            result=normalise_closed(None,[row])
        self.assertEqual(len(result),1)
        self.assertIsNone(result[0]["listing_price"])

    def test_provider_request_budget_is_persistent_and_resets_daily(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        with TemporaryDirectory() as d, patch.dict("os.environ",{"GITHUB_ACTIONS":"true"},clear=True):
            path=Path(d)/"gmp-history.json"
            day=datetime(2026,12,25,9,tzinfo=timezone.utc)
            self.assertTrue(reserve_provider_request("EJI",2,path,day))
            self.assertTrue(reserve_provider_request("EJI",2,path,day))
            self.assertFalse(reserve_provider_request("EJI",2,path,day))
            saved=json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["provider_usage"]["counts"]["EJI"],2)
            next_day=day+timedelta(days=1)
            self.assertTrue(reserve_provider_request("EJI",2,path,next_day))
            saved=json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(saved["provider_usage"]["date"],"2026-12-26")
            self.assertEqual(saved["provider_usage"]["counts"]["EJI"],1)

    def test_saved_gmp_history_fills_missing_live_provider_quotes(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from ipo.ingest import load_gmp_history_feed
        with TemporaryDirectory() as d:
            path=Path(d)/"history.json"
            path.write_text(json.dumps({"observations":[
                {"key":"ABC","symbol":"ABC","company_name":"ABC Limited","gmp":14,
                 "gmp_pct":7,"as_of":"2026-12-21T20:00:00+00:00",
                 "captured_at":"2026-12-21T20:05:00+00:00","source":"IPO Guru"}
            ]}),encoding="utf-8")
            fallback=load_gmp_history_feed(path)
        self.assertEqual(fallback["ABC"]["gmp"],14)
        self.assertEqual(fallback["ABC"]["source"],"IPO Guru")
        self.assertEqual(fallback["ABC"]["as_of"],"2026-12-21T20:00:00+00:00")
        self.assertTrue(fallback["ABC"]["history_fallback"])

    def test_new_live_quote_overrides_older_saved_gmp_history(self):
        old={"gmp":14,"as_of":"2026-12-21T20:00:00+00:00","source":"IPO Guru"}
        new={"gmp":17,"as_of":"2026-12-22T02:00:00+00:00","source":"EJI"}
        self.assertEqual(merge_gmp_feeds({"ABC":new},{"ABC":old})["ABC"]["gmp"],17)

    def test_newest_timestamped_gmp_feed_wins(self):
        old={"gmp":10,"as_of":"2026-12-19T10:00:00Z","source":"EJI"}
        new={"gmp":12,"as_of":"2026-12-20T10:00:00Z","source":"IPO Guru"}
        self.assertEqual(merge_gmp_feeds({"NAME:ABC":old},{"NAME:ABC":new})["NAME:ABC"]["gmp"],12)

    def test_older_exact_issue_quote_cannot_overwrite_newer_bulk_quote(self):
        bulk={"gmp":26,"as_of":"2026-12-20T10:30:00+05:30","source":"InvestorGain bulk"}
        exact_old={"gmp":21,"as_of":"2026-12-17T08:02:00+05:30","source":"InvestorGain exact"}
        merged=merge_gmp_feeds({"ABC":bulk},{"ABC":exact_old})
        self.assertEqual(merged["ABC"]["gmp"],26)
        self.assertEqual(merged["ABC"]["as_of"],bulk["as_of"])

    def test_newer_exact_issue_quote_replaces_older_bulk_quote(self):
        bulk={"gmp":21,"as_of":"2026-12-17T08:02:00+05:30","source":"InvestorGain bulk"}
        exact_new={"gmp":26,"as_of":"2026-12-20T10:30:00+05:30","source":"InvestorGain exact"}
        merged=merge_gmp_feeds({"ABC":bulk},{"ABC":exact_new})
        self.assertEqual(merged["ABC"]["gmp"],26)
        self.assertEqual(merged["ABC"]["as_of"],exact_new["as_of"])

    def test_undated_quote_cannot_overwrite_dated_quote(self):
        dated={"gmp":26,"as_of":"2026-12-20T10:30:00+05:30","source":"EJI"}
        undated={"gmp":21,"as_of":None,"source":"IPO Guru"}
        merged=merge_gmp_feeds({"ABC":dated},{"ABC":undated})
        self.assertEqual(merged["ABC"]["gmp"],26)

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
            {"symbol":"ABC","as_of":"2026-12-18T09:37:00+05:30","gmp":15},
            {"symbol":"ABC","as_of":"2026-12-18T10:00:00+05:30","gmp":40}
        ]
        with TemporaryDirectory() as d:
            archive=record_listing_history(rows,Path(d)/"listing-history.json")
            summary=calculate_gmp_accuracy(archive,observations)
        self.assertEqual(summary["sample_size"],1)
        self.assertEqual(summary["directional_accuracy_pct"],100.0)
        self.assertEqual(summary["avg_absolute_error_per_share"],5.0)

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


    def test_attach_gmp_derives_missing_percentage_and_implied_price(self):
        rows=[{"symbol":"ABC","company_name":"ABC Limited","price_high":200}]
        attach_gmp(rows,{"ABC":{"gmp":10,"gmp_pct":None,"implied_price":None,
            "as_of":"2026-12-20T10:00:00Z","source":"EJI"}})
        self.assertEqual(rows[0]["gmp_pct"],5.0)
        self.assertEqual(rows[0]["gmp_implied_price"],210.0)

if __name__=="__main__": unittest.main()
