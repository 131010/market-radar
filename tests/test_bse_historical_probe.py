import unittest
from datetime import date
from unittest.mock import Mock

from scripts import bse_historical_probe as probe


def _response(rows, total=None):
    response = Mock(status_code=200, headers={"Content-Type": "application/json"})
    response.json.return_value = {"Table": rows, "Table1": [{"ROWCNT": total if total is not None else len(rows)}]}
    response.raise_for_status.return_value = None
    return response


def _row(news_id, when, attachment="a.pdf", scrip="500325"):
    return {"SCRIP_CD": scrip, "SLONGNAME": "TEST LTD", "NEWSSUB": "Financial Results",
            "DissemDT": when, "NEWSID": news_id, "ATTACHMENTNAME": attachment}


class WindowTests(unittest.TestCase):
    def test_windows_cover_range_without_gaps_or_overlap_newest_first(self):
        windows = list(probe.date_windows(date(2026, 1, 1), date(2026, 3, 31), 30))
        self.assertEqual(windows[0][1], date(2026, 3, 31))
        self.assertEqual(windows[-1][0], date(2026, 1, 1))
        for newer, older in zip(windows, windows[1:]):
            self.assertEqual((newer[0] - older[1]).days, 1)

    def test_invalid_window_rejected(self):
        with self.assertRaises(ValueError):
            list(probe.date_windows(date(2026, 1, 1), date(2026, 2, 1), 0))

    def test_fiscal_year_boundaries(self):
        self.assertEqual(probe.fiscal_year(date(2026, 3, 31)), 2026)
        self.assertEqual(probe.fiscal_year(date(2026, 4, 1)), 2027)
        self.assertEqual(probe.fiscal_year(date(2025, 12, 31)), 2026)


class FetchTests(unittest.TestCase):
    def test_pages_until_short_page(self):
        full = [_row(str(i), "2026-05-01 10:00:00") for i in range(50)]
        short = [_row("x", "2026-05-02 10:00:00")]
        session = Mock()
        session.get.side_effect = [_response(full, total=51), _response(short, total=51)]
        records, total = probe.fetch_window(session, "500325", date(2026, 4, 1), date(2026, 6, 30),
                                            probe.RequestBudget(10), sleep=0)
        self.assertEqual(len(records), 51)
        self.assertEqual(total, 51)
        self.assertEqual(session.get.call_args_list[1].kwargs["params"]["pageno"], 2)
        self.assertEqual(session.get.call_args.kwargs["params"]["strScrip"], "500325")

    def test_rejects_unexpected_shape(self):
        response = Mock(status_code=200, headers={})
        response.json.return_value = {"message": "challenge"}
        response.raise_for_status.return_value = None
        session = Mock()
        session.get.return_value = response
        with self.assertRaisesRegex(RuntimeError, "Unexpected BSE JSON shape"):
            probe.fetch_window(session, "1", date(2026, 1, 1), date(2026, 1, 2), probe.RequestBudget(5), sleep=0)

    def test_budget_is_enforced(self):
        session = Mock()
        session.get.return_value = _response([])
        budget = probe.RequestBudget(1)
        probe.fetch_window(session, "1", date(2026, 1, 1), date(2026, 1, 2), budget, sleep=0)
        with self.assertRaises(probe.BudgetExhausted):
            probe.fetch_window(session, "1", date(2026, 1, 1), date(2026, 1, 2), budget, sleep=0)


class CircuitBreakerTests(unittest.TestCase):
    def test_stops_after_repeated_failures_and_does_not_continue(self):
        session = Mock()
        session.get.side_effect = RuntimeError("blocked")
        budget = probe.RequestBudget(100)
        records, info = probe.probe_scrip(session, "1", date(2026, 12, 20), 6, 90, budget, sleep=0)
        self.assertEqual(records, [])
        self.assertEqual(info["windows_attempted"], probe.MAX_FAILURES_IN_A_ROW)
        self.assertTrue(any("repeated consecutive failures" in e for e in info["errors"]))


class SummaryTests(unittest.TestCase):
    def test_dedupes_and_counts_fiscal_years(self):
        records = [
            dict(scrip="1", company="A", subject="s", date="2026-05-10 09:00:00", news_id="n1", attachment="a.pdf", attachment_url="https://www.bseindia.com/x/a.pdf"),
            dict(scrip="1", company="A", subject="s", date="2026-05-10 09:00:00", news_id="n1", attachment="a.pdf", attachment_url="https://www.bseindia.com/x/a.pdf"),
            dict(scrip="1", company="A", subject="s", date="2024-02-01 09:00:00", news_id="n2", attachment="b.pdf", attachment_url="https://www.bseindia.com/x/b.pdf"),
            dict(scrip="1", company="A", subject="s", date="2023-02-01 09:00:00", news_id="n3", attachment=None, attachment_url=None),
        ]
        summary = probe.summarize(records)["1"]
        self.assertEqual(summary["announcements"], 3)
        self.assertEqual(summary["fiscal_years_with_attachment"], [2024, 2027])
        self.assertEqual(summary["fiscal_year_count"], 2)
        self.assertEqual(summary["earliest"], "2023-02-01")

    def test_unparseable_dates_are_not_bucketed(self):
        records = [dict(scrip="1", company="", subject="", date="garbage", news_id="n", attachment=None, attachment_url=None)]
        self.assertEqual(probe.summarize(records)["1"]["per_fiscal_year"], {})


if __name__ == "__main__":
    unittest.main()
