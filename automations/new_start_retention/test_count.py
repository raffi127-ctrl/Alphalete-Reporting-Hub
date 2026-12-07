"""New start retention counting (Raf 2026-12-07: only the box, followed week
to week; LinkedIn hires count).

    python -m automations.new_start_retention.test_count
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.new_start_retention import count as N


def rep(name, week, marks="PPPPPP"):
    first_t = marks.index("T") if "T" in marks else None
    term_monday = first_t is not None and all(x == "A" for x in marks[:first_t])
    return N.Rep(name, week, term_monday, first_t is None, marks=list(marks))


def w1(names, around=None):
    days = {d: len(names) for d in N.DAYS}
    return N.Week1(list(names), days, {d: 0 for d in N.DAYS},
                   list(names if around is None else around))


class SamePerson(unittest.TestCase):
    def test_box_spellings_seen_on_the_board(self):
        self.assertTrue(N.same_person("Keitydrick (KB) Branch WK1", "Keitydrick Branch (KB)"))
        self.assertTrue(N.same_person("Lezly Delarosa", "Lezly De La Rosa"))
        self.assertTrue(N.same_person("Ana Griffin (Wk 2)", "Anna Griffin"))

    def test_different_people_same_last_name(self):
        self.assertFalse(N.same_person("Zoria Johnson", "Amarea Johnson"))


class FollowTheBox(unittest.TestCase):
    def test_week3_only_counts_last_weeks_week2_survivors(self):
        # WE 12/6 bug: Wk3 was 17 because everyone marked 2nd Wk last week
        # (Jay Turnage's group, Mason...) was due Monday.
        last = {"week1": None,
                "wk2": N.WeekN(2, 2, 2, 0, 2, ["Ann Box", "Bo Box"], [], []),
                "wk3": N.WeekN(3, 0, 0, 0, 0, [], [], [])}
        reps = [rep("Ann Box (Wk 3)", 3), rep("Bo Box (Wk 3)", 3, "PPTTTT"),
                rep("Jay Turnage (Wk 3)", 3)]
        w = N.count_week_n(3, reps, list(last["wk2"].around_names))
        self.assertEqual((w.scheduled, w.showed_monday, w.terminated_eow, w.around_eow), (2, 2, 1, 1))
        self.assertEqual(w.transfers, ["Jay Turnage (Wk 3)"])

    def test_nickname_in_the_box(self):
        # box 'Nikki Valentine', board 'Shuminique Valentine' (WE 8/30 -> 9/6)
        w = N.count_week_n(2, [rep("Shuminique Valentine (Wk 2)", 2)], ["Nikki Valentine"])
        self.assertEqual((w.scheduled, w.around_eow, w.missing, w.transfers), (1, 1, [], []))

    def test_terminated_monday_does_not_show(self):
        w = N.count_week_n(4, [rep("Cole Bollman", 4, "TTTTTT")], ["Cole Bollman (Wk 3)"])
        self.assertEqual((w.scheduled, w.showed_monday, w.terminated_eow, w.around_eow), (1, 0, 1, 0))


class Extras(unittest.TestCase):
    def test_linkedin_hire_joins_week1(self):
        box = w1(["Ann Box"])
        out = N.add_extras(box, [rep("Cole Bollman", 1, "PPPPTT")], ["Cole Bollman"])
        self.assertEqual(out.showed["MONDAY"], 2)
        self.assertEqual(out.showed["FRIDAY"], 1)
        self.assertEqual(out.terminated["FRIDAY"], 1)
        self.assertEqual(out.around, ["Ann Box"])

    def test_not_added_twice_when_already_in_the_box(self):
        out = N.add_extras(w1(["Cole Bollman"]), [rep("Cole Bollman", 1)], ["Cole Bollman"])
        self.assertEqual(out.showed["MONDAY"], 1)

    def test_cole_is_listed(self):
        self.assertIn("Cole Bollman", N.EXTRA_WEEK1[dt.date(2026, 11, 1)])


if __name__ == "__main__":
    unittest.main()
