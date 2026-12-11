"""Leftover strips (stray.py) and dropdown label colors (chip_colors.py)."""
import unittest

from automations.sales_board_fixer import chip_colors as CC
from automations.sales_board_fixer import stray as S

ALL = {s: {"style": "SOLID"} for s in S.SIDES}


def cell(v="", fx="", bg=None, sides=()):
    out = {"userEnteredFormat": {"borders": {s: ALL[s] for s in sides}}}
    if v:
        out["formattedValue"] = v
    if fx:
        out["userEnteredValue"] = {"formulaValue": fx}
    if bg is not None:
        out["userEnteredFormat"]["backgroundColor"] = bg
    return out


def sheet(cells: dict, rows=30, cols=12, hidden_rows=()):
    return {"data": [{"rowData": [{"values": [cells.get((r, c), {}) for c in range(1, cols + 1)]}
                                  for r in range(1, rows + 1)],
                      "rowMetadata": [{"hiddenByUser": r in hidden_rows} for r in range(1, rows + 1)]}]}


def found(cells, **kw):
    return S.check("T", 7, *S.cells_of(sheet(cells, **kw)))


class Stray(unittest.TestCase):
    def test_boxed_column_with_nothing_around(self):
        x, = found({(r, 5): cell(sides=("left", "bottom")) for r in range(10, 20)})
        self.assertEqual(x.where, "E10:E19")
        self.assertNotIn("userEnteredValue", x.request["updateCells"]["fields"])
        self.assertEqual(len(x.extra["was"]), 10)

    def test_pasted_row_of_zeros_goes_with_its_formulas(self):
        x, = found({(12, c): cell("0", "=COUNTIF(A:A,$B12)", sides=S.SIDES) for c in range(4, 10)})
        self.assertIn("userEnteredValue", x.request["updateCells"]["fields"])

    def test_zeros_another_formula_reads_stay(self):
        cells = {(12, c): cell("0", "=1-1", sides=S.SIDES) for c in range(4, 10)}
        cells[(1, 1)] = cell("0", "=SUM(D12:I12)")
        self.assertIsNone(found(cells)[0].request)

    def test_typed_numbers_are_only_reported(self):
        self.assertIsNone(found({(12, c): cell("4", sides=S.SIDES) for c in range(4, 10)})[0].request)

    def test_frame_text_and_short_ends_are_left_alone(self):
        self.assertEqual(found({(r, 5): cell(sides=("right",)) for r in range(2, 25)}), [])
        self.assertEqual(found({(r, 5): cell("Ana", sides=S.SIDES) for r in range(2, 25)}), [])
        self.assertEqual(found({(r, 5): cell(sides=S.SIDES) for r in range(2, 5)}), [])

    def test_a_table_is_not_a_strip_black_included(self):
        cells = {(r, 5): cell(sides=S.SIDES) for r in range(2, 25)}
        cells.update({(r, 6): cell(bg={}) for r in range(2, 25)})     # black = {}
        self.assertEqual(found(cells), [])

    def test_edge_of_a_hidden_table(self):
        cells = {(r, c): cell(bg={"red": 1}) for r in (12, 13, 14) for c in range(3, 10)}
        self.assertEqual(found(cells, hidden_rows=(13, 14)), [])


GOOD, BAD = ((0.9, 0.8, 1.0), 1), ((1.0, 1.0, 1.0), 0)


def board(words):
    return [["", "", "", "", "Field Status"]] + [["", "", "", "", ""]] * 2 + \
        [["", str(i), "Rep %d" % i, "", w] for i, w in enumerate(words)]


RULE = {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": "1st Wk"}]}}


def look(colors, under="plain"):
    return {"looks": {(4 + i, 5): c for i, c in enumerate(colors)},
            "under": {(4 + i, 5): under for i in range(len(colors))}, "want": len(colors)}


class ChipColors(unittest.TestCase):
    def run_check(self, colors, prev=None, got=None):
        v = board(["1st Wk"] * len(colors))
        rules = [[None] * 5] * 3 + [[None] * 4 + [RULE]] * len(colors)
        return CC.check("T", 7, v, rules, got or look(colors),
                        (v, rules, look(prev)) if prev else None)

    def test_odd_one_gets_the_columns_color(self):
        x, = self.run_check([GOOD] * 5 + [BAD])
        self.assertEqual((x.kind, x.where), ("chip_color", "E9"))
        self.assertEqual(x.request["copyPaste"]["source"]["startRowIndex"], 3)

    def test_no_clear_majority_nothing(self):
        self.assertEqual(self.run_check([GOOD] * 3 + [BAD] * 3), [])

    def test_painted_by_a_rule_is_not_compared(self):
        got = look([GOOD] * 5 + [BAD])
        got["under"][(9, 5)] = "grey from a rule"
        self.assertEqual(self.run_check([GOOD] * 5 + [BAD], got=got), [])

    def test_whole_column_changed_since_last_week_is_only_told(self):
        x, = self.run_check([BAD] * 5, prev=[GOOD] * 5)
        self.assertEqual((x.kind, x.fixable), ("chip_color_week", False))
        self.assertEqual(self.run_check([GOOD] * 5, prev=[GOOD] * 5), [])


if __name__ == "__main__":
    unittest.main()
