"""The under-0.6% box must land under Raf's table, find itself again, and never
be read back as zip rows by the 4am fill.

    python -m unittest automations.fiber_zip_penetration.test_under06_box -v
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.fiber_zip_penetration import block, core, tracker
from automations.fiber_zip_penetration import under06_box as B

DAYS = [(dt.date(2026, 12, 12), ["75001"] * 35), (dt.date(2026, 12, 13), ["75001"] * 34)]
TABLE = [["", "", "", ""],
         ["City, State", "Zip Code", "Fiber doors", "Current Penetration Rate"],
         ["Addison, TX", "75001", "100", "0.10%"],
         ["Dallas, TX", "75210", "100", "0.20%"],
         ["-", "Total", "200", "0.15%"]]


def with_box():
    v = [list(r) for r in TABLE]
    spot, _ = B.place(v)
    v += [[""] * 4 for _ in range(spot["row"] - len(v))]
    return v + [[str(x) for x in r] for r in B.grid(DAYS)]


class Box(unittest.TestCase):

    def test_newest_day_first(self):
        self.assertEqual(B.grid(DAYS), [[B.CORNER, "Sun 12/13", "Sat 12/12"], ["", "", ""],
                                        [B.LABEL, 34, 35]])

    def test_goes_under_total_then_finds_itself(self):
        self.assertEqual(B.place(TABLE)[0], {"row": 7, "col": 0, "new": True})
        self.assertEqual(B.place(with_box())[0], {"row": 7, "col": 0, "new": False})

    def test_never_over_somebody_elses_cells(self):
        v = [list(r) for r in TABLE] + [[""] * 4 for _ in range(6)]
        v[8][2] = "note"
        self.assertEqual(B.blocked(v, B.place(v)[0], 3), ["C9"])

    def test_its_own_cells_are_fine_but_a_note_beside_it_is_not(self):
        v = with_box()
        self.assertEqual(B.blocked(v, B.place(v)[0], 4), [])
        v[9] = v[9][:3] + ["note"]
        self.assertEqual(B.blocked(v, B.place(v)[0], 4), ["D10"])

    def test_a_new_week_made_by_hand_without_the_box_gets_it_with_all_the_history(self):
        tabs = {"Line up WE 12.13": with_box(), "Line up WE 12.20": [list(r) for r in TABLE]}
        mon = dt.date(2026, 12, 14)
        self.assertEqual(core.target_tabs(list(tabs), mon), ["Line up WE 12.20"])
        self.assertTrue(B.place(tabs["Line up WE 12.20"])[0]["new"])
        self.assertEqual(B.grid(DAYS + [(mon, ["75001"] * 33)])[2], [B.LABEL, 33, 34, 35])

    def test_the_fill_never_reads_the_box_as_zips(self):
        v = with_box()
        data = {z: {"pct": .01, "sales": 1, "leads": 9} for z in ("75001", "75210")}
        writes, s = core.plan(v, v, core.layout(v), data)
        self.assertEqual((s["matched"], s["missing"], s["last_row"], s["total_row"]),
                         (["75001", "75210"], [], 3, 4))
        self.assertFalse([w for w in writes if int("".join(filter(str.isdigit, w["range"]))) > 5])
        self.assertEqual([z for z, _, _ in tracker.lineup_rows(v)], ["75001", "75210"])
        self.assertFalse([w for w in block.city_writes(v, 1, 1) if w["range"] not in ("A3", "A4")])


if __name__ == "__main__":
    unittest.main()
