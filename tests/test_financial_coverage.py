import unittest

from scripts.audit_financial_coverage import build_ledger, EXPECTED


class FinancialCoverageLedgerTests(unittest.TestCase):
    def test_source_outage_is_not_misreported_as_confirmed_no_data(self):
        stocks = [{"symbol": "OUTAGE", "company_name": "Outage Co", "security_type": "equity"}]
        states = [{"symbol": "OUTAGE", "status": "no_data", "provider": "Yahoo Finance via yfinance",
                   "error": "NSE note: NSE skipped for this run after repeated outages; Yahoo used"}]
        ledger = build_ledger(stocks, states, [])
        item = ledger["companies"][0]
        self.assertEqual(item["status"], "error")
        self.assertIn("Screener.in last-resort fallback has not yet been attempted", item["reason"])

    def test_partial_company_explains_if_screener_fallback_has_not_run(self):
        stocks = [{"symbol": "PART", "company_name": "Partial Co", "security_type": "equity"}]
        states = [{"symbol": "PART", "status": "partial", "provider": "Yahoo Finance via yfinance",
                   "error": "NSE note: NSE skipped for this run after repeated outages; Yahoo used"}]
        statement_rows = [{"symbol": "PART", "statement": "income", "period_type": "annual", "period_end": "2026-03-31"}]
        ledger = build_ledger(stocks, states, statement_rows)
        item = ledger["companies"][0]
        self.assertEqual(item["status"], "partial")
        self.assertIn("Screener.in last-resort fallback has not yet been attempted", item["reason"])
        self.assertIn("not proof", item["reason"])

    def test_every_security_gets_an_explicit_status_and_reason(self):
        stocks = [
            {"symbol": "FULL", "company_name": "Full Co", "security_type": "equity"},
            {"symbol": "PART", "company_name": "Partial Co", "security_type": "sme"},
            {"symbol": "NONE", "company_name": "No Data Co", "security_type": "equity"},
            {"symbol": "WAIT", "company_name": "Waiting Co", "security_type": "equity"},
            {"symbol": "ETF", "company_name": "Fund", "security_type": "etf"},
        ]
        states = [
            {"symbol": "FULL", "status": "success", "last_success_at": "2026-12-25T10:00:00Z"},
            {"symbol": "PART", "status": "partial", "error": "quarterly_cashflow: provider timeout"},
            {"symbol": "NONE", "status": "no_data", "error": "NSE returned no financial filings"},
        ]
        statement_rows = [
            {"symbol": "FULL", "statement": s, "period_type": p, "period_end": "2026-03-31"}
            for s, p in EXPECTED
        ] + [
            {"symbol": "PART", "statement": "income", "period_type": "annual", "period_end": "2026-03-31"},
        ]
        ledger = build_ledger(stocks, states, statement_rows)
        by_symbol = {item["symbol"]: item for item in ledger["companies"]}
        self.assertEqual(by_symbol["FULL"]["status"], "covered")
        self.assertEqual(by_symbol["FULL"]["categories_available"], 4)
        self.assertEqual(by_symbol["FULL"]["categories_expected"], 4)
        self.assertEqual(by_symbol["FULL"]["optional_categories_expected"], 2)
        self.assertIn("quarterly cash flow", by_symbol["FULL"]["reason"].lower())
        self.assertEqual(by_symbol["PART"]["status"], "partial")
        self.assertIn("provider timeout", by_symbol["PART"]["reason"])
        self.assertEqual(by_symbol["NONE"]["status"], "no_data")
        self.assertIn("NSE returned no financial filings", by_symbol["NONE"]["reason"])
        self.assertEqual(by_symbol["WAIT"]["status"], "not_attempted")
        self.assertIn("unprocessed coverage queue", by_symbol["WAIT"]["reason"])
        self.assertEqual(by_symbol["ETF"]["status"], "not_applicable")
        self.assertEqual(ledger["universe_count"], 5)


class FinancialCoverageSourceReasonTests(unittest.TestCase):
    def test_nse_outage_is_not_mislabelled_as_company_no_data(self):
        stock = [{"symbol": "MISSING", "company_name": "Missing Co", "security_type": "equity"}]
        state = [{
            "symbol": "MISSING", "status": "no_data",
            "error": "NSE note: NSE skipped for this run after repeated outages; Yahoo used",
            "provider": "Yahoo Finance via yfinance",
        }]
        ledger = build_ledger(stock, state, [])
        company = ledger["companies"][0]
        self.assertEqual(company["status"], "error")
        self.assertIn("provider-access gap", company["reason"])
        self.assertIsNone(company["provider"])
        self.assertEqual(company["attempted_providers"], "Yahoo Finance via yfinance")


if __name__ == "__main__":
    unittest.main()
