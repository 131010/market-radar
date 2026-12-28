import unittest
from unittest.mock import call, patch

import pandas as pd

import radar_data


def history(session):
    dates = pd.to_datetime(["2026-12-18", session])
    return pd.DataFrame(
        {"Close": [100.0, 101.0], "Open": [99.0, 100.0],
         "High": [101.0, 102.0], "Low": [98.0, 99.0]},
        index=dates,
    )


class IndexFreshnessTests(unittest.TestCase):
    def test_all_index_quotes_are_accepted_only_for_official_session(self):
        current = history("2026-12-21")
        with patch.object(radar_data, "get_history", return_value=current):
            result = radar_data.get_index_snapshots(current, "2026-12-21")
        self.assertEqual(set(result), {"nifty_50", "sensex", "nifty_bank", "nifty_it"})
        for item in result.values():
            self.assertEqual(item["data_status"], "current")
            self.assertEqual(item["as_of"], "2026-12-21")
            self.assertEqual(item["value"], 101.0)
            self.assertAlmostEqual(item["change_pct"], 1.0)

    def test_newer_provider_session_uses_matching_official_close(self):
        newer = pd.DataFrame(
            {"Close": [99.0, 100.0, 102.0], "Open": [98.0, 99.0, 101.0],
             "High": [100.0, 101.0, 103.0], "Low": [97.0, 98.0, 100.0]},
            index=pd.to_datetime(["2026-12-23", "2026-12-24", "2026-12-28"]),
        )
        with patch.object(radar_data, "get_history", return_value=newer):
            result = radar_data.get_index_snapshots(newer, "2026-12-24")
        for item in result.values():
            self.assertEqual(item["data_status"], "current")
            self.assertEqual(item["as_of"], "2026-12-24")
            self.assertEqual(item["value"], 100.0)
            self.assertAlmostEqual(item["change_pct"], 1.01, places=2)
            self.assertEqual(item["series"], [99.0, 100.0])

    def test_old_provider_session_is_hidden_not_labelled_as_today(self):
        old = history("2026-12-18")
        with patch.object(radar_data, "get_history", return_value=old):
            result = radar_data.get_index_snapshots(old, "2026-12-21")
        for item in result.values():
            self.assertIsNone(item["value"])
            self.assertIsNone(item["change_pct"])
            self.assertIsNone(item["as_of"])
            self.assertEqual(item["data_status"], "unavailable")

    def test_uses_the_correct_provider_ticker_for_each_index(self):
        current = history("2026-12-21")
        with patch.object(radar_data, "get_history", return_value=current) as fetch:
            radar_data.get_index_snapshots(current, "2026-12-21")
        self.assertEqual(
            fetch.call_args_list,
            [
                call("^BSESN", period="1y"),
                call("^NSEBANK", period="1y"),
                call("^CNXIT", period="1y"),
            ],
        )

    def test_missing_index_feed_is_explicitly_unavailable(self):
        current = history("2026-12-21")
        with patch.object(radar_data, "get_history", return_value=None):
            result = radar_data.get_index_snapshots(current, "2026-12-21")
        self.assertEqual(result["nifty_50"]["data_status"], "current")
        for key in ("sensex", "nifty_bank", "nifty_it"):
            self.assertEqual(result[key]["data_status"], "unavailable")
            self.assertIsNone(result[key]["value"])


if __name__ == "__main__":
    unittest.main()
