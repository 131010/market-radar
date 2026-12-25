import unittest

from scripts.refresh_company_financials import (
    CORE_CATEGORIES,
    determine_refresh_status,
    missing_statement_fallback,
)


class CompanyFinancialRefreshFallbackTests(unittest.TestCase):
    def test_screener_fallback_targets_the_four_core_categories(self):
        self.assertEqual(len(CORE_CATEGORIES), 4)
        self.assertIn(("income", "quarterly"), CORE_CATEGORIES)
        self.assertNotIn(("cash_flow", "quarterly"), CORE_CATEGORIES)

    def test_fallback_does_not_replace_an_existing_provider_category(self):
        primary = [{"statement": "income", "period_type": "annual", "provider": "NSE"}]
        fallback = [
            {"statement": "income", "period_type": "annual", "provider": "Screener.in"},
            {"statement": "cash_flow", "period_type": "annual", "provider": "Screener.in"},
        ]
        result = missing_statement_fallback(primary, fallback)
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["provider"], "NSE")
        self.assertEqual(result[1]["provider"], "Screener.in")

    def test_provider_error_with_data_is_partial_not_success(self):
        self.assertEqual(determine_refresh_status(4, ["Screener HTTP 403"], "NSE outage"), "partial")

    def test_empty_result_with_source_outage_is_error_not_no_data(self):
        self.assertEqual(determine_refresh_status(0, [], "NSE skipped for this run after repeated outages"), "error")

    def test_empty_result_with_screener_error_is_error_not_no_data(self):
        self.assertEqual(determine_refresh_status(0, ["Screener page had no statement tables"], None), "error")

    def test_no_data_requires_healthy_sources_and_no_rows(self):
        self.assertEqual(determine_refresh_status(0, [], None), "no_data")


if __name__ == "__main__":
    unittest.main()
