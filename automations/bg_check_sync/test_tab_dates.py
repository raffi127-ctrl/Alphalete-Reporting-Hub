"""Dated OBCL tabs ('D2D OBCL 11.30') carry no year (2026-12-09).

The sync used to try this year, then next year, and take the first date that
wasn't in the past -- so last week's tab became 11/30/2027 and every hourly
run worked a phantom week a year out. The nearest year is the right one.

    python -m unittest automations.bg_check_sync.test_tab_dates
"""
import datetime as dt
import unittest

from automations.bg_check_sync import run


class _Ws:
    def __init__(self, title):
        self.title = title


class _Sh:
    def __init__(self, *titles):
        self._ws = [_Ws(t) for t in titles]

    def worksheets(self):
        return self._ws


D = dt.date


class TabDate(unittest.TestCase):
    def test_last_weeks_tab_stays_this_year(self):
        self.assertEqual(run._tab_date("11.30", D(2026, 12, 7)), D(2026, 11, 30))

    def test_a_january_tab_in_december_is_next_year(self):
        self.assertEqual(run._tab_date("1.4", D(2026, 12, 21)), D(2027, 1, 4))

    def test_a_december_tab_in_january_is_last_year(self):
        self.assertEqual(run._tab_date("12.28", D(2027, 1, 4)), D(2026, 12, 28))

    def test_not_a_date(self):
        self.assertIsNone(run._tab_date("copy", D(2026, 12, 7)))


class FutureWeeks(unittest.TestCase):
    def test_a_past_tab_adds_no_week(self):
        weeks = run._future_week_mondays(
            _Sh("D2D OBCL 11.30", "D2D OBCL 12.7", "D2D OBCL"), D(2026, 12, 7), [])
        self.assertEqual(weeks, [D(2026, 12, 7), D(2026, 12, 14)])

    def test_next_years_first_tab_still_counts_in_december(self):
        weeks = run._future_week_mondays(
            _Sh("D2D OBCL 1.4"), D(2026, 12, 28), [])
        self.assertIn(D(2027, 1, 4), weeks)


class TabsInWindow(unittest.TestCase):
    def test_this_weeks_tab_is_found(self):
        got, _ = run._dated_tabs_in_window(
            _Sh("D2D OBCL 11.30", "D2D OBCL 12.7"), D(2026, 12, 7), D(2026, 12, 13))
        self.assertEqual(got, ["D2D OBCL 12.7"])


if __name__ == "__main__":
    unittest.main()
