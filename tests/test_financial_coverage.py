import unittest

from scripts.audit_financial_coverage import build_ledger, EXPECTED


class FinancialCoverageLedgerTests(unittest.TestCase):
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
            {"symbol": "FULL", "statement": s, "period_type": ("quarterly" if p == "periodic" else p), "period_end": "2026-03-31"}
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
        self.assertEqual(by_symbol["NONE"]["status"], "not_available")
        self.assertIn("NSE returned no financial filings", by_symbol["NONE"]["reason"])
        self.assertIn("Screener.in last-resort fallback has not yet been attempted", by_symbol["NONE"]["reason"])
        self.assertEqual(by_symbol["WAIT"]["status"], "not_attempted")
        self.assertIn("unprocessed coverage queue", by_symbol["WAIT"]["reason"])
        self.assertEqual(by_symbol["ETF"]["status"], "not_applicable")
        self.assertEqual(ledger["universe_count"], 5)

    def test_rights_entitlement_is_not_treated_as_an_operating_issuer(self):
        stock = [{
            "symbol": "WCART-RE",
            "company_name": "Womancart Ltd-RE",
            "security_type": "equity",
        }]
        company = build_ledger(stock, [], [])["companies"][0]
        self.assertEqual(company["status"], "not_applicable")
        self.assertIn("rights entitlement", company["reason"].lower())


class FinancialCoverageFrequencyTests(unittest.TestCase):
    def test_half_yearly_income_satisfies_periodic_reporting_without_being_counted_as_quarterly(self):
        stock = [{"symbol": "HALF", "company_name": "Half Year Co", "security_type": "sme"}]
        rows = [
            {"symbol": "HALF", "statement": "income", "period_type": "annual", "period_end": "2026-03-31"},
            {"symbol": "HALF", "statement": "income", "period_type": "quarterly", "period_end": "2026-09-30",
             "normalized_data": {"reporting_frequency": "half_yearly"}},
            {"symbol": "HALF", "statement": "balance_sheet", "period_type": "annual", "period_end": "2026-03-31"},
            {"symbol": "HALF", "statement": "cash_flow", "period_type": "annual", "period_end": "2026-03-31"},
        ]
        company = build_ledger(stock, [], rows)["companies"][0]
        self.assertEqual(company["status"], "covered")
        self.assertEqual(company["categories_available"], 4)
        self.assertEqual(company["periods"]["income_quarterly"]["count"], 0)
        self.assertEqual(company["periods"]["income_half_yearly"]["count"], 1)
        self.assertIn("half-yearly results", company["reason"].lower())


class FinancialCoverageSourceReasonTests(unittest.TestCase):
    def test_no_data_is_unverified_until_screener_fallback_runs(self):
        stock = [{"symbol": "UNVERIFIED", "company_name": "Unverified Co", "security_type": "equity"}]
        state = [{"symbol": "UNVERIFIED", "status": "no_data", "provider": "Yahoo Finance via yfinance"}]
        company = build_ledger(stock, state, [])["companies"][0]
        self.assertEqual(company["status"], "not_available")
        self.assertIn("Screener.in last-resort fallback has not yet been attempted", company["reason"])

    def test_partial_company_explains_if_screener_fallback_has_not_run(self):
        stock = [{"symbol": "PART", "company_name": "Partial Co", "security_type": "equity"}]
        state = [{"symbol": "PART", "status": "partial", "provider": "Yahoo Finance via yfinance",
                  "error": "NSE note: NSE skipped for this run after repeated outages; Yahoo used"}]
        rows = [{"symbol": "PART", "statement": "income", "period_type": "annual", "period_end": "2026-03-31"}]
        company = build_ledger(stock, state, rows)["companies"][0]
        self.assertEqual(company["status"], "partial")
        self.assertIn("Screener.in last-resort fallback has not yet been attempted", company["reason"])
        self.assertIn("not proof", company["reason"])

    def test_no_data_after_screener_check_has_a_source_reason(self):
        stock = [{"symbol": "EMPTY", "company_name": "Empty Co", "security_type": "equity"}]
        state = [{"symbol": "EMPTY", "status": "no_data", "provider": "Yahoo Finance via yfinance, Screener.in",
                  "error": "Screener.in page loaded but no supported financial statement tables were found"}]
        company = build_ledger(stock, state, [])["companies"][0]
        self.assertEqual(company["status"], "no_data")
        self.assertIn("Screener.in page loaded", company["reason"])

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
