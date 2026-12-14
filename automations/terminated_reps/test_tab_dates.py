"""Dating a 'Sales Board WE m.d' tab that carries no year (2026-12-14).

From ~12/7/2026 last June's leftover tabs resolved to NEXT June and sorted as
the newest on the board. No network, no sheet.

    python -m unittest automations.terminated_reps.test_tab_dates
"""
import datetime as dt
import unittest
from unittest import mock

from automations.terminated_reps import board as BD

D = dt.date


class ResolveTabDate(unittest.TestCase):

    def test_last_junes_tabs_stay_in_the_past_in_december(self):
        today = D(2026, 12, 14)
        self.assertEqual(BD._resolve_tab_date(6, 7, today), D(2026, 6, 7))
        self.assertEqual(BD._resolve_tab_date(6, 14, today), D(2026, 6, 14))

    def test_this_week_and_next_week_are_this_year(self):
        today = D(2026, 12, 14)
        self.assertEqual(BD._resolve_tab_date(12, 20, today), D(2026, 12, 20))
        self.assertEqual(BD._resolve_tab_date(12, 27, today), D(2026, 12, 27))

    def test_the_january_rollover(self):
        today = D(2027, 1, 3)
        self.assertEqual(BD._resolve_tab_date(12, 27, today), D(2026, 12, 27))
        self.assertEqual(BD._resolve_tab_date(1, 3, today), D(2027, 1, 3))
        self.assertEqual(BD._resolve_tab_date(1, 10, today), D(2027, 1, 10))

    def test_next_years_first_tab_made_in_late_december(self):
        self.assertEqual(BD._resolve_tab_date(1, 3, D(2026, 12, 28)),
                         D(2027, 1, 3))

    def test_a_sunday_wins_over_a_later_weekday(self):
        # Last January's 'WE 1.4' was a Sunday in 2026; 1/4/2027 is a Monday
        # that would otherwise be "within two weeks" on 12/22/2026.
        self.assertEqual(BD._resolve_tab_date(1, 4, D(2026, 12, 22)),
                         D(2026, 1, 4))

    def test_a_date_that_does_not_exist_is_skipped(self):
        # No Feb 29 in 2025, 2026 or 2027.
        self.assertIsNone(BD._resolve_tab_date(2, 29, D(2026, 3, 1)))


class WeekTabsAndPickTab(unittest.TestCase):

    TITLES = ["Sales Board WE 6.7", "Sales Board WE 6.14",
              "Sales Board WE 11.29", "Sales Board WE 12.6",
              "Sales Board WE 12.13", "Notes"]

    def _sheet(self):
        class WS:
            def __init__(self, t):
                self.title = t

        class Sheet:
            def worksheets(s):
                return [WS(t) for t in self.TITLES]
        return Sheet()

    def test_june_sorts_oldest_not_newest(self):
        tabs = BD.week_tabs(self._sheet(), D(2026, 12, 14))
        self.assertEqual(tabs[-1], (D(2026, 12, 13), "Sales Board WE 12.13"))
        self.assertEqual(tabs[0][1], "Sales Board WE 6.7")

    def test_a_missing_week_falls_back_to_last_week_not_june(self):
        # Monday 12/14 before anyone has made the 'WE 12.20' tab.
        with mock.patch("builtins.print"):
            got = BD.pick_tab(self._sheet(), D(2026, 12, 14))
        self.assertEqual(got, "Sales Board WE 12.13")


if __name__ == "__main__":
    unittest.main()
