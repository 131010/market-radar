import unittest
import pandas as pd

from scripts.refresh_screener_financials import (
    normalize_data_label,
    parse_number,
    parse_period_label,
    rows_from_section,
    _existing_period_key,
    _period_identity_key,
)


class ScreenerParsingTests(unittest.TestCase):
    def test_half_yearly_and_quarterly_rows_share_database_identity(self):
        half_yearly = {
            "symbol": "TESTCO", "statement": "income", "period_type": "quarterly",
            "period_end": "2026-09-30", "normalized_data": {"reporting_frequency": "half_yearly"},
        }
        quarterly = {
            "symbol": "TESTCO", "statement": "income", "period_type": "quarterly",
            "period_end": "2026-09-30", "normalized_data": {"reporting_frequency": "quarterly"},
        }
        self.assertEqual(_period_identity_key(half_yearly), _period_identity_key(quarterly))
        self.assertNotEqual(_existing_period_key(half_yearly), _existing_period_key(quarterly))

    def test_screener_tax_and_ratio_labels_are_disambiguated(self):
        self.assertEqual(normalize_data_label("Tax %"), "Tax Rate for Calculations")
        self.assertEqual(normalize_data_label("Tax"), "Tax Provision")
        self.assertEqual(normalize_data_label("OPM %"), "OPM")
        self.assertEqual(normalize_data_label("CFO/EBITDA Share of operating profit"), "CFO/EBITDA")
        self.assertEqual(normalize_data_label("Total Liabilities"), "Total Equity and Liabilities")

    def test_numeric_parser_handles_percentages_and_parentheses(self):
        self.assertEqual(parse_number("1,234.50"), 1234.5)
        self.assertEqual(parse_number("(12.5)"), -12.5)
        self.assertEqual(parse_number("17.5%"), 17.5)
        self.assertIsNone(parse_number("-"))

    def test_period_parser_uses_actual_month_end(self):
        self.assertEqual(parse_period_label("Sep 2026")["period_end"], "2026-09-30")
        self.assertEqual(parse_period_label("Mar 2024")["period_end"], "2024-03-31")
        self.assertIsNone(parse_period_label("TTM"))

    def test_half_yearly_income_is_not_labelled_quarterly(self):
        frame = pd.DataFrame([
            ["Sales", 10.0, 12.0],
            ["Expenses", 8.0, 9.0],
            ["Operating Profit", 2.0, 3.0],
            ["OPM %", 20.0, 25.0],
            ["Tax", 0.5, 0.75],
            ["Tax %", 25.0, 25.0],
            ["Net Profit", 1.5, 2.25],
            ["EPS in Rs", 3.0, 4.5],
        ], columns=["Line Item", "Sep 2025", "Sep 2026"])
        rows = rows_from_section(
            "TESTCO", "quarters", "Half Yearly Results", frame,
            "screener_standalone", "https://www.screener.in/company/TESTCO/", "2026-12-25T00:00:00Z",
        )
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(row["period_type"] == "quarterly" for row in rows))
        self.assertTrue(all(row["normalized_data"]["reporting_frequency"] == "half_yearly" for row in rows))
        self.assertTrue(all(row["normalized_data"]["value_unit"] == "INR_CRORE" for row in rows))
        self.assertEqual(rows[1]["normalized_data"]["metrics"]["revenue"], 12.0)
        self.assertEqual(rows[1]["normalized_data"]["metrics"]["tax_rate_for_calculations"], 25.0)
        self.assertEqual(rows[1]["normalized_data"]["metrics"]["basic_eps"], 4.5)

    def test_balance_sheet_rows_keep_assets_equity_and_liabilities_sections(self):
        frame = pd.DataFrame([
            ["Equity Capital", 10.0, 10.0],
            ["Reserves", 20.0, 25.0],
            ["Borrowings +", 5.0, 6.0],
            ["Other Liabilities +", 3.0, 4.0],
            ["Total Liabilities", 38.0, 45.0],
            ["Fixed Assets +", 15.0, 18.0],
            ["CWIP", 1.0, 1.0],
            ["Investments", 5.0, 6.0],
            ["Other Assets +", 2.0, 3.0],
            ["Total Assets", 38.0, 45.0],
        ], columns=["Line Item", "Mar 2026", "Sep 2026"])
        rows = rows_from_section(
            "TESTCO", "balance-sheet", "Balance Sheet", frame,
            "screener_standalone", "https://www.screener.in/company/TESTCO/", "2026-12-25T00:00:00Z",
        )
        by_period = {row["period_end"]: row for row in rows}
        self.assertEqual(by_period["2026-03-31"]["period_type"], "annual")
        self.assertEqual(by_period["2026-09-30"]["period_type"], "quarterly")
        sections = by_period["2026-03-31"]["normalized_data"]["sections"]
        self.assertIn("fixed_assets", sections)
        self.assertIn("investments", sections)
        self.assertIn("other_assets", sections)
        self.assertIn("equity", sections)
        self.assertIn("borrowings", sections)
        self.assertIn("other_liabilities", sections)
        self.assertEqual(by_period["2026-03-31"]["normalized_data"]["metrics"]["other_liabilities"], 3.0)
        self.assertEqual(by_period["2026-03-31"]["normalized_data"]["metrics"]["total_equity_and_liabilities"], 38.0)
        self.assertNotIn("total_liabilities", by_period["2026-03-31"]["normalized_data"]["metrics"])

    def test_cash_flow_labels_map_to_operating_investing_and_financing(self):
        frame = pd.DataFrame([
            ["Cash from Operating Activity +", 5.0, 6.0],
            ["Cash from Investing Activity +", -2.0, -3.0],
            ["Cash from Financing Activity +", 1.0, 2.0],
            ["Net Cash Flow", 4.0, 5.0],
            ["Free Cash Flow", 3.0, 4.0],
            ["CFO/EBITDA Share of operating profit", 40.0, 45.0],
        ], columns=["Line Item", "Mar 2025", "Mar 2026"])
        rows = rows_from_section(
            "TESTCO", "cash-flow", "Cash Flows", frame,
            "screener_standalone", "https://www.screener.in/company/TESTCO/", "2026-12-25T00:00:00Z",
        )
        self.assertEqual(len(rows), 2)
        metrics = rows[1]["normalized_data"]["metrics"]
        self.assertEqual(metrics["operating_cash_flow"], 6.0)
        self.assertEqual(metrics["investing_cash_flow"], -3.0)
        self.assertEqual(metrics["financing_cash_flow"], 2.0)
        self.assertEqual(metrics["cfo_ebitda_ratio"], 45.0)


if __name__ == "__main__":
    unittest.main()
