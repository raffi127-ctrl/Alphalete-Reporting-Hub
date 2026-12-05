import unittest

from automations.sales_board_fixer import chip_model as CM

LIST = {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": "1st Wk"}]},
        "strict": True, "showCustomUi": True}
OTHER = {"condition": {"type": "ONE_OF_LIST", "values": [{"userEnteredValue": "Yes"}]}}


def board(names, statuses):
    """Our board's shape: header row 1 'Field Status', sub-header row 3 with
    TOTALS under the names after the reps."""
    v = [["", "", "", "", "Field Status"],
         ["", "", "", "", ""],
         ["", "", "WE 11/30", "Apps", "Int"]]
    for n, s in zip(names, statuses):
        v.append(["", "", n, "1", s])
    v.append(["", "", "TOTALS", "", ""])
    return v


class ChipModelTest(unittest.TestCase):
    def setUp(self):
        self.v = board(["Zyon Wells", "Hayden Wilson", "Amar Ali", "Heather Calisto"],
                       ["1st Wk"] * 4)
        self.rules = [[None] * 5 for _ in range(3)] + [[None] * 4 + [LIST] for _ in range(4)]

    def test_pastes_model_over_every_visible_row(self):
        found = CM.check("Sales Board WE 12.6", 7, self.v, self.rules)
        got = [(x.kind, x.where) for x in found]
        self.assertEqual(got, [("chip_model", "E4"), ("chip_model", "E6"), ("chip_model", "E7")])
        src = found[0].request["copyPaste"]["source"]
        self.assertEqual((src["startRowIndex"], src["startColumnIndex"]), (4, 4))   # E5 = Nathan
        self.assertEqual(found[0].request["copyPaste"]["pasteType"], "PASTE_DATA_VALIDATION")

    def test_hidden_rows_and_other_lists_skipped(self):
        self.rules[6][4] = OTHER
        found = CM.check("t", 7, self.v, self.rules, hidden={4})
        self.assertEqual([x.where for x in found], ["E6"])

    def test_model_gone_is_reported_not_pasted(self):
        v = board(["Zyon Wells", "Amar Ali"], ["1st Wk"] * 2)
        found = CM.check("t", 7, v, self.rules)
        self.assertEqual([x.kind for x in found], ["chip_model_missing"])
        self.assertFalse(found[0].fixable)

    def test_model_hidden_by_filter_is_reported(self):
        found = CM.check("t", 7, self.v, self.rules, hidden={5})
        self.assertEqual([x.kind for x in found], ["chip_model_missing"])

    def test_every_dropdown_column_but_not_checkboxes(self):
        box = {"condition": {"type": "BOOLEAN"}}
        for row in self.rules[3:]:
            row[1], row[3] = OTHER, box
        found = CM.check("t", 7, self.v, self.rules)
        cols = sorted({x.where[0] for x in found})
        self.assertEqual(cols, ["E"])        # D (checkbox) skipped; B is left of the names
        self.rules[3][4] = None
        for row in self.rules[3:]:
            row[3] = OTHER
        found = CM.check("t", 7, self.v, self.rules)
        self.assertEqual(sorted(x.where for x in found), ["D4", "D6", "D7", "E6", "E7"])


if __name__ == "__main__":
    unittest.main()
