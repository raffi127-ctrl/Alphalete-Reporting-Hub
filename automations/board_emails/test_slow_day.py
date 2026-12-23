"""A slow day SaraPlus confirms is not held; anything less sure still is."""
import datetime as dt
import json
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from automations.board_emails import auto_send as A
from automations.board_emails import slow_day as S

TUE = dt.date(2026, 12, 29)
GRID = [["B2B", "", "Monday", "Tuesday", "RUNNING WEEK TOTALS"],
        ["", "", "21", "22", ""],
        ["1", "Ann Bee", "28", "17", "45"],
        ["2", "Cee Dee", "10", "0", "10"],
        ["Totals", "", "38", "17", "55"],
        ["Last Week", "", "37", "40", "211"]]


def _short(sales, grid=GRID):
    from automations.org_sales_board import screenshot_email as se
    slow = lambda *a: S.is_slow_day(*a, sales=sales)
    with mock.patch.object(se, "_daily_section_ranges",
                           lambda g: [("s", "A1:E6")]):
        return A.short_sections(grid, TUE, slow_day=slow)


class SlowDay(unittest.TestCase):
    def test_saraplus_agrees_so_it_is_not_held(self):
        self.assertEqual(_short(lambda d: {"ann bee": 20, "cee dee": 0}), [])

    def test_saraplus_sold_more_so_it_is_held(self):
        self.assertEqual(len(_short(lambda d: {"ann bee": 20, "cee dee": 9})), 1)

    def test_an_owner_with_no_read_is_held(self):
        self.assertEqual(len(_short(lambda d: {"ann bee": 17})), 1)

    def test_a_failed_lookup_is_held(self):
        def boom(_d):
            raise RuntimeError("sheet down")
        self.assertEqual(len(_short(boom)), 1)

    def test_days_before_it_started_stay_held(self):
        self.assertFalse(S.is_slow_day("B2B", ["Ann Bee"], 5,
                                       dt.date(2026, 12, 22),
                                       sales=lambda d: {"ann bee": 5}))

    def test_other_sections_are_held_without_asking(self):
        g = [["ATT Fiber Team"] + GRID[0][1:]] + GRID[1:]
        ask = mock.Mock()
        self.assertEqual(len(_short(ask, g)), 1)
        ask.assert_not_called()


class SaraplusSales(unittest.TestCase):
    def _read(self, *rows):
        from automations.icd_alerts import offices as O
        from automations.recruiting_report import fill
        head = ["Office", "Day", "Records JSON", "Received At", "Sales JSON"]
        book = mock.Mock()
        book.worksheet.return_value.get_all_values.return_value = [head, *rows]
        offs = {"ann": NS(owner="Ann Bee", campaign="b2b")}
        with mock.patch.object(fill, "open_by_key", lambda _k: book), \
                mock.patch.object(O, "all_offices", lambda: offs):
            return S.saraplus_sales(TUE)

    SOLD = json.dumps({"R": {"Int": 1, "Int Up": 5, "NL": 2,
                             "Credit Checked": 4}})

    def test_counts_apps_from_a_read_after_the_day_ended(self):
        got = self._read(["ann", "2026-12-29", "", "12/30/2026 1:02:36", self.SOLD])
        self.assertEqual(got, {"ann bee": 3})

    def test_a_read_during_the_day_does_not_count(self):
        self.assertEqual(self._read(
            ["ann", "2026-12-29", "", "12/29/2026 17:00:00", self.SOLD]), {})

    def test_an_empty_read_does_not_count(self):
        self.assertEqual(self._read(
            ["ann", "2026-12-29", "", "12/30/2026 1:02:36", "{}"]), {})


if __name__ == "__main__":
    unittest.main()
