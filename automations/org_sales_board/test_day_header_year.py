"""The week of 12/28/2026 runs into 2027: '1/1' in a header is next year."""
import datetime as dt
import unittest

from automations.org_sales_board.section_pull import _day_for_header


class DayHeaderYear(unittest.TestCase):
    def test_week_that_crosses_new_year(self):
        mon = dt.date(2026, 12, 28)
        self.assertEqual(_day_for_header("12/31 Thu", mon), dt.date(2026, 12, 31))
        self.assertEqual(_day_for_header("1/1 Fri", mon), dt.date(2027, 1, 1))
        self.assertEqual(_day_for_header("Sun (01-03)", mon), dt.date(2027, 1, 3))

    def test_last_week_seen_from_january(self):
        mon = dt.date(2027, 1, 4)
        self.assertEqual(_day_for_header("12/31 Thu", mon), dt.date(2026, 12, 31))
        self.assertEqual(_day_for_header("Mon (01-04)", mon), mon)

    def test_ordinary_week_and_junk(self):
        mon = dt.date(2026, 5, 25)
        self.assertEqual(_day_for_header("5/25 Mon", mon), mon)
        self.assertEqual(_day_for_header("Friday", mon), dt.date(2026, 5, 29))
        self.assertIsNone(_day_for_header("13/45", mon))


if __name__ == "__main__":
    unittest.main()
