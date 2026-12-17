"""The knocks board by team: the board's Team column, then the trainer, then
the car (2026-12-17). Offline; made-up names.

    python -m unittest automations.nds_oof.test_by_team
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.nds_oof import by_team as BT
from automations.total_knocks import render as R
from automations.total_knocks.pull import SHEET_COLUMNS
from automations.weekly_knock_dispositions.teams import UNASSIGNED


class FakeBoard:
    """The sales board's half: {lower-case name: team}."""
    def __init__(self, teams):
        self.t = teams

    def team_for(self, rep):
        return self.t.get(" ".join(str(rep).split()).lower(), "")


BOARD = FakeBoard({"ana lead": "North", "ben lead": "South", "cat rep": "South", "dan noteam": ""})
ROLL = [["", "note"],
        ["Week Ending", "Status", "Leadership", "Campaign", "Roll Call", "2nd Rounder", "Trainer"],
        ["12.20", "New Start", "", "NDS", "Will Cornelius Mack", "x", "Ben Lead"],
        ["12.20", "New Start", "", "NDS", "Rowen Hope Vale", "x", "Ana  Lead"],
        ["12.20", "New Start", "", "NDS", "Tess Lynn Smit", "x", ""],
        ["12.20", "New Start", "", "Verizon", "Vera Zone", "x", "Ana Lead"],
        ["12.13", "Active", "", "NDS", "Will Cornelius Mack", "x", "Ana Lead"]]


def _crew():
    return BT.Crew(BOARD, BT.trainers_from(ROLL), {"Tess Lynn Smit": "Ana Lead", "Will Cornelius Mack": "Ana Lead"})


def _rec(name, knocks, sale=0):
    d = {c: "" for c in SHEET_COLUMNS}
    d.update({"Rep": name, "Total Knocks": str(knocks), "Total Talk to": "20", "Sale": str(sale),
              "First Knock": "1:30 PM", "Last Knock": "8:20 PM", "Gaps": "1", "Total Gaps": "20",
              "Hrs Knocking": "300"})
    return d


ROWS = [_rec("Ana Lead GP", 90), _rec("Rowen GP", 80), _rec("Tess Smit GP", 70, 1), _rec("Ben Lead", 100, 2),
        _rec("Cat Rep", 60), _rec("Will Mack", 200), _rec("New Person", 10)]


class Teams(unittest.TestCase):
    def test_the_newest_trainer_counts_and_only_nds(self):
        t = BT.trainers_from(ROLL)
        self.assertEqual(t, {"Will Cornelius Mack": "Ben Lead", "Rowen Hope Vale": "Ana Lead"})

    def test_board_then_trainer_then_car(self):
        c = _crew()
        self.assertEqual(c.how("Ana Lead GP (as of 8:38)"), ("North", "board"))
        self.assertEqual(c.how("Will Mack"), ("South", "trainer Ben Lead"))        # not the car's team
        self.assertEqual(c.how("Rowen GP"), ("North", "trainer Ana Lead"))         # a first name only
        self.assertEqual(c.how("Tess Smit GP"), ("North", "rides with Ana Lead"))
        self.assertEqual(c.how("New Person"), ("", ""))

    def test_two_that_fit_is_nobody(self):
        self.assertIsNone(BT.one_match("Rowen", ["Rowen Hope Vale", "Rowen Dale"]))

    def test_summary_is_ranked_and_adds_up(self):
        got = BT.summary(ROWS, _crew())
        self.assertEqual([(t, n, k, s) for t, n, k, _talk, s, _reps in got],
                         [("South", 3, 360, 2), ("North", 3, 240, 1), (UNASSIGNED, 1, 10, 0)])
        self.assertEqual(sum(k for _t, _n, k, *_x in got), sum(int(r["Total Knocks"]) for r in ROWS))


class Labels(unittest.TestCase):
    def test_shared_after_midnight_is_the_whole_day(self):
        day = dt.date(2026, 12, 16)
        got = BT.part_day({"Ana Lead GP": dt.datetime(2026, 12, 17, 0, 3), "Tess Smit GP": None,
                           "Rowen GP": dt.datetime(2026, 12, 16, 20, 38)}, day)
        self.assertEqual(list(got), ["Rowen GP"])

    def test_every_team_on_the_board_has_its_own_color(self):
        teams = ["Cinthya", "Corvex", "Direct Hit", "Jacob", "Andrew", "Generational"]
        self.assertEqual(len({R.team_color(t) for t in teams}), len(teams))


class Drawn(unittest.TestCase):
    def _bands(self, teams):
        seen, real = {}, R._draw

        def spy(header, rows, *a, **k):
            seen["rows"] = [list(r) for r in rows]
            return real(header, rows, *a, **k)
        R._draw = spy
        try:
            with tempfile.TemporaryDirectory() as d:
                R.render_knocks_boards(dt.date(2026, 12, 16), rows=ROWS, out_dir=Path(d), teams=teams)
        finally:
            R._draw = real
        return [r[1] for r in seen["rows"]]

    def test_most_knocks_first_with_the_reps_under_their_team(self):
        names = self._bands(_crew())
        self.assertEqual(names[1:], ["TEAM — SOUTH", "Will Mack", "Ben Lead", "Cat Rep",
                                     "TEAM — NORTH", "Ana Lead GP", "Rowen GP", "Tess Smit GP",
                                     "TEAM — UNASSIGNED", "New Person"])

    def test_a_book_without_a_rank_still_goes_a_to_z(self):
        class AZ:
            def team_for(self, rep):
                return {"Will Mack": "Zulu"}.get(rep, "Alpha")
        self.assertEqual([n for n in self._bands(AZ()) if n.startswith("TEAM")], ["TEAM — ALPHA", "TEAM — ZULU"])


if __name__ == "__main__":
    unittest.main()
