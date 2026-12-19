import unittest
from scripts.financial_normalization import normalize_statement_row, ALIAS_TO_METRIC

class FinancialNormalisationTests(unittest.TestCase):
    def test_balance_sheet_mapping_preserves_raw_values_and_units(self):
        raw = {"Accounts Payable":2686700000000,"Accounts Receivable":595640000000,
               "Cash And Cash Equivalents":1817230000000,
               "Cash Cash Equivalents And Short Term Investments":3279970000000,
               "Cash Equivalents":38750000000,"Cash Financial":1334520000000,
               "Common Stock Equity":9444040000000,"Available For Sale Securities":1632380000000,
               "Capital Lease Obligations":203700000000,"Mystery Field":123}
        row = {"statement":"balance_sheet","currency":"INR",
               "unit":"absolute INR from NSE XBRL; EPS in INR/share","period_end":"2026-09-30","data":raw}
        result = normalize_statement_row(row)
        self.assertEqual(result["metrics"]["accounts_payable"],2686700000000)
        self.assertEqual(result["metrics"]["accounts_receivable"],595640000000)
        self.assertEqual(result["metrics"]["cash_and_cash_equivalents"],1817230000000)
        self.assertEqual(result["metrics"]["cash_and_short_term_investments"],3279970000000)
        self.assertEqual(result["metrics"]["cash_equivalents"],38750000000)
        self.assertEqual(result["metrics"]["cash_financial"],1334520000000)
        self.assertEqual(result["metrics"]["total_equity"],9444040000000)
        self.assertEqual(result["metrics"]["investments"],1632380000000)
        self.assertEqual(result["metrics"]["lease_liabilities"],203700000000)
        self.assertIn("Mystery Field",result["unmapped"])
        self.assertEqual(result["value_unit"],"INR")
        self.assertEqual(row["data"],raw)
    def test_income_and_cash_flow_classification(self):
        income=normalize_statement_row({"statement":"income","currency":"INR","unit":"provider_native",
            "data":{"RevenueFromOperations":1000,"ProfitLoss":100,"Basic EPS":2.5}})
        self.assertEqual(income["metrics"]["revenue"],1000)
        self.assertEqual(income["metrics"]["profit_after_tax"],100)
        self.assertIn("per_share",income["sections"])
        cash=normalize_statement_row({"statement":"cash_flow","currency":"INR","unit":"provider_native",
            "data":{"CashFlowsFromUsedInOperatingActivities":200,"Capital Expenditure":-50}})
        self.assertIn("operating",cash["sections"])
        self.assertIn("investing",cash["sections"])
    def test_legacy_depreciation_and_impairment_fields_are_classified(self):
        result=normalize_statement_row({"statement":"income","currency":"INR","unit":"provider_native","data":{
            "Impairment Of Capital Assets":20601000,
            "Depreciation Income Statement":136719000,
            "Depreciation And Amortization In Income Statement":136719000}})
        self.assertEqual(result["metrics"]["impairment_loss"],20601000)
        self.assertEqual(result["metrics"]["depreciation_amortisation"],136719000)
        self.assertEqual(len(result["warnings"]),1)
        self.assertEqual(result["warnings"][0]["type"],"duplicate_alias")
    def test_overlapping_cash_metrics_are_never_added(self):
        result=normalize_statement_row({"statement":"balance_sheet","data":{
            "Cash And Cash Equivalents":100,"Cash Cash Equivalents And Short Term Investments":180}})
        self.assertEqual(result["metrics"]["cash_and_cash_equivalents"],100)
        self.assertEqual(result["metrics"]["cash_and_short_term_investments"],180)
        self.assertNotIn("total_cash",result["metrics"])
    def test_duplicate_aliases_generate_warning_instead_of_sum(self):
        result=normalize_statement_row({"statement":"balance_sheet","data":{
            "Accounts Payable":10,"accounts_payable":11}})
        self.assertEqual(result["metrics"]["accounts_payable"],11)
        self.assertEqual(result["warnings"][0]["type"],"duplicate_alias")

    def test_expanded_yahoo_income_metrics_and_non_currency_types(self):
        raw = {
            "Gross Profit": 3484491000,
            "Cost Of Revenue": 6032266000,
            "Operating Expense": 2449918000,
            "Research And Development": 12000000,
            "Basic Average Shares": 35286502,
            "Diluted Average Shares": 35286502,
            "Tax Rate For Calcs": 0.264994,
            "Dividend Per Share": 1.25,
            "Normalized Income": 665128548.00362,
        }
        result = normalize_statement_row({"statement":"income","currency":"INR","unit":"provider_native","data":raw})
        self.assertEqual(result["metrics"]["gross_profit"],3484491000)
        self.assertEqual(result["metrics"]["cost_of_revenue"],6032266000)
        self.assertEqual(result["metrics"]["operating_expenses"],2449918000)
        self.assertEqual(result["metrics"]["basic_average_shares"],35286502)
        self.assertEqual(result["metrics"]["diluted_average_shares"],35286502)
        self.assertEqual(result["metrics"]["tax_rate_for_calculations"],0.264994)
        self.assertEqual(result["metrics"]["dividend_per_share"],1.25)
        by_metric = {item["metric"]:item for items in result["sections"].values() for item in items}
        self.assertEqual(by_metric["basic_average_shares"]["unit"],"shares")
        self.assertEqual(by_metric["tax_rate_for_calculations"]["unit"],"ratio")
        self.assertEqual(by_metric["dividend_per_share"]["unit"],"INR_per_share")
        self.assertEqual(raw["Gross Profit"],3484491000)

    def test_expanded_balance_sheet_metrics_remain_distinct(self):
        raw = {
            "Net PPE": 3076369000,
            "Gross PPE": 4982906000,
            "Accumulated Depreciation": -1906537000,
            "Retained Earnings": 3978873000,
            "Working Capital": 1998537000,
            "Ordinary Shares Number": 35286502,
            "Share Issued": 35286502,
        }
        result = normalize_statement_row({"statement":"balance_sheet","currency":"INR","unit":"provider_native","data":raw})
        self.assertEqual(result["metrics"]["net_ppe"],3076369000)
        self.assertEqual(result["metrics"]["gross_ppe"],4982906000)
        self.assertEqual(result["metrics"]["accumulated_depreciation"],-1906537000)
        self.assertEqual(result["metrics"]["retained_earnings"],3978873000)
        self.assertEqual(result["metrics"]["working_capital"],1998537000)
        self.assertEqual(result["metrics"]["ordinary_shares_number"],35286502)
        self.assertEqual(result["metrics"]["shares_issued"],35286502)
        by_metric = {item["metric"]:item for items in result["sections"].values() for item in items}
        self.assertEqual(by_metric["ordinary_shares_number"]["unit"],"shares")

    def test_cash_flow_aliases_are_statement_aware(self):
        income = normalize_statement_row({"statement":"income","currency":"INR","unit":"provider_native",
            "data":{"Depreciation And Amortization":200}})
        cash = normalize_statement_row({"statement":"cash_flow","currency":"INR","unit":"provider_native",
            "data":{"Depreciation And Amortization":205278000,"Depreciation":200936000,
                    "Net Income From Continuing Operations":912758000,
                    "Changes In Cash":422853000,"Beginning Cash Position":312982000,
                    "End Cash Position":735836000,"Purchase Of PPE":-263589000}})
        self.assertEqual(income["metrics"]["depreciation_amortisation"],200)
        self.assertEqual(cash["metrics"]["cash_flow_depreciation_amortisation"],205278000)
        self.assertEqual(cash["metrics"]["cash_flow_depreciation"],200936000)
        self.assertEqual(cash["metrics"]["cash_flow_net_income_continuing_operations"],912758000)
        self.assertEqual(cash["metrics"]["cash_flow_changes_in_cash"],422853000)
        self.assertEqual(cash["metrics"]["cash_flow_beginning_position"],312982000)
        self.assertEqual(cash["metrics"]["cash_flow_ending_position"],735836000)
        self.assertEqual(cash["metrics"]["capital_expenditure"],-263589000)
        self.assertEqual(cash["unmapped"],{})

    def test_aliases_resolve_deterministically(self):
        self.assertEqual(ALIAS_TO_METRIC["accounts payable"],"accounts_payable")

if __name__ == "__main__":
    unittest.main()
