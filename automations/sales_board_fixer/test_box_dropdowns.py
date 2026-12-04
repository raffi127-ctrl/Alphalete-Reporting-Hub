"""Box dropdowns follow the roster's (Eve 2026-12-04)."""
import unittest

from automations.sales_board_fixer import box_dropdowns as BX


def sheet():
    w = 8
    rows = [[""] * w for _ in range(30)]
    rows[0][5], rows[0][6] = "Team", "Campaign"
    for r, (t, c) in {12: ("New Starts/Raf", ""), 20: ("New Starts - El Paso", "")}.items():
        rows[r - 1][2] = t
    for h in (13, 21):
        rows[h - 1][2:8] = ["Classroom", "Trainers", "Location", "Team", "Campaign", "Monday"]
        rows[h][7] = "Roll Call"
    rows[14][2] = "Zyon Wells"
    rows[22][2] = "Hilario Pena"
    return rows


class Boxes(unittest.TestCase):
    def test_each_box_ends_before_the_next_title(self):
        self.assertEqual(BX.boxes(sheet()), [(13, 15, 19), (21, 23, 30)])

    def test_only_headers_the_roster_also_has(self):
        self.assertEqual(BX.pairs(sheet(), 13), [("Team", 6, 6), ("Campaign", 7, 7)])

    def test_copy_is_a_paste_never_a_written_rule(self):
        reqs = BX.requests(9, [{"src_row": 5, "src_col": 6, "box_col": 6, "rows": (15, 19)}])
        self.assertEqual(reqs[0]["copyPaste"]["pasteType"], "PASTE_DATA_VALIDATION")
        self.assertNotIn("setDataValidation", str(reqs))


if __name__ == "__main__":
    unittest.main()
