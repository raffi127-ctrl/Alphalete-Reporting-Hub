"""Rules of the wiped-rows watch (wiped_rows.py). Run:
python -m unittest automations.alphalete_sales_board.test_wiped_rows"""
import datetime as dt
import types
import unittest
from unittest import mock

from automations.alphalete_sales_board import wiped_rows as R

# rows 1-3 header, 4-9 the rep block (TOTALS on 10); col B '#', col C name,
# D/E rep formulas, F a typed day cell
VALUES = [["", "", "hdr"], ["", "", ""], ["", "#", "WE"],
          ["", "1", "Ana", "3", "1", "2"],
          ["", "2", "", "", "", ""],            # wiped: name + formulas gone
          ["", "3", "Bo", "0", "0", ""],
          ["", "4", "", "0", "0", ""],          # spare row: formulas kept
          ["", "5", "Cy", "1", "1", "X"],
          ["", "6", "", "", "", "4"],           # no name, no formulas, a typed 4
          ["", "", "TOTALS", "4", "2", ""]]
FORMULAS = [r[:] for r in VALUES]
for _r in (4, 6, 7, 8):
    FORMULAS[_r - 1][3] = "=SUM(F%d)" % _r
    FORMULAS[_r - 1][4] = "=D%d" % _r


def _patched():
    lay = types.SimpleNamespace(name_col=3)
    return mock.patch.multiple(R.K, block_rows=lambda v: (4, 9), layout=lambda v: lay)


class Wiped(unittest.TestCase):
    def test_flags_rows_without_name_and_formulas_not_spare_rows(self):
        with _patched():
            self.assertEqual(R.wiped_rows(VALUES, FORMULAS), [5, 9])

    def test_reads_names(self):
        with _patched():
            self.assertEqual(R.rep_names(VALUES), ["Ana", "Bo", "Cy"])

    def test_no_formula_pattern_no_flags(self):
        plain = [r[:] for r in VALUES]
        with _patched():
            self.assertEqual(R.wiped_rows(VALUES, plain), [])

    def test_formula_cols_needs_most_named_rows(self):
        self.assertEqual(R.formula_cols(FORMULAS, [4, 6, 8], 6), [4, 5])
        self.assertEqual(R.formula_cols(FORMULAS, [], 6), [])


class Names(unittest.TestCase):
    def test_gone_since_ignores_spacing_and_case(self):
        self.assertEqual(R.gone_since(["Ana", "Gabriel  (Gabe) Caldwell", "Bo"],
                                      ["ana", "Gabriel (Gabe) Caldwell"]), ["Bo"])

    def test_message_lists_rows_and_reps(self):
        text = R.message({"Sales Board WE 11.22": {"rows": [8, 11], "gone": ["Basil Elhassan"]}})
        self.assertIn("Sales Board WE 11.22: rows 8, 11", text)
        self.assertIn("Basil Elhassan", text)


class Weeks(unittest.TestCase):
    def test_this_and_last_sunday(self):
        self.assertEqual(R.week_sundays(dt.date(2026, 11, 30)),
                         [dt.date(2026, 12, 6), dt.date(2026, 11, 29)])
        self.assertEqual(R.week_sundays(dt.date(2026, 11, 29)),
                         [dt.date(2026, 11, 29), dt.date(2026, 11, 22)])


if __name__ == "__main__":
    unittest.main()
