"""python -m unittest automations.spectrum_order_log.test_run"""
import datetime as dt
import unittest

from automations.spectrum_order_log import run


class MergeWeeks(unittest.TestCase):
    def test_columns_matched_by_name_and_duplicates_dropped(self):
        a = (["Unique Id", "Rep Name"], [["1", "Ann"], ["2", "Bo"]])
        b = (["Rep Name", "Unique Id"], [["Cy", "3"], ["Bo", "2"]])
        fields, rows = run.merge_weeks([a, b])
        self.assertEqual(fields, ["Unique Id", "Rep Name"])
        self.assertEqual(rows, [["1", "Ann"], ["2", "Bo"], ["3", "Cy"]])

    def test_field_missing_from_one_week_is_blank(self):
        a = (["Unique Id", "PIA $"], [["1", "5"]])
        b = (["Unique Id"], [["2"]])
        _, rows = run.merge_weeks([a, b])
        self.assertEqual(rows, [["1", "5"], ["2", ""]])


class WeekUrl(unittest.TestCase):
    def test_one_week(self):
        self.assertTrue(run.week_url([dt.date(2026, 12, 5)]).endswith(
            "OrderLog?Sale%20Week=2026-12-05"))

    def test_whole_window_unchanged(self):
        today = dt.date(2026, 12, 1)
        self.assertEqual(run.orderlog_url(today), run.week_url(run.sale_weeks(today)))
        self.assertIn("2026-12-05,2026-11-28", run.orderlog_url(today))


if __name__ == "__main__":
    unittest.main()
