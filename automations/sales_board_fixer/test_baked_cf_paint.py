"""Raf 2026-11-30: X's that stay red -- the '0' red baked into the cell as its own fill."""
import json
import unittest

from automations.sales_board_fixer import checks as K
from automations.sales_board_fixer.test_format_extras import board

ZERO_RED = {"red": 0.8784314, "green": 0.4, "blue": 0.4}
RED = json.dumps(ZERO_RED, sort_keys=True)
HILITE = json.dumps({"red": 1, "green": 1, "blue": 0}, sort_keys=True)
HEAD = [[], [], []]


def zero_rule():
    return [{"ranges": [{"startRowIndex": 3, "endRowIndex": 20,
                         "startColumnIndex": 3, "endColumnIndex": 4}],
             "booleanRule": {"condition": {"type": "NUMBER_EQ",
                                           "values": [{"userEnteredValue": "0"}]},
                             "format": {"backgroundColor": ZERO_RED}}}]


def grid(paint_row=None, paint=RED, n=8):
    rows = [[None, None, None, ""] for _ in range(n)]
    if paint_row is not None:
        rows[paint_row][3] = paint
    return HEAD + rows


class BakedPaint(unittest.TestCase):
    def test_rule_color_baked_in_comes_off(self):
        found = K.check_baked_cf_paint("B", 7, board(), zero_rule(), grid(2))
        self.assertEqual([x.where for x in found], ["D6"])
        req = found[0].request["updateCells"]
        self.assertEqual(req["rows"][0]["values"][0]["userEnteredFormat"], {})
        self.assertEqual(req["fields"], "userEnteredFormat.backgroundColor")

    def test_someone_elses_highlight_stays(self):
        self.assertEqual(K.check_baked_cf_paint("B", 7, board(), zero_rule(), grid(2, HILITE)), [])

    def test_outside_the_rule_stays(self):
        self.assertEqual(K.check_baked_cf_paint("B", 7, board(), [], grid(2)), [])

    def test_a_painted_column_is_design(self):
        g = HEAD + [[None, None, None, RED] for _ in range(8)]
        self.assertEqual(K.check_baked_cf_paint("B", 7, board(), zero_rule(), g), [])


class DailyMessage(unittest.TestCase):
    """Eve 2026-11-30: every day it works she hears it, and a miss says so loud."""

    def finding(self, where, name):
        return K.Finding("baked_cf_paint", "B", where, "", name=name)

    def test_nothing_painted_is_silent(self):
        from automations.sales_board_fixer import run as R
        self.assertEqual(R.red_x_message("B", [], []), "")

    def test_cleared_and_checked(self):
        from automations.sales_board_fixer import run as R
        msg = R.red_x_message("B", [self.finding("AZ16", "Willie Henderson")], [])
        self.assertIn("1 celda de Apps estaba", msg)
        self.assertIn("Willie Henderson", msg)
        self.assertIn("ninguna roja", msg)
        self.assertIn("NO se tocó", msg)

    def test_a_miss_is_loud(self):
        from automations.sales_board_fixer import run as R
        msg = R.red_x_message("B", [], [self.finding("BK17", "Travis Smith")])
        self.assertIn("NO FUNCIONÓ", msg)
        self.assertIn("BK17", msg)


if __name__ == "__main__":
    unittest.main()
