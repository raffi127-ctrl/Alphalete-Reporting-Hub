"""python -m unittest automations.interviewer_retention.test_six_weeks"""
import datetime as dt
import unittest

from automations.interviewer_retention import six_weeks as sw

TODAY = dt.date(2026, 12, 28)


class SixWeeks(unittest.TestCase):
    def test_finished_weeks_only_oldest_first(self):
        a = sw.anchors(TODAY, 6)
        self.assertEqual((a[0], a[-1], len(a)), (dt.date(2026, 11, 22), dt.date(2026, 12, 27), 6))

    def test_days_cover_the_lookback_and_booked_ahead_no_sundays(self):
        d = sw.days_to_read(sw.anchors(TODAY, 6), TODAY)
        self.assertEqual((d[0], d[-1]), (dt.date(2026, 11, 2), dt.date(2027, 1, 4)))
        self.assertFalse([x for x in d if x.weekday() == 6])


if __name__ == "__main__":
    unittest.main()
