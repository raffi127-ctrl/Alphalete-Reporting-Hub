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


class _WS:
    def __init__(self, values, formulas):
        self.v, self.f = values, formulas

    def get_all_values(self, value_render_option=None):
        return self.f if value_render_option == "FORMULA" else self.v


class _Book:
    def __init__(self, ws):
        self.ws = ws

    def worksheet(self, title):
        return self.ws


class Owners(unittest.TestCase):
    def _run(self, state):
        with _patched(), mock.patch.object(R.K, "is_board", lambda v: True):
            return R.owner_step(_Book(_WS(VALUES, FORMULAS)), "Isaiah", "sid", ["WE 11.29"], state)

    def test_first_look_is_only_the_baseline(self):
        state = {}
        self.assertEqual(self._run(state), [])
        self.assertEqual(state["sid|WE 11.29"]["wiped"], 2)

    def test_same_blank_rows_as_yesterday_is_not_flagged(self):
        state = {"sid|WE 11.29": {"wiped": 2, "names": ["Ana", "Bo", "Cy"]}}
        self.assertEqual(self._run(state), [])

    def test_more_blank_rows_than_yesterday_is_flagged_with_who_left(self):
        state = {"sid|WE 11.29": {"wiped": 1, "names": ["Ana", "Bo", "Cy", "Dee"]}}
        found = self._run(state)
        self.assertEqual(found[0]["rows"], [5, 9])
        self.assertEqual(found[0]["gone"], ["Dee"])
        # baseline kept as it was, so tomorrow still flags it
        self.assertEqual(state["sid|WE 11.29"]["wiped"], 1)
        self.assertIn("Isaiah: WE 11.29 rows 5, 9", R.owner_message(found))


class Weeks(unittest.TestCase):
    def test_this_and_last_sunday(self):
        self.assertEqual(R.week_sundays(dt.date(2026, 11, 30)),
                         [dt.date(2026, 12, 6), dt.date(2026, 11, 29)])
        self.assertEqual(R.week_sundays(dt.date(2026, 11, 29)),
                         [dt.date(2026, 11, 29), dt.date(2026, 11, 22)])


if __name__ == "__main__":
    unittest.main()
