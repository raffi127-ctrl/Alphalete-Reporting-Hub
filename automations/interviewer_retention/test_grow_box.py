"""A week with more interviewers than its box has rows (12/4: 16 vs 15) grows
the box into the empty rows under it, and refuses when there's no room.
Pure: nothing here talks to a Sheet.

    python -m unittest automations.interviewer_retention.test_grow_box
"""
import datetime as dt
import unittest

from automations.interviewer_retention import check as ck
from automations.interviewer_retention import write as wr

ANCHOR = dt.date(2026, 12, 6)
SERIAL = (ANCHOR - ck.EPOCH).days


def _grid(below=None):
    """3 blocks at columns 0, 3, 6; label row 2, header row 3, slots on rows 4-5."""
    g = [["QUALIFIED RETENTION", "", "", "ANSWERED / BOOKED RETENTION", "", "", "2ND RD SHOWED RETENTION", "", ""],
         ["Interviewer", "", "", "Interviewer", "", "", "Interviewer", "", ""],
         [SERIAL, "", "", SERIAL, "", "", SERIAL, "", ""],
         ["Interviewer", "Q", "Di", "Interviewer", "A", "B", "Interviewer", "S", "NS"],
         ["Ana", 1, 0, "Ana", 1, 1, "Ana", 1, 0],
         ["Bea", 2, 1, "Bea", 1, 0, "Bea", 0, 1],
         [""] * 9, [""] * 9, [""] * 9]
    if below is not None:
        g[below][0] = "something"
    return g


def _people(n):
    return [{"interviewer": f"P{i}"} for i in range(n)]


class GrowBox(unittest.TestCase):
    def test_short_blocks_get_the_last_row_copied_under_them(self):
        g = _grid()
        reqs = wr.plan_grow_box(g, g, 7, ANCHOR, {"qualified": _people(3), "answered": _people(3),
                                                  "second": _people(2)})
        self.assertEqual(len(reqs), 2)                       # the 2nd-round block has room for its 2
        src, dst = reqs[0]["copyPaste"]["source"], reqs[0]["copyPaste"]["destination"]
        self.assertEqual((src["startRowIndex"], src["endRowIndex"]), (5, 6))
        self.assertEqual((dst["startRowIndex"], dst["endRowIndex"]), (6, 7))
        self.assertEqual((dst["startColumnIndex"], dst["endColumnIndex"]), (0, 3))

    def test_no_room_adds_nothing(self):
        g = _grid(below=7)                                   # the gap row under the new one is taken
        reqs = wr.plan_grow_box(g, g, 7, ANCHOR, {"qualified": _people(3), "answered": _people(2),
                                                  "second": _people(2)})
        self.assertEqual(reqs, [])

    def test_enough_rows_adds_nothing(self):
        g = _grid()
        self.assertEqual(wr.plan_grow_box(g, g, 7, ANCHOR, {b: _people(2) for b in ck.BLOCKS}), [])


class AddBox(unittest.TestCase):
    """The first run after 12/28: the last box is 12/13's, and it had grown."""
    def test_weeks_with_no_box_and_a_grown_box(self):
        g = _grid()
        g[6:6] = [["P", 1, 1] * 3 for _ in range(4)]         # last box now fills rows 4-9
        reqs, new = wr.plan_add_box(g, g, 7, ANCHOR + dt.timedelta(days=28))
        last = max(i for i, r in enumerate(g) if any(r))
        self.assertGreater(new, last + 1)                    # a blank row between, nothing overlapped
        self.assertEqual(reqs[0]["copyPaste"]["source"]["startRowIndex"], 2)

    def test_no_earlier_box_refuses(self):
        with self.assertRaises(LookupError):
            wr.plan_add_box(_grid(), _grid(), 7, ANCHOR)


if __name__ == "__main__":
    unittest.main()
