"""Dates with no year, read on both sides of New Year 2027. Pure: no I/O."""
import datetime as dt
import unittest
from unittest import mock

from automations.shared.near_year import near_date

D = dt.date


def _on(day):
    """datetime.date whose today() is `day`."""
    class Fake(dt.date):
        @classmethod
        def today(cls):
            return day
    return mock.patch("datetime.date", Fake)


class _Book:
    def __init__(self, *titles):
        self._t = titles

    def worksheets(self):
        return [mock.Mock(title=t) for t in self._t]


class NearDate(unittest.TestCase):
    def test_both_sides(self):
        self.assertEqual(near_date(12, 27, D(2027, 1, 2)), D(2026, 12, 27))
        self.assertEqual(near_date(1, 4, D(2026, 12, 31)), D(2027, 1, 4))
        self.assertEqual(near_date(9, 20, D(2026, 9, 25)), D(2026, 9, 20))
        self.assertIsNone(near_date(13, 1, D(2027, 1, 2)))


class OneOnOnes(unittest.TestCase):
    HEAD = ["", ""] + ["%02d/%02d" % (d.month, d.day) for d in
                       (D(2026, 8, 2) + dt.timedelta(weeks=i) for i in range(23))]

    def test_header_row_across_new_year(self):
        from automations.local_office_1on1s import weeks as W
        for year in (2026, 2027):
            got = W.read_header(self.HEAD, year=year)
            self.assertTrue(all(w.ok for w in got), [w.suspect for w in got if not w.ok])
            self.assertEqual((got[0].sunday, got[-1].sunday), (D(2026, 8, 2), D(2027, 1, 3)))

    def test_a_typo_is_still_flagged(self):
        from automations.local_office_1on1s import weeks as W
        got = W.read_header(["", "", "WE 8/23", "WE 8/30", "08/06", "9/13"], year=2026)
        self.assertEqual([w.ok for w in got], [True, True, False, True])

    def test_no_week_is_added_twice(self):
        from automations.local_office_1on1s import formatting as F
        ws = mock.Mock()
        ws.get_all_values.return_value = [self.HEAD]
        book = mock.Mock()
        book.worksheet.return_value = ws
        sec = mock.Mock(header=self.HEAD, start=1)
        with mock.patch.object(F.LO, "find_sections", return_value=[sec]):
            n = F.ensure_week_columns(book, "x", [D(2026, 12, 27), D(2027, 1, 3)],
                                      logfn=lambda *_: None)
        self.assertEqual(n, 0)
        ws.batch_update.assert_not_called()

    def test_board_tabs(self):
        from automations.local_office_1on1s.sales import week_tabs
        for year in (2026, 2027):
            self.assertEqual(sorted(week_tabs(["Sales Board WE 1.3", "Sales Board WE 12.27"], year)),
                             [D(2026, 12, 27), D(2027, 1, 3)])


class Others(unittest.TestCase):
    def test_gross_paycheck_newest_board_is_january(self):
        from automations.reps_gross_paycheck.sales_board import week_tabs
        got = week_tabs(_Book("Sales Board WE 12.27", "Sales Board WE 1.3", "Sales Board WE 6.7"),
                        D(2027, 1, 7))
        self.assertEqual(got[-1], (D(2027, 1, 3), "Sales Board WE 1.3"))
        self.assertEqual(got[0][0], D(2026, 6, 7))

    def test_onboarding_chart(self):
        from automations.shared.obcl_charts import chart_date
        with _on(D(2026, 12, 31)):
            self.assertEqual(chart_date({"date_text": "1/4"}, "D2D OBCL 1.4"), D(2027, 1, 4))
        with _on(D(2027, 1, 2)):
            self.assertEqual(chart_date({"date_text": "12/28"}, "D2D OBCL 12.28"), D(2026, 12, 28))

    def test_icd_onboarding_copies_the_newest_week(self):
        from automations.icd_onboarding.book import _newest_week
        tabs = _Book("OBCL 12.21", "OBCL 12.28", "OBCL 1.4").worksheets()
        self.assertEqual(_newest_week(tabs, D(2027, 1, 11)).title, "OBCL 1.4")

    def test_sales_board_rolled_into_january(self):
        from automations.sales_boards.run import shown_sunday
        self.assertEqual(shown_sunday("1.3", D(2026, 12, 27)), D(2027, 1, 3))
        self.assertEqual(shown_sunday("12.27", D(2027, 1, 3)), D(2026, 12, 27))
        self.assertEqual(shown_sunday("8.3", D(2026, 8, 30)), D(2026, 8, 30))

    def test_rendered_dates(self):
        from automations.tableau_screenshots.capture import parse_rendered_dates
        self.assertEqual(parse_rendered_dates("12/31 1/1", 2027, D(2027, 1, 2)),
                         [D(2026, 12, 31), D(2027, 1, 1)])

    def test_ad_day(self):
        from automations.icd_sales_board.ad_kpis import _day
        with _on(D(2027, 1, 2)):
            self.assertEqual(_day("12/30"), D(2026, 12, 30))

    def test_owner_audit_last_change(self):
        from automations.owner_rep_audit.run import last_change
        rows = [{"status": "done", "confirmed_on": "12/30", "office": "a"},
                {"status": "done", "confirmed_on": "1/2", "office": "b"}]
        self.assertEqual(last_change(rows, D(2027, 1, 2)), (D(2027, 1, 2), {"b"}))


if __name__ == "__main__":
    unittest.main()
