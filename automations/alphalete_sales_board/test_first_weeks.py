"""Friday 1st weeks: New Starts box -> top of the board (Eve 2026-11-22)."""
from __future__ import annotations

import datetime as dt
import re
import unittest

from automations.alphalete_sales_board import first_weeks as FW
from automations.apex_new_starts import board as AB

TODAY = dt.date(2026, 11, 20)


def _cand(name, trainer="", team="", roll=None):
    return AB.Candidate(name=name, trainer=trainer, email="", location="",
                        team=team, reason_lost="",
                        roll=roll or {0: "CR", 1: "Here", 2: "Here"},
                        tab="Sales Board WE 11.22", row=0,
                        week_start=dt.date(2026, 11, 16))


# Row 1 holds the labels (row 3 says REP over several columns -- never used).
R1 = ["", "", "", "MON", "Trainer", "Field Status", "Campaign", "Team",
      "Leadership Status", "Start Date", "Location", "Email"]


def _row(name="", trainer="", status="", camp="", team=""):
    return ["", "", name, "", trainer, status, camp, team, "", "", "", ""]


def _grid(reps, blanks=3):
    g = [R1, [""] * 12, ["", "", "WE", "Apps"] + [""] * 8]
    g += [_row(*r) for r in reps] + [_row() for _ in range(blanks)]
    g += [["", "", "TOTALS"] + [""] * 9]
    return g


class FakeWS:
    def __init__(self, grid):
        self.grid = [list(r) for r in grid]
        self.title = "Sales Board WE 11.22"

    def _set(self, a1, v):
        m = re.match(r"([A-Z]+)(\d+)", a1)
        col = 0
        for ch in m.group(1):
            col = col * 26 + ord(ch) - 64
        r = int(m.group(2))
        row = self.grid[r - 1]
        row += [""] * (col - len(row))
        row[col - 1] = v

    def update_acell(self, a1, v):
        self._set(a1, v)

    def batch_update(self, ups, value_input_option=None):
        for u in ups:
            self._set(u["range"], u["values"][0][0])

    def get_all_values(self):
        return [list(r) for r in self.grid]


ROSTER = [("Pranish Shrestha", "", "Entry Level", "ATT", "Hashiras"),
          ("Willie Henderson", "", "", "ATT", "Ceaseless"),
          ("Kaniyah Moore", "Jay Turnage", "1st Wk", "Spectrum", "Alphaletes")]


class TestPlan(unittest.TestCase):
    def test_adds_missing_with_everything_filled(self):
        g = _grid(ROSTER)
        p = FW.plan(g, [_cand("Jovani Martinez", "Pranish")])
        self.assertEqual(len(p["add"]), 1)
        vals = p["add"][0][1]
        self.assertEqual(vals["Trainer"], "Pranish Shrestha")
        self.assertEqual(vals["Team"], "Hashiras")          # trainer's team
        self.assertEqual(vals["Campaign"], "ATT")
        self.assertEqual(vals["Field Status"], "1st Wk")
        self.assertEqual(vals["Leadership Status"], "In Training")
        self.assertEqual(vals["Start Date"], "11/16/2026")

    def test_terminated_never_goes_up(self):
        g = _grid(ROSTER)
        p = FW.plan(g, [_cand("Toni Gabaldon", "Willie", roll={0: "CR", 3: "Terminated"})])
        self.assertEqual(p["add"], [])
        self.assertTrue(p["skipped"])

    def test_week1_again_ticked_stays_in_the_box(self):
        # Eve 2026-12-02: 'Week 1 again?' checkbox -> not moved up this week
        g = _grid(ROSTER)
        g += [["", "", "New Starts/Raf"] + [""] * 9,
              ["", "", "Classroom"] + [""] * 8 + ["Week 1 again?"],
              ["", "", "Zyon Wells"] + [""] * 8 + ["TRUE"],
              ["", "", "Jovani Martinez"] + [""] * 8 + ["FALSE"]]
        p = FW.plan(g, [_cand("Zyon Wells", "Willie"), _cand("Jovani Martinez", "Pranish")])
        self.assertEqual([c.name for c, _ in p["add"]], ["Jovani Martinez"])
        self.assertTrue(any("Zyon Wells" in s and "Week 1 again" in s for s in p["skipped"]))

    def test_blank_days_after_terminated_still_terminated(self):
        g = _grid(ROSTER)
        p = FW.plan(g, [_cand("Toni Gabaldon", "Willie",
                              roll={0: "CR", 1: "Here", 2: "Terminated", 3: "", 4: ""})])
        self.assertEqual(p["add"], [])
        self.assertEqual(p["doubt"], [])
        self.assertTrue(p["skipped"])

    def test_roll_call_after_terminated_asks_eve(self):
        g = _grid(ROSTER)
        p = FW.plan(g, [_cand("Toni Gabaldon", "Willie",
                              roll={0: "CR", 2: "Terminated", 3: "Here"})])
        self.assertEqual(p["add"], [])
        self.assertEqual(p["skipped"], [])
        self.assertIn("'Here' on Thursday", p["doubt"][0])

    def test_already_on_board_only_fills_empty_cells(self):
        g = _grid(ROSTER + [("Carmen Lopez", "", "1st Wk", "ATT", "Ceaseless")])
        p = FW.plan(g, [_cand("Carmen Lopez", "Willie Henderson")])
        self.assertEqual(p["add"], [])
        (_c, _row_n, cells), = p["complete"]
        self.assertEqual(list(cells.values())[0], "Willie Henderson")
        self.assertNotIn("1st Wk", cells.values())           # typed value kept

    def test_nickname_in_box_matches_board(self):
        g = _grid(ROSTER + [("Alexis Justice", "Bas El Hassan", "1st Wk", "ATT", "Hashiras")])
        p = FW.plan(g, [_cand("Alexis (Lexi) Justice", "Bas")])
        self.assertEqual(p["add"], [])

    def test_shared_surname_is_a_different_person(self):
        g = _grid(ROSTER)
        p = FW.plan(g, [_cand("Ailonnie Moore", "Willie")])
        self.assertEqual(len(p["add"]), 1)

    def test_near_spelling_is_held_for_a_person(self):
        g = _grid(ROSTER + [("Jovanni Martinez", "", "1st Wk", "", "")])
        p = FW.plan(g, [_cand("Jovani Martinez", "Pranish")])
        self.assertEqual(p["add"], [])
        self.assertTrue(any("could be" in d for d in p["doubt"]))

    def test_short_trainer_read_from_board_trainer_column(self):
        g = _grid(ROSTER + [("Gerardo Marquez", "Bas El Hassan", "2nd Wk", "ATT", "Hashiras")])
        p = FW.plan(g, [_cand("Priscilla Hernandez Ibarra", "Bas", team="Hashiras")])
        self.assertEqual(p["add"][0][1]["Trainer"], "Bas El Hassan")

    def test_bare_and_respaced_trainer_spellings_are_one_person(self):
        # Eve 2026-12-19: 'Bas' typed on other rows hid 'Bas El Hassan'
        g = _grid(ROSTER + [("Rep One", "Bas"), ("Rep Two", "Bas El Hassan"),
                            ("Rep Three", "Bas El Hassan"), ("Rep Four", "Bas Elhassan")])
        p = FW.plan(g, [_cand("Jovani Martinez", "Bas", team="Hashiras")])
        self.assertEqual(p["add"][0][1]["Trainer"], "Bas El Hassan")
        self.assertEqual(p["doubt"], [])

    def test_two_different_trainers_still_ask(self):
        g = _grid(ROSTER + [("Rep One", "Bas El Hassan"), ("Rep Two", "Bas Smith")])
        p = FW.plan(g, [_cand("Jovani Martinez", "Bas")])
        self.assertEqual(p["add"][0][1]["Trainer"], "Bas")
        self.assertTrue(p["doubt"])

    def test_came_in_before_rescheduling_still_goes_up(self):
        p = FW.plan(_grid(ROSTER), [_cand("Jovani Martinez", "Pranish",
                                          roll={0: "CR", 1: "Here", 2: "Reschedule"})])
        self.assertEqual(len(p["add"]), 1)


class TestApply(unittest.TestCase):
    def test_rescheduled_stays_in_the_box_and_gets_ticked(self):
        # Eve 2026-12-19: CR Monday, RESCHEDULE every day after -> went up
        box = [["", "", "New Starts/Raf"] + [""] * 9,
               ["", "", "Classroom"] + [""] * 8 + ["Week 1 again?"],
               ["", "", "Jovani Martinez"] + [""] * 9,
               ["", "", "Cal Later"] + [""] * 9]
        ws = FakeWS(_grid(ROSTER) + box)
        g = ws.get_all_values()
        p = FW.plan(g, [_cand("Jovani Martinez", "Pranish"),
                        _cand("Cal Later", "Willie", roll={0: "CR", 1: "RESCHEDULE",
                                                          2: "Rescheduled"})])
        self.assertEqual([c.name for c, _ in p["add"]], ["Jovani Martinez"])
        self.assertEqual(p["resched"], ["Cal Later"])
        self.assertEqual(FW.apply(ws, g, p), [])
        rows = [r for r in ws.grid if r[2] == "Cal Later"]
        self.assertEqual(len(rows), 1)
        self.assertIs(rows[0][11], True)
        self.assertTrue(any("Cal Later" in l for l in FW.summary("t", p)))

    def test_writes_name_and_details_into_a_blank_row(self):
        ws = FakeWS(_grid(ROSTER))
        g = ws.get_all_values()
        p = FW.plan(g, [_cand("Jovani Martinez", "Pranish")])
        notes = FW.apply(ws, g, p)
        self.assertEqual(notes, [])
        row = next(r for r in ws.grid if r[2] == "Jovani Martinez")
        self.assertEqual(row[4], "Pranish Shrestha")
        self.assertEqual(row[5], "1st Wk")
        self.assertEqual(row[7], "Hashiras")

    def test_no_blank_rows_says_so(self):
        ws = FakeWS(_grid(ROSTER, blanks=0))
        g = ws.get_all_values()
        p = FW.plan(g, [_cand("Jovani Martinez", "Pranish")])
        notes = FW.apply(ws, g, p)
        self.assertTrue(notes and "NOT added" in notes[0])




class ElPasoBoxTest(unittest.TestCase):
    """Eve 2026-12-21: WE 12.20's El Paso 1st weeks never went up -- only the
    New Starts/Raf box was read."""

    def test_reads_el_paso_box(self):
        from automations.alphalete_sales_board import first_weeks as FW
        w = 12
        def row(*cells):
            r = [""] * w
            for i, v in cells:
                r[i] = v
            return r
        grid = [row() for _ in range(5)] + [
            row((2, "New Starts - El Paso")),
            row((2, "Classroom"), (3, "Trainers"), (4, "Location"), (5, "Team"),
                (6, "Monday"), (7, "Tuesday")),
            row((6, "Roll Call"), (7, "Roll Call")),
            row(),
            row((2, "Abraham Vega"), (3, "Algemar Kennel"), (4, "El Paso"),
                (5, "Se7en Sins"), (6, "Here")),
            row((2, "Aaron Chan"), (3, "Sage Ortiz"), (6, "Here"), (7, "Terminated")),
            row(),
            row((2, "Leadership Promotions from this week")),
        ]
        got = FW.read_el_paso(grid, "Sales Board WE 12.20", dt.date(2026, 12, 21))
        self.assertEqual([c.name for c in got], ["Abraham Vega", "Aaron Chan"])
        self.assertEqual((got[0].trainer, got[0].location, got[0].team, got[0].row),
                         ("Algemar Kennel", "El Paso", "Se7en Sins", 10))
        self.assertTrue(got[1].terminated)

    def test_no_box_is_empty(self):
        from automations.alphalete_sales_board import first_weeks as FW
        self.assertEqual(FW.read_el_paso([["", "", "x"]], "Sales Board WE 12.20"), [])


if __name__ == "__main__":
    unittest.main()
