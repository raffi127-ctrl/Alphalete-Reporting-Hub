"""El Paso box filler (Eve 2026-12-04). Offline."""
import datetime as dt
import unittest

from automations.el_paso_new_starts_box import run as R
from automations.new_starts_box import config as C

W = 12


def row(**cells):
    r = [""] * W
    for i, v in cells.items():
        r[int(i[1:])] = v
    return r


def grid():
    g = [row(c8="Email")]                                   # row 1 roster labels
    g += [row(), row()]
    g += [row(c2="Gabriel Villalobos (Wk 2)", c8="gv@x.com"), row(c2="TOTALS")]
    g += [row(c2="New Starts/Raf"), row(c2="Classroom", c3="Trainers", c5="Location", c6="Team"), row(c2="Zyon Wells"),
          row(), row(c2=C.EL_PASO_TITLE),
          row(c2="Classroom", c4="Email", c5="Location", c6="Team", c7="Campaign"),
          row(c9="Roll Call"),
          row(c2="Hilario Pena", c4="hp@x.com", c5="El Paso", c6="Se7en Sins", c7="ATT"),
          row(), row()]
    return g


class Plan(unittest.TestCase):
    def test_new_person_gets_every_column_and_the_next_free_row(self):
        todo, notes, model = R.plan(grid(), [("lizeth davis", "ld@x.com")])
        self.assertEqual(model, 13)
        self.assertEqual(todo[0]["row"], 14)
        self.assertEqual(sorted(todo[0]["cells"].values()),
                         sorted(["Lizeth Davis", "ld@x.com", "El Paso", "Se7en Sins", "ATT"]))

    def test_nobody_twice(self):
        todo, notes, _ = R.plan(grid(), [("Hilario Pena", ""), ("Gabriel Villalobos", ""),
                                         ("Zyon Wells", ""), ("Other Name", "gv@x.com")])
        self.assertEqual(todo, [])
        self.assertEqual(len(notes), 4)

    def test_runs_past_the_grid_when_rows_run_out(self):
        todo, _n, _m = R.plan(grid(), [("A One", ""), ("B Two", ""), ("C Three", "")])
        self.assertEqual([t["row"] for t in todo], [14, 15, 16])

    def test_week_days_monday_to_yesterday(self):
        self.assertEqual(R.week_days(dt.date(2026, 12, 2)),
                         [dt.date(2026, 11, 30), dt.date(2026, 12, 1)])
        self.assertEqual(R.week_days(dt.date(2026, 11, 30)), [])


if __name__ == "__main__":
    unittest.main()
