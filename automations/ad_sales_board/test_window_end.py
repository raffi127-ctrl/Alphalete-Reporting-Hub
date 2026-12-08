"""The since-live window never asks AppStream for more than it will answer
(2026-12-08): a period longer than 62 days comes back with no table, and an ad
on its 35th day used to ask for 63. Pure dates; no browser, no sheet."""
import datetime as dt
import unittest

from automations.ad_sales_board import since_live as SL


class WindowEnd(unittest.TestCase):

    def test_young_ad_keeps_the_full_lookahead(self):
        today = dt.date(2026, 12, 8)
        self.assertEqual(SL.window_end(dt.date(2026, 12, 3), today),
                         today + dt.timedelta(days=SL.LOOKAHEAD_DAYS))

    def test_the_days_that_broke(self):
        # 12/7: the 11/2 posting was 35 days old -> 63 days asked, no table.
        for today, posted in ((dt.date(2026, 12, 7), dt.date(2026, 11, 2)),
                              (dt.date(2026, 12, 8), dt.date(2026, 11, 3)),
                              (dt.date(2026, 11, 24), dt.date(2026, 10, 20))):
            end = SL.window_end(posted, today)
            self.assertLessEqual((end - posted).days, 62)
            self.assertGreater(end, today)          # still looks ahead

    def test_no_ad_inside_the_age_bound_can_pass_62_days(self):
        today = dt.date(2026, 12, 8)
        for age in range(0, SL.MAX_AGE_DAYS + 1):
            posted = today - dt.timedelta(days=age)
            self.assertLessEqual((SL.window_end(posted, today) - posted).days, 62)


if __name__ == "__main__":
    unittest.main()
