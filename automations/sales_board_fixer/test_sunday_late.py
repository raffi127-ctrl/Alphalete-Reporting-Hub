"""python -m unittest automations.sales_board_fixer.test_sunday_late"""
import datetime as dt
import unittest

from automations.sales_board_fixer import sunday_late as S
from automations.sales_board_fixer import week_tab as W

DAYS = ("MON", "TUE", "WED", "THU", "FRI", "SAT", "SUN")
HEADS = ["Apps", "Int", "NL", "Roll Call"]
BANNER = ["x", "TEAM", "RUNNING WEEK TOTALS", ""] + [x for d in DAYS for x in (d, "", "", "")] + ["Trainer", ""]
DATES = ["", "", "", ""] + [x for d in range(14, 21) for x in (d, "", "", "")]
SUB = ["#", "WE", "APPS", "INT"] + HEADS * 7 + ["REP", "Days"]


def tab(*reps):
    """reps: (name, sun int, sun nl, sun roll call[, sun apps])"""
    rows = [[i, n[0], "=1", "=1"] + ["=1", "", "", ""] * 6
            + [n[4] if len(n) > 4 else "=AD+AE", n[1], n[2], n[3], "Cy", 12] for i, n in enumerate(reps, 1)]
    return [list(BANNER), DATES, list(SUB)] + rows + [["", "TOTALS", "=1", "=1"] + ["=1", "=1", "=1", ""] * 7]


class PlanTest(unittest.TestCase):
    def test_moves_by_name_with_the_roll_call(self):
        moves, ask = S.plan(tab(("Ann", "", "", ""), ("Bob (Wk 2)", 2, 1, "Here")),
                            tab(("Bob", "", "", ""), ("Ann", 1, "", "Here")))
        self.assertEqual(ask, [])
        self.assertEqual([(m["put"], set(m["clear"])) for m in moves],
                         [({"AD4": 2, "AE4": 1, "AF4": "Here"}, {"AD5", "AE5", "AF5"})])

    def test_days_off_and_zeros_stay(self):
        self.assertEqual(S.plan(tab(("Ann", "x", "", "Off"), ("Bob", 0, "", "T", "T")), tab(("Ann", "", "", ""))),
                         ([], []))

    def test_same_number_on_both_only_comes_off_the_new_tab(self):
        (m,), ask = S.plan(tab(("Ann", 2, "", "")), tab(("Ann", 2, "", "")))
        self.assertEqual((m["put"], m["clear"], ask), ({}, {"AD4": 2}, []))

    def test_a_clash_moves_nothing_of_that_rep(self):
        for old in (("Ann", 1, "", ""), ("Ann", "", "", "T", "T"), ("Someone", "", "", "")):
            moves, ask = S.plan(tab(("Ann", 2, 3, "")), tab(old))
            self.assertEqual((moves, len(ask)), ([], 1), old)

    def test_two_rows_with_the_name_ask(self):
        moves, ask = S.plan(tab(("Ann", 2, "", "")), tab(("Ann", "", "", ""), ("Ann", "", "", "")))
        self.assertEqual((moves, len(ask)), ([], 1))

    def test_wiped_headers_and_a_second_sun_banner(self):
        """Vincent's 12.13: 'SAT' 'SUN' over Saturday, no headers on Sunday."""
        old = tab(("Ann", "", "", ""))
        old[0][25] = "SUN"
        old[2][29:32] = ["", "", ""]
        (m,), ask = S.plan(tab(("Ann", 2, "", "")), old)
        self.assertEqual((m["put"], ask), ({"AD4": 2}, []))

    def test_never_on_a_sunday(self):
        self.assertEqual(S.do_owner(None, {}, dt.date(2026, 12, 20), True), ([], []))


class HistoryFixTest(unittest.TestCase):
    def test_only_the_closed_weeks_row(self):
        t = tab(("Ann", "", "", "")) + [["", "Reps"], ["", "WE 12/7 - 12/13", 5, 3], ["", "WE 11/30 - 12/6", 9, 9]]
        v = [[str(x) for x in r] for r in t]
        self.assertEqual(W.history_fix(v, t, t, ["WE 12/7 - 12/13", 7, 3]), {"C7": 7})
        self.assertEqual(W.history_fix(v, t, t, ["WE 1/4 - 1/10", 7, 3]), {})


if __name__ == "__main__":
    unittest.main()
