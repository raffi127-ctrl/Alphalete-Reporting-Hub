"""The board loader must reach TOTALS however long the roster gets.

12/17: 'Sales Board WE 12.13' had 135 reps + spare rows, TOTALS on row 145,
and the loader only read rows 1-140 -- "couldn't bound the roster block"
and Reps Gross Paycheck failed.

    python -m unittest automations.reps_gross_paycheck.test_sales_board_rows
"""
import datetime as dt
import re
import unittest
from unittest import mock

from automations.reps_gross_paycheck import sales_board as SB

SUNDAY = dt.date(2026, 12, 13)


def _grid(n_reps, spare=6):
    rows = [["", "", ""], [], [" ", "#", "WE 12/7 - 12/13"]]
    rows += [["", str(i), "Firstname%d Lastname%d" % (i, i)]
             for i in range(1, n_reps + 1)]
    rows += [["", str(n_reps + j), ""] for j in range(1, spare + 1)]
    rows += [["", "", "TOTALS"], ["", "", "ATT TOTALS"], [], ["", "", "Leaders"],
             ["", "", "Someone Leader"]]
    return rows


class FakeBook:
    def __init__(self, grid):
        self.grid, self.asked = grid, []

    def values_batch_get(self, ranges):
        self.asked += ranges
        out = []
        for r in ranges:
            last = int(re.search(r"(\d+)$", r).group(1))
            out.append({"values": self.grid[:last]})
        return {"valueRanges": out}


class ReachesTotals(unittest.TestCase):
    def _load(self, grid):
        book = FakeBook(grid)
        with mock.patch.object(SB, "week_tabs",
                               lambda sp, year=2026: [(SUNDAY, "Sales Board WE 12.13")]):
            return SB.load(book), book

    def test_12_13_totals_on_row_145_is_found(self):
        grid = _grid(135)
        col_c = [r[2] if len(r) > 2 else "" for r in grid]
        self.assertEqual(col_c.index("TOTALS") + 1, 145)
        reps, _ = self._load(grid)
        self.assertEqual(len(reps), 135)          # every rep, no leaders

    def test_leaders_below_totals_never_read_as_reps(self):
        reps, _ = self._load(_grid(20))
        self.assertFalse(any("Leader" in r.raw for r in reps.values()))

    def test_no_totals_at_all_still_refuses(self):
        grid = [r for r in _grid(10) if not (len(r) > 2 and "TOTALS" in r[2])]
        with self.assertRaises(RuntimeError):
            self._load(grid)


if __name__ == "__main__":
    unittest.main()
