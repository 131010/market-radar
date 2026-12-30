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
    def setUp(self):
        self.official_fallback = patch.object(radar_data, "_official_index_csv", return_value=None)
        self.official_fallback.start()

    def tearDown(self):
        self.official_fallback.stop()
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

    def test_missing_provider_data_retains_verified_same_session_snapshot(self):
        last_good = {
            key: {
                "name": key,
                "value": 1000.0 + index,
                "change_pct": 0.5,
                "as_of": "2026-12-28",
                "data_status": "current",
                "series": [990.0, 1000.0 + index],
            }
            for index, key in enumerate(("nifty_50", "sensex", "nifty_bank", "nifty_it"))
        }
        with patch.object(radar_data, "get_history", return_value=None):
            result = radar_data.get_index_snapshots(None, "2026-12-28", last_good)
        for index, key in enumerate(("nifty_50", "sensex", "nifty_bank", "nifty_it")):
            self.assertEqual(result[key]["value"], 1000.0 + index)
            self.assertEqual(result[key]["as_of"], "2026-12-28")
            self.assertEqual(result[key]["data_status"], "current")
            self.assertEqual(result[key]["refresh_status"], "cached_same_session")

    def test_cached_index_from_an_older_session_is_never_relabelled_as_current(self):
        old = {
            key: {
                "value": 1000.0, "change_pct": 0.5,
                "as_of": "2026-12-24", "data_status": "current",
                "series": [990.0, 1000.0],
            }
            for key in ("nifty_50", "sensex", "nifty_bank", "nifty_it")
        }
        with patch.object(radar_data, "get_history", return_value=None):
            result = radar_data.get_index_snapshots(None, "2026-12-28", old)
        for item in result.values():
            self.assertIsNone(item["value"])
            self.assertIsNone(item["as_of"])
            self.assertEqual(item["data_status"], "unavailable")


    def test_official_nse_archive_fallback_builds_current_nifty_snapshot(self):
        archive = pd.DataFrame({
            "Index Name": ["Nifty 50", "Nifty Bank", "Nifty IT"],
            "Index Date": ["29-Dec-2026"] * 3,
            "Closing Index Value": [25274.85, 62500.0, 31800.0],
            "Points Change": [-115.80, -500.0, -200.0],
            "Change(%)": [-0.46, -0.79, -0.63],
        })
        hist = history("2026-12-28")
        with patch.object(radar_data, "_official_index_csv", return_value=archive):
            result = radar_data._official_index_snapshot("nifty_50", "NIFTY 50", "2026-12-29", hist)
        self.assertEqual(result["value"], 25274.85)
        self.assertEqual(result["change_pct"], -0.46)
        self.assertEqual(result["as_of"], "2026-12-29")
        self.assertEqual(result["data_status"], "current")
        self.assertEqual(result["refresh_status"], "official_archive")
        self.assertEqual(result["series"], [100.0, 25390.65, 25274.85])

    def test_official_bse_archive_fallback_builds_current_sensex_snapshot(self):
        archive = pd.DataFrame({
            "Index Name": ["BSE 100", "SENSEX", "BSE 500"],
            "Date": ["29/12/2026"] * 3,
            "Close": [26100.0, 82181.98, 37200.0],
            "Prev Close": [26000.0, 82519.50, 37000.0],
            "Change": [100.0, -337.52, 200.0],
            "Change %": [0.38, -0.41, 0.54],
        })
        with patch.object(radar_data, "_official_index_csv", return_value=archive):
            result = radar_data._official_index_snapshot("sensex", "SENSEX", "2026-12-29")
        self.assertEqual(result["value"], 82181.98)
        self.assertEqual(result["change_pct"], -0.41)
        self.assertEqual(result["as_of"], "2026-12-29")
        self.assertEqual(result["refresh_status"], "official_archive")


if __name__ == "__main__":
    unittest.main()
