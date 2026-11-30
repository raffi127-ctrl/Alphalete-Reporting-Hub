"""Roll Call Off / T -> Line Up OFF / Terminated, next to Raf's typed names."""
import datetime as dt
import unittest

from automations.alphalete_sales_board import lineup_pool as P

MON, TUE = dt.date(2026, 11, 30), dt.date(2026, 12, 1)


def board(mon=("", "", ""), tue=("", "", "")):
    rows = [["", "", "", "MON", "", "TUES", ""], [""] * 7,
            ["", "#", "WE", "Apps", "Roll Call", "Apps", "Roll Call"]]
    for i, name in enumerate(["Ana Griffin", "Travis Smith", "Zyon Wells"]):
        rows.append(["", str(i + 1), name, "0", mon[i], "0", tue[i]])
    rows.append(["", "", "TOTALS", "", "", "", ""])
    return rows


def lineup(off=("Raphael Luzes", "", "", "Tony Jones"), term=("Taryn Scott", "", "", "")):
    rows = [["", "Car Ride"], [""], ["", "Rep names from \nSales Board", "OFF", "O-NA", "Terminated"]]
    for o, t in zip(off, term):
        rows.append(["", "x", o, "", t])
    return rows


class Pool(unittest.TestCase):
    def test_off_goes_in_first_empty_cell_under_rafs_names(self):
        marks = P.todays_marks(board(mon=("Off", "", "")), MON)
        writes, state, _ = P.plan(lineup(), marks, {"written": []}, MON)
        self.assertEqual(writes, [("C5", "Ana Griffin")])
        self.assertEqual(state["written"][0]["row"], 5)

    def test_t_goes_to_terminated(self):
        marks = P.todays_marks(board(mon=("", "T", "")), MON)
        writes, _, _ = P.plan(lineup(), marks, {"written": []}, MON)
        self.assertEqual(writes, [("E5", "Travis Smith")])

    def test_name_already_typed_is_not_written_twice(self):
        marks = P.todays_marks(board(mon=("", "", "OFF")), MON)
        writes, _, _ = P.plan(lineup(off=("Zyon  Wells ", "", "", "")), marks, {"written": []}, MON)
        self.assertEqual(writes, [])

    def test_monday_off_leaves_on_tuesday(self):
        lu = lineup(off=("Raphael Luzes", "Ana Griffin", "", "Tony Jones"))
        state = {"written": [{"col": "OFF", "row": 5, "name": "Ana Griffin", "day": MON.isoformat()}]}
        writes, new, _ = P.plan(lu, P.todays_marks(board(), TUE), state, TUE)
        self.assertEqual(writes, [("C5", "")])
        self.assertEqual(new["written"], [])

    def test_rafs_names_are_never_cleared(self):
        writes, _, _ = P.plan(lineup(), P.todays_marks(board(), TUE), {"written": []}, TUE)
        self.assertEqual(writes, [])

    def test_a_cell_a_person_retyped_is_theirs(self):
        lu = lineup(off=("Raphael Luzes", "Someone Else", "", "Tony Jones"))
        state = {"written": [{"col": "OFF", "row": 5, "name": "Ana Griffin", "day": MON.isoformat()}]}
        writes, new, _ = P.plan(lu, P.todays_marks(board(), TUE), state, TUE)
        self.assertEqual(writes, [])
        self.assertEqual(new["written"], [])

    def test_terminated_stays_after_the_day(self):
        lu = lineup(term=("Taryn Scott", "Travis Smith", "", ""))
        state = {"written": [{"col": "Terminated", "row": 5, "name": "Travis Smith",
                              "day": MON.isoformat()}]}
        writes, new, _ = P.plan(lu, P.todays_marks(board(), TUE), state, TUE)
        self.assertEqual(writes, [])
        self.assertEqual(len(new["written"]), 1)

    def test_same_day_t_undone_is_cleared(self):
        lu = lineup(term=("Taryn Scott", "Travis Smith", "", ""))
        state = {"written": [{"col": "Terminated", "row": 5, "name": "Travis Smith",
                              "day": MON.isoformat()}]}
        writes, _, _ = P.plan(lu, P.todays_marks(board(), MON), state, MON)
        self.assertEqual(writes, [("E5", "")])

    def test_no_pool_header_does_nothing(self):
        writes, _, log = P.plan([["", "x"]], {"OFF": ["Ana"], "T": []}, {"written": []}, MON)
        self.assertEqual(writes, [])
        self.assertTrue(log)


class Stf(unittest.TestCase):
    def test_stf_goes_under_the_typed_ones(self):
        lu = [r + [""] for r in lineup()]
        lu[2][-1] = "STF"
        lu[3][-1] = "Pranish Shrestha"
        marks = P.todays_marks(board(mon=("", "", "STF")), MON)
        writes, _, _ = P.plan(lu, marks, {"written": []}, MON)
        self.assertEqual(writes, [("F5", "Zyon Wells")])


class Skip(unittest.TestCase):
    NOW = dt.datetime(2026, 11, 30, 9, 0)

    def test_same_marks_within_the_hour_skip(self):
        marks = {"OFF": ["Ana Griffin"], "T": []}
        state = {"marks": P.fingerprint(marks, MON), "checked_at": self.NOW.isoformat()}
        self.assertFalse(P.needs_look(state, marks, MON, self.NOW + dt.timedelta(minutes=5)))

    def test_a_change_looks(self):
        state = {"marks": P.fingerprint({"OFF": [], "T": []}, MON), "checked_at": self.NOW.isoformat()}
        self.assertTrue(P.needs_look(state, {"OFF": ["Ana Griffin"], "T": []}, MON, self.NOW))

    def test_an_hour_later_looks_anyway(self):
        marks = {"OFF": [], "T": []}
        state = {"marks": P.fingerprint(marks, MON), "checked_at": self.NOW.isoformat()}
        self.assertTrue(P.needs_look(state, marks, MON, self.NOW + dt.timedelta(minutes=61)))

    def test_a_new_day_looks(self):
        marks = {"OFF": [], "T": []}
        state = {"marks": P.fingerprint(marks, MON), "checked_at": self.NOW.isoformat()}
        self.assertTrue(P.needs_look(state, marks, TUE, self.NOW))


if __name__ == "__main__":
    unittest.main()
