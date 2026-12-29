"""Monday's OBCL new starts -> Line Up list + Sales Board box."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from automations.new_starts_box import names_fill as N

OBCL = [["12/28/2026"], ["#", "Name", "Last Name", "Classroom", "Final Status"],
        ["1", "Oscar", "Sample", "Bas", "Owner submitted"],
        ["2", "Pat", "Example", "Willie", "Showed Up To CR"],
        ["3", "Early", "Room", "Willie", ""],
        ["4", "No", "Room", "", "Owner submitted"],
        ["5", "Gone", "Person", "JD", "Terminated"],
        ["6", "Pat ", "Example", "Willie", "Showed Up To CR"],
        ["", "Early", "Room", "Early Room", ""]]


def lineup(names=("", "", ""), term=("", "", "")):
    return [["", "Car Ride"], ["", "Rep names from \nSales Board", "New Starts", "Terminated"]] + [
        ["", "x", n, t] for n, t in zip(names, term)]


def board(names=("", "", ""), el_paso=""):
    head = ["", "", "Classroom", "Trainers", "Location", "Team", "Monday"]
    return ([["", "", "TOTALS", "", "", "", ""], ["", "", "New Starts/Raf", "", "", "", ""], head,
             ["", "", "", "", "", "", "Roll Call"]]
            + [["", "", n, "", "", "", ""] for n in names]
            + [[""] * 7, ["", "", "New Starts - El Paso", "", "", "", ""], head,
               ["", "", el_paso, "", "", "", ""]])


class Plans(unittest.TestCase):
    def test_classroom_and_status_both_needed(self):
        self.assertEqual(N.showed_up(OBCL), ["Oscar Sample", "Pat Example"])

    def test_text_is_exact_so_stations_goes_green(self):
        g = OBCL[:2] + [["1", "Samantha (SJ) ", "Fakename", "Willie", "Owner submitted"]]
        self.assertEqual(N.showed_up(g), ["Samantha (SJ)  Fakename"])

    def test_lineup_first_empty_cells_other_spelling_not_doubled(self):
        w, _ = N.plan_lineup(lineup(("Oscar Sample Jr", "", "Ana B")), ["Oscar Sample", "Pat Example", "Kim Tester"])
        self.assertEqual(w, [("C4", "Pat Example"), ("C6", "Kim Tester")])

    def test_terminated_on_the_lineup_is_not_added(self):
        self.assertEqual(N.plan_lineup(lineup(term=("Kim Tester", "", "")), ["Kim Tester"])[0], [])

    def test_ambiguous_is_left_to_a_person(self):
        w, notes = N.plan_lineup(lineup(("Juan Garcia Diaz", "Juan Garcia Paz", "")), ["Juan Garcia"])
        self.assertEqual(w, [])
        self.assertIn("a person decides", notes[0])

    def test_box_skips_roll_call_row_and_stays_out_of_el_paso(self):
        w, notes = N.plan_box(board(("", "Ana B", ""), el_paso="Luis Paz"),
                              ["Luis Paz", "Kim Tester", "Lee Mockup", "One More"])
        self.assertEqual(w, [("C5", "Kim Tester"), ("C7", "Lee Mockup")])
        self.assertIn("no room for One More", notes[0])

    def test_box_row_with_leftover_data_is_not_free(self):
        g = board()
        g[4][3] = "Some Trainer"
        self.assertEqual(N.plan_box(g, ["Kim Tester"])[0], [("C6", "Kim Tester")])

    def test_due(self):
        mon = dt.datetime(2026, 12, 28, 14, 0)
        self.assertTrue(N.due(mon, {}))
        self.assertFalse(N.due(mon.replace(hour=13), {}))
        self.assertFalse(N.due(mon, {"checked_at": "2026-12-28T13:55:00"}))
        self.assertTrue(N.due(mon + dt.timedelta(days=1), {"checked_at": "2026-12-28T23:55:00"}))
        self.assertFalse(N.due(mon + dt.timedelta(days=2), {}))


class Tab:
    def __init__(self, title, grid):
        self.title, self.grid, self.wrote = title, grid, []

    def get_all_values(self):
        return self.grid

    def batch_update(self, data, value_input_option=None):
        self.wrote += [(d["range"], d["values"][0][0]) for d in data]


class Sync(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.state = Path(d.name) / "s.json"
        self.lu, self.bd = Tab("Line up WE 1.03", lineup()), Tab("Sales Board WE 1.3", board())
        tabs = [self.lu, self.bd]
        self.sh = NS(worksheets=lambda: tabs,
                     worksheet=lambda t: next(x for x in tabs if x.title == t))
        self.client = NS(open_by_key=lambda k: NS(title="b", worksheets=lambda: [Tab("D2D OBCL 12.28", OBCL)]))

    def run_it(self, apply=True):
        return N.sync(self.sh, self.client, dt.date(2026, 12, 28), apply, self.state, log=lambda s: None)

    def test_writes_both_then_a_deleted_name_stays_deleted(self):
        self.assertEqual(self.run_it(), 4)
        self.assertEqual(self.lu.wrote, [("C3", "Oscar Sample"), ("C4", "Pat Example")])
        self.assertEqual(self.bd.wrote, [("C5", "Oscar Sample"), ("C6", "Pat Example")])
        self.assertEqual(self.run_it(), 0)       # grids still blank = deleted by hand

    def test_dry_run_writes_nothing(self):
        self.assertEqual(self.run_it(False), 4)
        self.assertEqual(self.lu.wrote + self.bd.wrote, [])
        self.assertFalse(self.state.exists())

    def test_one_list_failing_does_not_stop_the_other_and_retries(self):
        with mock.patch.object(self.lu, "batch_update", side_effect=RuntimeError("protected")):
            self.assertEqual(self.run_it(), 2)
        self.assertEqual(self.run_it(), 2)
        self.assertEqual(len(self.lu.wrote), 2)
        self.assertEqual(len(self.bd.wrote), 2)


if __name__ == "__main__":
    unittest.main()
