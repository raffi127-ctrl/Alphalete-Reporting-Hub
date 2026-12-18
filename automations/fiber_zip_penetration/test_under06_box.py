"""The under-0.6% box must land under Raf's table, find itself again, keep every
zip on the record, and never be read back as zip rows by the 4am fill.

    python -m unittest automations.fiber_zip_penetration.test_under06_box -v
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.fiber_zip_penetration import block, core, tracker, under06
from automations.fiber_zip_penetration import under06_box as B
from automations.fiber_zip_penetration.test_under06 import SHEET

TABLE = [["", "", "", ""],
         ["City, State", "Zip Code", "Fiber doors", "Current Penetration Rate"],
         ["Addison, TX", "75001", "100", "0.10%"],
         ["Dallas, TX", "75210", "100", "0.20%"],
         ["-", "Total", "200", "0.15%"]]


def week(sheet=SHEET):
    return under06.week(sheet, B.MAX_DAYS, record=True)


def text(g):
    """What the box reads like on the tab."""
    out = []
    for row in g:
        out.append([])
        for c in row:
            v = c.get("userEnteredValue", {})
            n = v.get("numberValue")
            pct = "%" in c["userEnteredFormat"].get("numberFormat", {}).get("pattern", "")
            out[-1].append(v.get("stringValue", "") if n is None else
                           "%.2f%%" % (n * 100) if pct else str(n))
    return out


def with_box():
    v = [list(r) for r in TABLE]
    v += [[""] * 4 for _ in range(B.place(v)[0]["row"] - len(v))]
    return v + text(B.grid(week()))


class Box(unittest.TestCase):

    def test_reads_like_the_picture_newest_day_first(self):
        self.assertEqual(text(B.grid(week())), [
            ["City, State", "Zip Code", "Mon 12/14", "Sun 12/13"],
            ["", "", "", ""],
            [B.LABEL, "", "2", "3"],
            ["C, TX", "75003", "0.00%", "0.00%"],
            ["A, TX", "75001", "0.65%", "0.64%"],
            ["B, TX", "75002", "0.66%", "0.65%"]])

    def test_a_zip_close_on_an_old_day_stays_on_the_record(self):
        v = [list(r) for r in SHEET]
        v[9][5] = "0.68%"          # 75005: close on Sunday, 1.20% today
        self.assertIn("75005", [z for _, z, _ in week(v)["rows"]])
        self.assertNotIn("75005", [z for _, z, _ in under06.week(v)["rows"]])

    def test_goes_under_total_then_finds_itself(self):
        self.assertEqual(B.place(TABLE)[0],
                         {"row": 7, "col": 0, "new": True, "rows": 0, "width": 0})
        self.assertEqual(B.place(with_box())[0],
                         {"row": 7, "col": 0, "new": False, "rows": 6, "width": 4})

    def test_the_box_with_the_old_limit_on_its_label_is_updated_not_doubled(self):
        v = with_box()
        v[9][0] = "Amount of Zip Codes under 0.6%"      # until 2026-12-18
        self.assertEqual(B.place(v)[0],
                         {"row": 7, "col": 0, "new": False, "rows": 6, "width": 4})

    def test_never_over_somebody_elses_cells(self):
        v = [list(r) for r in TABLE] + [[""] * 4 for _ in range(6)]
        v[8][2] = "note"
        self.assertEqual(B.blocked(v, B.place(v)[0], 6, 4), ["C9"])

    def test_its_own_cells_are_fine_but_notes_around_it_are_not(self):
        v = with_box()
        self.assertEqual(B.blocked(v, B.place(v)[0], 8, 5), [])
        v[9] = v[9] + ["beside"]
        v.append(["", "", "under", ""])
        self.assertEqual(B.blocked(v, B.place(v)[0], 8, 5), ["E10", "C14"])

    def test_columns_inserted_through_the_box_1218(self):
        # Raf's new columns left blank ones between two of its days.
        v = [r[:3] + ["", ""] + r[3:] for r in with_box()]
        spot = B.place(v)[0]
        self.assertEqual((spot["new"], spot["rows"], spot["width"]), (False, 6, 6))
        self.assertEqual(B.blocked(v, spot, 6, 4), [])
        v[10][3] = "note"          # typed in the gap: never wiped
        self.assertEqual(B.blocked(v, spot, 6, 4), ["D11"])

    def test_a_new_week_made_by_hand_without_the_box_gets_all_the_history(self):
        tabs = {"Line up WE 12.13": with_box(), "Line up WE 12.20": [list(r) for r in TABLE]}
        self.assertEqual(core.target_tabs(list(tabs), dt.date(2026, 12, 14)), ["Line up WE 12.20"])
        self.assertTrue(B.place(tabs["Line up WE 12.20"])[0]["new"])
        self.assertEqual(len(week()["days"]), 2)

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
