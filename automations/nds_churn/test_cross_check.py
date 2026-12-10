# -*- coding: utf-8 -*-
"""Our churn vs Tableau's two churn pages (Carlos 2026-12-10).

  python -m unittest automations.nds_churn.test_cross_check
"""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_churn import compute as C
from automations.nds_churn import cross_check as X

TODAY = dt.date(2026, 12, 10)


def _side(non30, byod30, non60, byod60):
    add = lambda a, b: (a[0] + b[0], a[1] + b[1])       # noqa: E731
    return {"nonbyod": {"0-30 Day": non30, "31-60 Day": non60},
            "byod": {"0-30 Day": byod30, "31-60 Day": byod60},
            "all": {"0-30 Day": add(non30, byod30), "31-60 Day": add(non60, byod60)}}


# the real 12/10 morning
OURS = _side((17, 187), (3, 109), (16, 87), (11, 70))
BEFORE = _side((20, 196), (3, 117), (13, 78), (11, 62))


class PageRates(unittest.TestCase):
    ROWS = [["Measure Names", "Owner Name", "Measure Values"],
            ["New/Port Trailing Act. Rate (10-19 Days)", "Carlos Hidalgo", "0.457943925"],
            ["0-30 Day Churn % ", "Atef Choudhury", "0.036931818"],
            ["0-30 Day Churn % ", "Carlos Hidalgo", "0.067567568"],      # the export's own trailing space
            ["30 Day Churn %", "Carlos Hidalgo", "0.171974522"],
            ["60 Day Churn %", "Carlos Hidalgo", ""]]

    def test_one_owner_both_buckets(self):
        self.assertEqual(X.page_rates(self.ROWS, "Carlos Hidalgo"),
                         {"0-30 Day": 0.067567568, "31-60 Day": 0.171974522})
        self.assertEqual(X.page_rates(self.ROWS, "Nobody Here"), {})

    def test_percent_text(self):
        self.assertAlmostEqual(X._rate("6.8%"), 0.068)
        self.assertIsNone(X._rate(""))


class Window(unittest.TestCase):
    def test_which_day(self):
        self.assertEqual(X.window_of(0.067567568, (20, 296), (23, 313)), "today")
        self.assertEqual(X.window_of(23 / 313, (20, 296), (23, 313)), "yesterday")
        self.assertEqual(X.window_of(0.0675, (20, 296), (23, 313)), "NEITHER DAY")   # close is not a match
        self.assertEqual(X.window_of(0.1, (1, 10), (2, 20)), "either day")
        self.assertEqual(X.window_of(0.0, (0, 0), (0, 5)), "yesterday")              # nothing activated today
        self.assertEqual(X.window_of(None, (1, 10), (2, 20)), "no number")


class Report(unittest.TestCase):
    def lines(self, by_rep, churn_rates):
        return X.report(TODAY, OURS, BEFORE, by_rep, churn_rates)

    def test_the_12_10_morning(self):
        out = self.lines({"all": {"0-30 Day": 0.067567568, "31-60 Day": 0.171974522},
                          "nonbyod": {"0-30 Day": 17 / 187, "31-60 Day": 16 / 87},
                          "byod": {"0-30 Day": 3 / 109, "31-60 Day": 11 / 70}},
                         {"0-30 Day": (23, 313), "31-60 Day": (24, 140)})
        self.assertEqual(out[-4], "0-30 Day, counting through 12/10: Non-BYOD 17/187 = 9.09%  "
                                  "BYOD 3/109 = 2.75%  all phones 20/296 = 6.76%")
        self.assertEqual(out[-3], "0-30 Day, counting through 12/09: Non-BYOD 20/196 = 10.20%  "
                                  "BYOD 3/117 = 2.56%  all phones 23/313 = 7.35%")
        self.assertEqual(out[-2], "Tableau Churn & Activation Rate (Rep): Non-BYOD 9.09% -> today  "
                                  "BYOD 2.75% -> today  all phones 6.76% -> today")
        self.assertEqual(out[-1], "Tableau Churn Rates: all phones 23/313 = 7.35% -> yesterday")

    def test_an_ignored_filter_is_said_not_matched(self):
        same = {"0-30 Day": 0.067567568, "31-60 Day": 0.171974522}
        out = self.lines({"all": same, "nonbyod": dict(same), "byod": dict(same)}, {})
        self.assertIn("Non-BYOD: the filter did not take", out[-2])
        self.assertIn("all phones 6.76% -> today", out[-2])
        self.assertEqual(out[-1], "Tableau Churn Rates: n/a")

    def test_a_page_that_did_not_load(self):
        out = self.lines({}, {"0-30 Day": (19, 300)})
        self.assertIn("all phones n/a -> no number", out[-2])
        self.assertTrue(out[-1].endswith("NEITHER DAY"))


class Counts(unittest.TestCase):
    def test_all_phones_is_non_byod_plus_byod_never_air(self):
        rc = {("wireless", C.TOTAL): {"0-30 Day": {"act": 187, "disc": 17}, "31-60 Day": {"act": 87, "disc": 16}},
              ("byod", C.TOTAL): {"0-30 Day": {"act": 109, "disc": 3}, "31-60 Day": {"act": 70, "disc": 11}},
              ("air", C.TOTAL): {"0-30 Day": {"act": 4, "disc": 2}, "31-60 Day": {"act": 5, "disc": 0}}}
        with mock.patch.object(X.C, "rep_churn", return_value=rc):
            self.assertEqual(X.counts([], TODAY), OURS)
        with mock.patch.object(X.C, "rep_churn", return_value={}):
            self.assertEqual(X.counts([], TODAY)["all"]["0-30 Day"], (0, 0))


if __name__ == "__main__":
    unittest.main()
