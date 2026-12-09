"""New Starts box: carried-over strikethrough off, missing Locations onto the
dropdown (Eve 2026-12-09) -- box_fixes.py; rule copies merged -- cf_merge.py;
what the fixer can't decide goes to Eve once -- run.unsure_lines."""
import unittest

from automations.sales_board_fixer import box_fixes as BF
from automations.sales_board_fixer import cf_merge as CFM
from automations.sales_board_fixer import checks as K
from automations.sales_board_fixer import run as R

W = 10   # C name, D Trainers, E Location, F Team, G Monday/Roll Call, H Tuesday/Roll Call,
         # I Reason Lost, J Leadership Promotions (another section on the same rows)


def sheet():
    rows = [[""] * W for _ in range(20)]
    rows[9][2] = "New Starts/Raf"
    rows[10][2:W] = ["Classroom", "Trainers", "Location", "Team", "Monday", "Tuesday",
                     "Reason Lost ", "Leadership Promotions from this week"]
    rows[11][6:8] = ["Roll Call", "Roll Call"]
    people = {13: ("Saul Perez", "CR", "", ""),          # working: strike comes off
              14: ("Airyana Zabka", "CR", "Terminated", ""),  # terminated: strike stays
              15: ("Raven Smith", "T", "", ""),          # bare T counts
              16: ("Juan Nieves", "CR", "", "quit"),     # Reason Lost counts
              17: ("", "", "", "")}                      # empty row: next new start lands here
    for r, (n, mon, tue, why) in people.items():
        rows[r - 1][2], rows[r - 1][6], rows[r - 1][7], rows[r - 1][8] = n, mon, tue, why
    return rows


def struck(rows, cols=(3, 5, 10)):
    """every box row struck in C, E and J."""
    s = [[False] * W for _ in range(20)]
    for r in range(13, 18):
        for c in cols:
            s[r - 1][c - 1] = True
    return s


class Strikes(unittest.TestCase):
    def test_only_people_still_working_and_empty_rows(self):
        got = [(r, n) for r, n, _c, _w in BF.strike_plan(sheet(), struck(sheet()))]
        self.assertEqual(got, [(13, "Saul Perez"), (17, "")])

    def test_never_reaches_the_leadership_section(self):
        plan = BF.strike_plan(sheet(), struck(sheet()))
        self.assertTrue(all(10 not in cols for _r, _n, cols, _w in plan))
        req = BF.strike_requests(7, plan)[0]["repeatCell"]
        self.assertEqual(req["range"]["endColumnIndex"], 9)
        self.assertEqual(req["fields"], "userEnteredFormat.textFormat.strikethrough")

    def test_only_leadership_struck_is_left_alone(self):
        self.assertEqual(BF.strike_plan(sheet(), struck(sheet(), cols=(10,))), [])


def loc(*opts):
    return {"dataValidation": {"condition": {"type": "ONE_OF_LIST",
                                             "values": [{"userEnteredValue": o} for o in opts]},
                               "strict": False}}


class Locations(unittest.TestCase):
    def cells(self, rows):
        return {(r, 5): loc("Dallas", "Rowlett", "Plano") for r in range(13, 21)}

    def test_new_city_is_added_to_the_same_list(self):
        g = sheet()
        g[12][4], g[13][4] = "Haslet", "dallas"      # case never makes a new option
        adds, eve = BF.location_plan(g, self.cells(g))
        self.assertEqual(eve, [])
        self.assertEqual(adds[0]["new"], ["Haslet"])
        reqs = BF.location_requests(7, adds)
        vals = [v["userEnteredValue"] for v in reqs[0]["setDataValidation"]["rule"]["condition"]["values"]]
        self.assertEqual(vals, ["Dallas", "Rowlett", "Plano", "Haslet"])
        self.assertEqual(reqs[0]["setDataValidation"]["range"]["startRowIndex"], 12)

    def test_look_alike_goes_to_eve_not_the_list(self):
        g = sheet()
        g[12][4] = "Rowlette"
        adds, eve = BF.location_plan(g, self.cells(g))
        self.assertEqual(adds, [])
        self.assertIn("Rowlett", eve[0])


def rule(ranges, formula='=AY4="Late"', red=1):
    return {"ranges": [{"startRowIndex": a, "endRowIndex": b, "startColumnIndex": c,
                        "endColumnIndex": d} for a, b, c, d in ranges],
            "booleanRule": {"condition": {"type": "CUSTOM_FORMULA",
                                          "values": [{"userEnteredValue": formula}]},
                            "format": {"backgroundColor": {"red": red}}}}


class Merge(unittest.TestCase):
    def test_same_anchor_copies_merge_into_the_first(self):
        rules = [rule([(3, 9, 40, 41), (3, 9, 50, 51)]), rule([(3, 9, 40, 41), (20, 30, 60, 61)]),
                 rule([(3, 9, 40, 41), (40, 50, 70, 71)])]
        merged, gone, why = CFM.plan(rules, [[0, 1, 2]])
        self.assertEqual(why, "")
        self.assertEqual(gone, [2, 1])
        self.assertEqual(len(merged[0]["ranges"]), 4)   # the shared AO4:AO9 once

    def test_different_anchor_is_not_merged(self):
        rules = [rule([(3, 9, 40, 41)]), rule([(10, 20, 40, 41)]), rule([(3, 9, 40, 41)])]
        _m, _g, why = CFM.plan(rules, [[0, 1, 2]])
        self.assertIn("distintas", why)

    def test_merge_that_changes_which_color_wins_is_refused(self):
        red, purple = '=AND(AY4="Late",AO4=0)', '=AY4="Late"'
        rules = [rule([(3, 9, 40, 41)], red), rule([(3, 9, 40, 41), (20, 30, 40, 41)], purple, 0),
                 rule([(3, 9, 40, 41), (20, 30, 40, 41)], red), rule([(3, 9, 40, 41)], red)]
        # AO21: purple (1) before red (2) today; merged red would sit at 0 -> red first
        _m, _g, why = CFM.plan(rules, [[0, 2, 3]])
        self.assertIn("qué color gana", why)

    def test_waits_when_other_rule_fixes_run_today(self):
        frag = K.Finding("cf_fragmented", "t", "regla 0,1,2", "x")
        other = K.Finding("cf_dead", "t", "regla 5", "y",
                          request={"deleteConditionalFormatRule": {"sheetId": 1, "index": 5}})
        out = CFM.fix("t", 1, [rule([(3, 9, 40, 41)])] * 3, [frag, other])
        self.assertIn(frag, out)
        self.assertFalse(frag.fixable)


class Unsure(unittest.TestCase):
    def test_only_what_was_not_written_and_not_told_elsewhere(self):
        found = [K.Finding("detail_blank", "SB", "DN95", "Trainer vacío", name="Anushree Natesh"),
                 K.Finding("detail_blank", "SB", "DN96", "x", value="Ana Griffin"),
                 K.Finding("chip_model", "SB", "DQ5", "x"),
                 K.Finding("date_wrong", "SB", "D1", "x")]
        lines = R.unsure_lines({"SB": found})
        self.assertEqual(list(lines.values()), ["SB DN95 (Anushree Natesh): Trainer vacío"])


if __name__ == "__main__":
    unittest.main()
