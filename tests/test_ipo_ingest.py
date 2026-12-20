import unittest
from datetime import date
from ipo.ingest import parse_date, parse_band, retention_ok, listing_gain

class IPOIngestTests(unittest.TestCase):
    def test_nse_dates(self):
        self.assertEqual(parse_date("20-DEC-2026"),date(2026,12,20))
        self.assertEqual(parse_date("2026-12-20"),date(2026,12,20))
        self.assertIsNone(parse_date("-"))
    def test_price_band(self):
        self.assertEqual(parse_band("Rs.774 to Rs.819"),(774.0,819.0))
        self.assertEqual(parse_band("₹108"),(108.0,108.0))
        self.assertEqual(parse_band("-"),(None,None))
    def test_30_day_window(self):
        today=date(2026,12,20)
        self.assertTrue(retention_ok(date(2026,11,20),today))
        self.assertTrue(retention_ok(date(2026,12,20),today))
        self.assertFalse(retention_ok(date(2026,11,19),today))
        self.assertFalse(retention_ok(date(2026,12,21),today))
    def test_listing_gain(self):
        self.assertEqual(listing_gain(100,125),(25,25.0))
        self.assertEqual(listing_gain(100,90),(-10,-10.0))
        self.assertEqual(listing_gain(None,90),(None,None))

if __name__=="__main__": unittest.main()
