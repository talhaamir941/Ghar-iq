"""Unit tests for the Pakistani-style value parsers."""
import unittest
from datetime import date, datetime

import parsers as p


class ParserTests(unittest.TestCase):
    def test_prices(self):
        cases = {"5 crore": 50_000_000, "2.5 Cr": 25_000_000, "75 lakh": 7_500_000, "75 Lac": 7_500_000,
                 "1 crore 50 lakh": 15_000_000, "45,000,000": 45_000_000, "Rs. 85,000": 85_000, "PKR 1.2 million": 1_200_000,
                 4.5e7: 45_000_000, 85000: 85_000, "50 hazar": 50_000, "3 karor": 30_000_000}
        for text, expected in cases.items():
            self.assertEqual(p.parse_price(text), expected, text)
        for bad in ("call", "negotiable", "", "abc crore"):
            with self.assertRaises(ValueError, msg=bad):
                p.parse_price(bad)

    def test_sizes(self):
        self.assertEqual(p.parse_size("10 marla"), (10.0, "marla"))
        self.assertEqual(p.parse_size("1 Kanal"), (1.0, "kanal"))
        self.assertEqual(p.parse_size("1200 sqft"), (1200.0, "sq ft"))
        self.assertEqual(p.parse_size("1200 Sq. Ft"), (1200.0, "sq ft"))
        self.assertEqual(p.parse_size("500 gaz"), (500.0, "sq yd"))
        self.assertEqual(p.parse_size("1 kanal 5 marla"), (25.0, "marla"))
        self.assertEqual(p.parse_size(5.5, "marla"), (5.5, "marla"))
        self.assertEqual(p.parse_size(10, "marla", "kanal"), (10.0, "kanal"))        # unit column wins over default
        self.assertEqual(p.parse_size("7", "marla"), (7.0, "marla"))
        for bad in ("big", "10 parsec"):
            with self.assertRaises(ValueError, msg=bad):
                p.parse_size(bad, "marla")
        with self.assertRaises(ValueError):
            p.parse_size(10)                                                         # no unit anywhere

    def test_phone(self):
        self.assertEqual(p.clean_phone(3001234567), "03001234567")                   # Excel dropped the leading 0
        self.assertEqual(p.clean_phone("0300-1234567"), "0300-1234567")
        self.assertEqual(p.clean_phone("3001234567"), "03001234567")
        self.assertEqual(p.clean_phone("+92 300 1234567"), "+92 300 1234567")
        self.assertIsNone(p.clean_phone("abc")); self.assertIsNone(p.clean_phone("")); self.assertIsNone(p.clean_phone("12"))
        self.assertEqual(p.phone_digits("+92 300 1234567"), p.phone_digits("0300-1234567"))

    def test_numbers_percent_dates(self):
        self.assertEqual(p.parse_int("4 beds"), 4); self.assertEqual(p.parse_int(3.0), 3); self.assertIsNone(p.parse_int(""))
        with self.assertRaises(ValueError):
            p.parse_int("99")
        self.assertEqual(p.parse_percent("2%"), 2.0); self.assertEqual(p.parse_percent(1.5), 1.5)
        with self.assertRaises(ValueError):
            p.parse_percent("50")
        self.assertEqual(p.parse_date("05/12/2026"), date(2026, 12, 5))               # day first
        self.assertEqual(p.parse_date("2026-12-05"), date(2026, 12, 5))
        self.assertEqual(p.parse_date(datetime(2026, 12, 5, 10, 0)), date(2026, 12, 5))
        self.assertEqual(p.parse_date("5 Dec 2026"), date(2026, 12, 5))
        with self.assertRaises(ValueError):
            p.parse_date("someday")

    def test_choice_maps(self):
        self.assertEqual(p.map_choice("Apartment", p.TYPE_ALIASES), "flat")
        self.assertEqual(p.map_choice("Kothi", p.TYPE_ALIASES), "house")
        self.assertEqual(p.map_choice("Farm House", p.TYPE_ALIASES), "farmhouse")
        self.assertIsNone(p.map_choice("spaceship", p.TYPE_ALIASES))
        self.assertEqual(p.map_choice("For Rent", p.PURPOSE_ALIASES), "rent")
        self.assertEqual(p.map_choice("Kiraya", p.PURPOSE_ALIASES), "rent")
        self.assertEqual(p.map_choice("Follow up", p.CLIENT_STATUS_ALIASES), "following_up")
        self.assertEqual(p.map_city("lahore", ("Lahore", "Other")), ("Lahore", False))
        self.assertEqual(p.map_city("Sialkot", ("Lahore", "Other")), ("Other", True))


if __name__ == "__main__":
    unittest.main()
