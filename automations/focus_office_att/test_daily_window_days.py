"""The daily Rep Breakdown scrapes yesterday only (lucy-cleanup, 2026-12-02).

It used to scrape yesterday AND today, then daily.py's
clear_incomplete_current_days wiped today's partial column straight back out:
two ownerville page loads per owner thrown away on Lucy 3 every morning.

  python -m automations.focus_office_att.test_daily_window_days

3.9-safe; imports only, no browser, no Sheets.
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.focus_office_att import run_all_owners as R


class DailyWindow(unittest.TestCase):
    def test_yesterday_only(self):
        self.assertEqual(R.daily_window_days(dt.date(2026, 12, 3)),
                         [dt.date(2026, 12, 2)])

    def test_monday_rerun_takes_sunday(self):
        self.assertEqual(R.daily_window_days(dt.date(2026, 12, 7)),
                         [dt.date(2026, 12, 6)])

    def test_never_today(self):
        today = dt.date(2026, 12, 3)
        self.assertNotIn(today, R.daily_window_days(today))


if __name__ == "__main__":
    unittest.main(verbosity=2)
