"""The 'Nth Wk' label counts from a 'M.D' week label, which carries no year."""
import datetime as dt
import unittest

from automations.captainship_boards.run import _week_ending


class WeekEndingYear(unittest.TestCase):
    def test_week_that_crosses_new_year(self):
        mon = dt.date(2026, 12, 28)
        self.assertEqual(_week_ending(1, 3, mon), dt.date(2027, 1, 3))
        self.assertEqual(_week_ending(12, 27, mon), dt.date(2026, 12, 27))

    def test_old_weeks_seen_from_january(self):
        mon = dt.date(2027, 1, 4)
        self.assertEqual(_week_ending(12, 27, mon), dt.date(2026, 12, 27))
        self.assertEqual(_week_ending(1, 10, mon), dt.date(2027, 1, 10))


if __name__ == "__main__":
    unittest.main()
