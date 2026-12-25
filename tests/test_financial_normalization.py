import unittest
from scripts.financial_normalization import normalize_statement_row, ALIAS_TO_METRIC
from scripts.validate_financial_normalization_screener import select_latest_annual_rows

class FinancialNormalisationTests(unittest.TestCase):

    def test_screener_validation_selects_latest_complete_consolidated_period(self):
        rows = [
            {"basis":"nse_consolidated","statement":"income","period_end":"2025-03-31"},
            {"basis":"nse_consolidated","statement":"balance_sheet","period_end":"2025-03-31"},
            {"basis":"nse_consolidated","statement":"cash_flow","period_end":"2025-03-31"},
            {"basis":"nse_consolidated","statement":"income","period_end":"2026-03-31"},
            {"basis":"nse_consolidated","statement":"balance_sheet","period_end":"2026-03-31"},
            {"basis":"nse_consolidated","statement":"cash_flow","period_end":"2026-03-31"},
        ]
        selected, basis, period = select_latest_annual_rows(rows)
        self.assertEqual(basis, "nse_consolidated")
        self.assertEqual(period, "2026-03-31")
        self.assertEqual(set(selected), {"income", "balance_sheet", "cash_flow"})

    def test_screener_validation_prefers_consolidated_over_newer_standalone(self):
        rows = [
            {"basis":"nse_consolidated","statement":s,"period_end":"2025-03-31"}
            for s in ("income", "balance_sheet", "cash_flow")
        ] + [
            {"basis":"nse_standalone","statement":s,"period_end":"2026-03-31"}
            for s in ("income", "balance_sheet", "cash_flow")
        ]
        selected, basis, period = select_latest_annual_rows(rows)
        self.assertEqual(basis, "nse_consolidated")
        self.assertEqual(period, "2025-03-31")

    def test_screener_validation_does_not_treat_provider_default_as_exchange_data(self):
        selected, basis, period = select_latest_annual_rows([
            {"basis":"provider_default","statement":"income","period_end":"2026-03-31"}
        ])
        self.assertEqual(selected, {})
        self.assertIsNone(basis)
        self.assertIsNone(period)

    def test_total_equity_and_liabilities_has_a_distinct_canonical_metric(self):
        row = {
            "statement": "balance_sheet",
            "currency": "INR",
            "unit": "INR crore",
            "data": {"Total Equity and Liabilities": 450.0},
        }
        result = normalize_statement_row(row)
        self.assertEqual(result["metrics"]["total_equity_and_liabilities"], 450.0)
        self.assertNotIn("total_liabilities", result["metrics"])
        self.assertEqual(result["sections"]["other_liabilities"][0]["label"], "Total Equity and Liabilities")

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
        by_metric = {item["metric"]:item for items in result["sections"].values() for item in items}
        self.assertEqual(by_metric["accounts_payable"]["unit"],"INR")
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
        self.assertEqual(by_metric["gross_profit"]["unit"],"provider_native")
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


    def test_v12_income_and_cash_flow_long_tail_aliases(self):
        income = normalize_statement_row({"statement":"income","currency":"INR","unit":"provider_native","data":{
            "Otherunder Preferred Stock Dividend":0,
            "Interest Income Non Operating":16040000,
            "Other Special Charges":-6064000,
            "Rent And Landing Fees":57139000,
            "Rent Expense Supplemental":73210000,
            "Write Off":1809000,
            "Amortization":664800000,
            "Net Income Discontinuous Operations":0,
            "Net Income Extraordinary":0,
            "Reconciled Depreciation":205278000,
            "Salaries And Wages":318594700000,
        }})
        self.assertEqual(income["metrics"]["preferred_stock_dividends"],0)
        self.assertEqual(income["metrics"]["interest_income_non_operating"],16040000)
        self.assertEqual(income["metrics"]["other_special_charges"],-6064000)
        self.assertEqual(income["metrics"]["rent_and_landing_fees"],57139000)
        self.assertEqual(income["metrics"]["rent_expense_supplemental"],73210000)
        self.assertEqual(income["metrics"]["write_off_expense"],1809000)
        self.assertEqual(income["metrics"]["amortization_expense"],664800000)
        self.assertEqual(income["metrics"]["net_income_discontinued_operations"],0)
        self.assertEqual(income["metrics"]["net_income_extraordinary"],0)
        self.assertEqual(income["metrics"]["depreciation_amortisation"],205278000)
        self.assertEqual(income["metrics"]["salaries_and_wages"],318594700000)

        cash = normalize_statement_row({"statement":"cash_flow","currency":"INR","unit":"provider_native","data":{
            "Change In Inventory":175356000,
            "Gain Loss On Investment Securities":60866000,
            "Amortization Cash Flow":4342000,
            "Provisionand Write Offof Assets":-4804000,
            "Common Stock Issuance":7157900000,
            "Long Term Debt Issuance":48109000,
            "Dividends Received Cfi":-44108000,
            "Common Stock Dividend Paid":-5900400000,
            "Deferred Tax":0,
            "Interest Paid Cfo":-9453300000,
        }})
        self.assertEqual(cash["metrics"]["cash_flow_change_inventory"],175356000)
        self.assertEqual(cash["metrics"]["cash_flow_gain_loss_investment_securities"],60866000)
        self.assertEqual(cash["metrics"]["cash_flow_amortization"],4342000)
        self.assertEqual(cash["metrics"]["cash_flow_provision_write_off_assets"],-4804000)
        self.assertEqual(cash["metrics"]["cash_flow_common_stock_issuance"],7157900000)
        self.assertEqual(cash["metrics"]["cash_flow_long_term_debt_issuance"],48109000)
        self.assertEqual(cash["metrics"]["cash_flow_dividends_received_investing"],-44108000)
        self.assertEqual(cash["metrics"]["cash_flow_common_stock_dividend_paid"],-5900400000)
        self.assertEqual(cash["metrics"]["cash_flow_deferred_tax"],0)
        self.assertEqual(cash["metrics"]["cash_flow_interest_paid_operating"],-9453300000)
        self.assertEqual(cash["unmapped"],{})

    def test_v12_balance_sheet_high_frequency_fields(self):
        raw = {
            "Payables":707111000,
            "Investmentin Financial Assets":168640000,
            "Current Debt":1283741000,
            "Other Receivables":5335000,
            "Current Provisions":1398000,
            "Prepaid Assets":82736000,
            "Machinery Furniture Equipment":2909165000,
            "Long Term Provisions":14748000,
            "Non Current Deferred Taxes Liabilities":274142000,
            "Total Tax Payable":11488000,
            "Current Capital Lease Obligation":48651000,
            "Finished Goods":250466000,
            "Raw Materials":1171897000,
            "Minority Interest":32362000,
            "Work In Process":268300000,
            "Dividends Payable":364000,
        }
        result = normalize_statement_row({"statement":"balance_sheet","currency":"INR","unit":"provider_native","data":raw})
        expected = {
            "payables":707111000,
            "investment_in_financial_assets":168640000,
            "current_debt":1283741000,
            "other_receivables":5335000,
            "current_provisions":1398000,
            "prepaid_assets":82736000,
            "machinery_furniture_equipment":2909165000,
            "long_term_provisions":14748000,
            "non_current_deferred_tax_liabilities":274142000,
            "total_tax_payable":11488000,
            "current_capital_lease_obligation":48651000,
            "finished_goods":250466000,
            "raw_materials":1171897000,
            "minority_interest":32362000,
            "work_in_process":268300000,
            "dividends_payable":364000,
        }
        for metric, value in expected.items():
            self.assertEqual(result["metrics"][metric],value,metric)
        self.assertEqual(result["unmapped"],{})


    def test_duplicate_alias_selection_is_independent_of_json_key_order(self):
        first = {
            "statement": "balance_sheet", "currency": "INR",
            "data": {"Common Stock Equity": 100, "common_stock_equity": 110},
        }
        second = {
            "statement": "balance_sheet", "currency": "INR",
            "data": {"common_stock_equity": 110, "Common Stock Equity": 100},
        }
        a = normalize_statement_row(first)
        b = normalize_statement_row(second)
        self.assertEqual(a, b)
        self.assertEqual(a["metrics"]["total_equity"], 100)
        self.assertEqual(a["warnings"][0]["selected_field"], "Common Stock Equity")

    def test_long_tail_balance_sheet_aliases_are_classified(self):
        row = {
            "statement": "balance_sheet",
            "data": {
                "Long Term Equity Investment": 1,
                "Current Deferred Taxes Liabilities": 2,
                "Investment Properties": 3,
                "Financial Assets Designated as Fair Value Through Profit or Loss Total": 4,
                "Non Current Deferred Revenue": 5,
                "Other Inventories": 6,
                "Assets Held For Sale Current": 7,
                "Investmentsin Associatesat Cost": 8,
                "Hedging Assets Current": 9,
                "Tradeand Other Payables Non Current": 10,
                "Treasury Shares Number": 11,
            },
        }
        normalized = normalize_statement_row(row)
        expected = {
            "long_term_investments", "current_deferred_tax_liabilities",
            "investment_properties", "financial_assets_fvpl",
            "non_current_deferred_revenue", "other_inventories",
            "assets_held_for_sale_current", "investments_in_associates_at_cost",
            "hedging_assets_current", "non_current_trade_payables",
            "treasury_shares_number",
        }
        self.assertTrue(expected.issubset(normalized["metrics"].keys()))
        self.assertEqual(normalized["unmapped"], {})
        self.assertEqual(normalized["sections"]["equity"][0]["unit"], "shares")

    def test_long_tail_cash_flow_aliases_are_classified(self):
        row = {
            "statement": "cash_flow",
            "data": {
                "Other Cash Adjustment Inside Changein Cash": 1,
                "Preferred Stock Dividend Paid": 2,
                "Dividend Received Cfo": 3,
                "Operating Gains Losses": 4,
                "Change In Other Working Capital": 5,
                "Other Cash Paymentsfrom Operating Activities": 6,
                "Asset Impairment Charge": 7,
                "Interest Paid Supplemental Data": 8,
            },
        }
        normalized = normalize_statement_row(row)
        expected = {
            "cash_flow_other_adjustment_inside_cash_change",
            "cash_flow_preferred_stock_dividend_paid",
            "cash_flow_dividend_received_operating",
            "cash_flow_operating_gains_losses",
            "cash_flow_change_other_working_capital",
            "cash_flow_other_cash_payments_operating",
            "cash_flow_asset_impairment_charge",
            "cash_flow_interest_paid_supplemental",
        }
        self.assertTrue(expected.issubset(normalized["metrics"].keys()))
        self.assertEqual(normalized["unmapped"], {})

    def test_aliases_resolve_deterministically(self):
        self.assertEqual(ALIAS_TO_METRIC["accounts payable"],"accounts_payable")


    def test_v13_exact_cash_flow_and_debt_aliases(self):
        cases = [
            ("balance_sheet", "Current Notes Payable", "short_term_debt"),
            ("balance_sheet", "Commercial Paper", "short_term_debt"),
            ("cash_flow", "Cash Flow From Continuing Operating Activities", "operating_cash_flow"),
            ("cash_flow", "Cash Flow From Continuing Investing Activities", "investing_cash_flow"),
            ("cash_flow", "Cash Flow From Continuing Financing Activities", "financing_cash_flow"),
            ("cash_flow", "Depreciation Amortization Depletion", "cash_flow_depreciation_amortisation"),
            ("cash_flow", "Deferred Income Tax", "cash_flow_deferred_tax"),
            ("cash_flow", "Change In Payables And Accrued Expense", "cash_flow_change_payable"),
            ("cash_flow", "Changes In Account Receivables", "cash_flow_change_receivables"),
            ("cash_flow", "Amortization Of Intangibles", "cash_flow_amortization"),
            ("cash_flow", "Cash Flowsfromusedin Operating Activities Direct", "operating_cash_flow"),
            ("cash_flow", "Net Cash Flow", "net_change_in_cash"),
        ]
        for statement, field, metric in cases:
            with self.subTest(field=field):
                result = normalize_statement_row({
                    "statement": statement, "currency": "INR", "unit": "provider_native",
                    "data": {field: 123.0},
                })
                self.assertEqual(result["metrics"].get(metric), 123.0)
                self.assertEqual(result["unmapped"], {})

    def test_distinct_balance_sheet_line_items_are_not_collapsed(self):
        distinct = {
            "Long Term Equity Investment": 100,
            "Investment Properties": 200,
            "Other Inventories": 300,
            "Assets Held For Sale Current": 400,
            "Investmentsin Associatesat Cost": 500,
            "Hedging Assets Current": 600,
            "Tradeand Other Payables Non Current": 700,
            "Held To Maturity Securities": 800,
            "Investmentsin Joint Venturesat Cost": 900,
            "Derivative Product Liabilities": 1000,
            "Fixed Assets Revaluation Reserve": 1100,
            "Investmentsin Subsidiariesat Cost": 1200,
            "Investments In Other Ventures Under Equity Method": 1300,
            "Non Current Accrued Expenses": 1400,
            "Trading Securities": 1500,
            "Net Loan": 1600,
            "Receivables": 1700,
            "Line Of Credit": 1800,
        }
        result = normalize_statement_row({
            "statement": "balance_sheet", "currency": "INR", "unit": "provider_native",
            "data": distinct,
        })
        expected_metrics = {
            "long_term_investments", "investment_properties", "other_inventories",
            "assets_held_for_sale_current", "investments_in_associates_at_cost",
            "hedging_assets_current", "non_current_trade_payables",
            "held_to_maturity_securities", "investments_in_joint_ventures_at_cost",
            "derivative_product_liabilities", "fixed_assets_revaluation_reserve",
            "investments_in_subsidiaries_at_cost",
            "investments_in_other_ventures_equity_method",
            "non_current_accrued_expenses", "trading_securities", "net_loans",
            "receivables", "line_of_credit",
        }
        self.assertEqual(result["unmapped"], {})
        self.assertEqual(set(result["metrics"]), expected_metrics)
        self.assertEqual(sorted(result["metrics"].values()), sorted(distinct.values()))

    def test_screener_labels_and_crore_unit_normalize_without_double_conversion(self):
        row = {
            "statement": "income",
            "currency": "INR",
            "unit": "INR crore",
            "data": {
                "Sales": 100.0,
                "Expenses": 80.0,
                "Operating Profit": 20.0,
                "OPM %": 20.0,
                "Other Income": 2.0,
                "Interest": 1.0,
                "Depreciation": 1.0,
                "Profit before tax": 20.0,
                "Tax Rate for Calculations": 25.0,
                "Net Profit": 15.0,
                "EPS in Rs": 3.0,
            },
        }
        result = normalize_statement_row(row)
        self.assertEqual(result["value_unit"], "INR_CRORE")
        self.assertEqual(result["metrics"]["revenue"], 100.0)
        self.assertEqual(result["metrics"]["total_expenses"], 80.0)
        self.assertEqual(result["metrics"]["operating_profit_margin"], 20.0)
        self.assertEqual(result["metrics"]["basic_eps"], 3.0)
        self.assertEqual(result["sections"]["profitability"][1]["value_type"], "ratio")
        self.assertEqual(result["sections"]["per_share"][0]["value_type"], "per_share")

if __name__ == "__main__":
    unittest.main()
