import unittest

from scripts.refresh_company_financials import is_company_security


class CompanyFinancialUniverseTests(unittest.TestCase):
    def test_hdfc_bank_and_itc_are_not_dropped_by_unrecognised_equity_labels(self):
        for symbol, label in (("HDFCBANK", "HDFC Bank Limited"), ("ITC", "ITC Limited")):
            with self.subTest(symbol=symbol):
                self.assertTrue(is_company_security({
                    "symbol": symbol,
                    "company_name": label,
                    "security_type": "stock",
                    "master_source": "nse_equity_l",
                }))
                self.assertTrue(is_company_security({
                    "symbol": symbol,
                    "company_name": label,
                    "security_type": None,
                    "master_source": "nse_equity_l",
                }))

    def test_keeps_sme_and_legacy_rows_without_a_positive_type_allowlist(self):
        self.assertTrue(is_company_security({
            "symbol": "SMECO", "company_name": "SME Company",
            "security_type": "sme", "master_source": "nse_sme_equity_l",
        }))
        self.assertTrue(is_company_security({
            "symbol": "OLDCO", "company_name": "Old Company",
            "security_type": None, "master_source": None,
        }))

    def test_excludes_etfs_and_other_non_company_instruments(self):
        self.assertFalse(is_company_security({
            "symbol": "NIFTYBEES", "company_name": "Nifty 50 ETF",
            "security_type": None, "master_source": "nse_etf",
        }))
        self.assertFalse(is_company_security({
            "symbol": "INDEX", "company_name": "Index",
            "security_type": "index", "master_source": None,
        }))


if __name__ == "__main__":
    unittest.main()
