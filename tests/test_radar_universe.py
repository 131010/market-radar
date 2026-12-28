import unittest
from types import SimpleNamespace
from unittest.mock import patch

import radar_data


class FakeQuery:
    def __init__(self, rows):
        self.rows = rows
        self.start = 0
        self.end = len(rows) - 1

    def select(self, *_args):
        return self

    def eq(self, *_args):
        return self

    def in_(self, *_args):
        return self

    def order(self, *_args):
        return self

    def range(self, start, end):
        self.start, self.end = start, end
        return self

    def execute(self):
        return SimpleNamespace(data=self.rows[self.start:self.end + 1])


class FakeClient:
    def __init__(self, rows):
        self.rows = rows

    def table(self, _name):
        return FakeQuery(self.rows)


class RadarUniverseTests(unittest.TestCase):
    def test_loads_all_active_supabase_mainboard_and_sme_rows_with_pagination(self):
        rows = [
            {
                "symbol": f"SYM{i:04d}",
                "company_name": f"Company {i} Limited",
                "active": True,
                "series": "EQ" if i < 2500 else "SM",
                "master_source": "nse_equity_l" if i < 2500 else "nse_sme_equity_l",
                "industry": "IT Services" if i % 2 == 0 else None,
            }
            for i in range(3005)
        ]
        with patch("scripts.mdlib.supabase_client", return_value=FakeClient(rows)):
            frame = radar_data.load_universe()

        self.assertEqual(len(frame), 3005)
        self.assertEqual(frame["SYMBOL"].nunique(), 3005)
        self.assertIn("SYM3004", set(frame["SYMBOL"]))
        self.assertEqual(frame.loc[frame["SYMBOL"] == "SYM3004", "SERIES"].iloc[0], "SM")

    def test_refuses_to_fall_back_to_legacy_universe_if_supabase_master_is_small(self):
        rows = [
            {
                "symbol": f"SYM{i:04d}",
                "company_name": f"Company {i} Limited",
                "active": True,
                "series": "EQ",
                "master_source": "nse_equity_l",
            }
            for i in range(2999)
        ]
        with patch("scripts.mdlib.supabase_client", return_value=FakeClient(rows)):
            with self.assertRaisesRegex(RuntimeError, "Refusing to silently fall back"):
                radar_data.load_universe()


if __name__ == "__main__":
    unittest.main()
