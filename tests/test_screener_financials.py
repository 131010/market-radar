import unittest

from scripts.screener_financials import parse_screener_html, parse_period, parse_number


HTML = """
<html><body>
<table>
  <thead><tr><th>Quarterly P&amp;L</th><th>Sep 2026</th><th>Jun 2026</th></tr></thead>
  <tbody>
    <tr><td>Sales +</td><td>125.5</td><td>110.0</td></tr>
    <tr><td>Expenses +</td><td>100.0</td><td>90.0</td></tr>
    <tr><td>Operating Profit</td><td>25.5</td><td>20.0</td></tr>
    <tr><td>Other Income +</td><td>1.0</td><td>0.5</td></tr>
    <tr><td>Interest</td><td>3.0</td><td>2.8</td></tr>
    <tr><td>Depreciation</td><td>2.0</td><td>1.8</td></tr>
    <tr><td>Profit before tax</td><td>21.5</td><td>15.9</td></tr>
    <tr><td>Net Profit +</td><td>16.0</td><td>12.0</td></tr>
    <tr><td>EPS in Rs</td><td>4.2</td><td>3.1</td></tr>
    <tr><td>OPM %</td><td>20.3%</td><td>18.2%</td></tr>
  </tbody>
</table>
<table>
  <thead><tr><th>Profit &amp; Loss</th><th>Mar 2025</th><th>Mar 2026</th><th>TTM</th></tr></thead>
  <tbody>
    <tr><td>Sales +</td><td>400</td><td>500</td><td>510</td></tr>
    <tr><td>Expenses +</td><td>350</td><td>430</td><td>440</td></tr>
    <tr><td>Operating Profit</td><td>50</td><td>70</td><td>70</td></tr>
    <tr><td>Other Income +</td><td>2</td><td>3</td><td>3</td></tr>
    <tr><td>Interest</td><td>8</td><td>9</td><td>9</td></tr>
    <tr><td>Depreciation</td><td>10</td><td>11</td><td>11</td></tr>
    <tr><td>Profit before tax</td><td>34</td><td>53</td><td>53</td></tr>
    <tr><td>Net Profit +</td><td>25</td><td>40</td><td>40</td></tr>
    <tr><td>EPS in Rs</td><td>6.5</td><td>10.2</td><td>10.2</td></tr>
  </tbody>
</table>
<table>
  <thead><tr><th>Balance Sheet</th><th>Mar 2025</th><th>Mar 2026</th><th>Sep 2026</th></tr></thead>
  <tbody>
    <tr><td>Equity Capital</td><td>10</td><td>12</td><td>12</td></tr>
    <tr><td>Reserves</td><td>20</td><td>30</td><td>32</td></tr>
    <tr><td>Borrowings +</td><td>15</td><td>18</td><td>17</td></tr>
    <tr><td>Other Liabilities +</td><td>5</td><td>6</td><td>7</td></tr>
    <tr><td>Total Liabilities</td><td>50</td><td>66</td><td>68</td></tr>
    <tr><td>Fixed Assets +</td><td>20</td><td>25</td><td>27</td></tr>
    <tr><td>CWIP</td><td>2</td><td>3</td><td>4</td></tr>
    <tr><td>Investments</td><td>5</td><td>6</td><td>6</td></tr>
    <tr><td>Other Assets +</td><td>23</td><td>32</td><td>31</td></tr>
    <tr><td>Total Assets</td><td>50</td><td>66</td><td>68</td></tr>
  </tbody>
</table>
<table>
  <thead><tr><th>Cash Flow</th><th>Mar 2025</th><th>Mar 2026</th></tr></thead>
  <tbody>
    <tr><td>Cash from Operating Activity +</td><td>12</td><td>15</td></tr>
    <tr><td>Cash from Investing Activity +</td><td>-8</td><td>-10</td></tr>
    <tr><td>Cash from Financing Activity +</td><td>-3</td><td>-2</td></tr>
    <tr><td>Net Cash Flow</td><td>1</td><td>3</td></tr>
    <tr><td>Free Cash Flow</td><td>7</td><td>9</td></tr>
  </tbody>
</table>
</body></html>
"""


class ScreenerFinancialParsingTests(unittest.TestCase):
    def test_period_and_number_parsing(self):
        self.assertEqual(parse_period("Sep 2026"), ("2026-09-30", 9))
        self.assertIsNone(parse_period("TTM"))
        self.assertEqual(parse_number("(1,234.5)"), -1234.5)
        self.assertIsNone(parse_number("20.5%"))

    def test_maps_statement_tables_and_converts_crore_to_inr(self):
        rows = parse_screener_html(HTML, "TESTCO", fetched_at="2026-12-25T00:00:00Z")
        by_key = {(r["statement"], r["period_type"], r["period_end"]): r for r in rows}

        quarterly = by_key[("income", "quarterly", "2026-09-30")]
        self.assertEqual(quarterly["data"]["Revenue"], 1_255_000_000)
        self.assertEqual(quarterly["data"]["Profit After Tax"], 160_000_000)
        self.assertEqual(quarterly["data"]["Basic EPS"], 4.2)
        self.assertNotIn("OPM %", quarterly["data"])
        self.assertEqual(quarterly["unit"], "absolute INR from Screener.in (₹ Crore converted to INR; EPS INR/share)")

        annual = by_key[("income", "annual", "2026-03-31")]
        self.assertEqual(annual["data"]["Revenue"], 5_000_000_000)

        annual_bs = by_key[("balance_sheet", "annual", "2026-03-31")]
        self.assertEqual(annual_bs["data"]["Equity Capital"], 120_000_000)
        self.assertEqual(annual_bs["data"]["Total Equity and Liabilities"], 660_000_000)
        self.assertEqual(annual_bs["data"]["Total Assets"], 660_000_000)

        interim_bs = by_key[("balance_sheet", "quarterly", "2026-09-30")]
        self.assertEqual(interim_bs["data"]["Total Assets"], 680_000_000)

        cashflow = by_key[("cash_flow", "annual", "2026-03-31")]
        self.assertEqual(cashflow["data"]["Operating Cash Flow"], 150_000_000)
        self.assertEqual(cashflow["data"]["Net Change in Cash"], 30_000_000)
        self.assertTrue(all(r["provider"] == "Screener.in" for r in rows))

    def test_no_supported_statement_tables_is_an_error(self):
        with self.assertRaisesRegex(ValueError, "no supported financial statement tables"):
            parse_screener_html("<html><table><tr><td>Nothing</td></tr></table></html>", "EMPTY")


if __name__ == "__main__":
    unittest.main()
