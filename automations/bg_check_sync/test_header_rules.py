"""The column headers keep their own colours on a weekly OBCL tab.

Run: python -m unittest automations.bg_check_sync.test_header_rules
"""
import unittest

from automations.bg_check_sync import header_rules as H


def _rule(formula, *ranges, kind="CUSTOM_FORMULA"):
    return {"ranges": [dict(zip(("startRowIndex", "endRowIndex",
                                 "startColumnIndex", "endColumnIndex"), r))
                       for r in ranges],
            "booleanRule": {"condition": {
                "type": kind, "values": [{"userEnteredValue": formula}]},
                "format": {"backgroundColor": {"red": 1}}}}


def _formula(rule):
    return rule["booleanRule"]["condition"]["values"][0]["userEnteredValue"]


class ShiftFormula(unittest.TestCase):
    def test_relative_rows_move_and_strings_do_not(self):
        for before, after in (
                ('=$I1<>""', '=$I3<>""'),
                ('=AND($I1="AT&T",Q1<>TRUE)', '=AND($I3="AT&T",Q3<>TRUE)'),
                ('=AND($I1="A1",U1="RQ")', '=AND($I3="A1",U3="RQ")'),
                ("=AH1:1=TRUE", "=AH3:3=TRUE"),
                ("=A$1=B1", "=A$1=B3"),
                ('=REGEXMATCH(#REF!,"Zach Hogue")', '=REGEXMATCH(#REF!,"Zach Hogue")'),
                ("=LOG10(A1)>1", "=LOG10(A3)>1")):
            self.assertEqual(H.shift_formula(before, 2), after)


class BelowHeader(unittest.TestCase):
    def test_the_rule_that_painted_telemapper(self):
        new = H.below_header(_rule('=$I1<>""', (0, 983, 28, 29)), 2)
        self.assertEqual(new["ranges"][0]["startRowIndex"], 2)
        self.assertEqual(new["ranges"][0]["endRowIndex"], 983)
        self.assertEqual(_formula(new), '=$I3<>""')
        self.assertIsNone(H.below_header(new, 2))      # second run: nothing

    def test_a_header_only_range_is_dropped_from_a_wider_rule(self):
        new = H.below_header(_rule("=A1=TRUE", (0, 71, 0, 12), (1, 2, 13, 30)), 2)
        self.assertEqual(len(new["ranges"]), 1)

    def test_text_rules_keep_their_word(self):
        new = H.below_header(_rule("Failed", (1, 71, 6, 7), (0, 71, 7, 8),
                                   kind="TEXT_EQ"), 2)
        self.assertEqual([r["startRowIndex"] for r in new["ranges"]], [2, 2])
        self.assertEqual(_formula(new), "Failed")

    def test_an_ambiguous_formula_is_left_alone(self):
        self.assertIsNone(H.below_header(
            _rule("=A9=TRUE", (8, 71, 0, 1), (0, 71, 1, 2)), 2))


class _Book:
    def __init__(self, rules, fail=False):
        self.rules, self.fail, self.sent = rules, fail, []

    def fetch_sheet_metadata(self, params=None):
        if self.fail:
            raise RuntimeError("quota")
        return {"sheets": [
            {"properties": {"sheetId": 7, "title": "D2D OBCL 1.4"},
             "conditionalFormats": self.rules},
            {"properties": {"sheetId": 8, "title": "Ads"},
             "conditionalFormats": self.rules}]}

    def values_batch_get(self, ranges):
        return {"valueRanges": [{"values": [
            ["1/4/2027"], ["#", "2ND Round Interviewer", "Name"], ["1", "X"]]}
            for _ in ranges]}

    def batch_update(self, body):
        self.sent.append(body)


class Ensure(unittest.TestCase):
    def setUp(self):
        H._done.clear()

    def test_only_the_asked_tab_once_with_its_index(self):
        book = _Book([_rule("=A3=1", (2, 9, 0, 1)), _rule("=A1=1", (0, 9, 0, 1))])
        self.assertEqual(H.ensure(book, ["D2D OBCL 1.4"], dry_run=False),
                         {"D2D OBCL 1.4": 1})
        H.ensure(book, ["D2D OBCL 1.4"], dry_run=False)
        self.assertEqual(len(book.sent), 1)
        req = book.sent[0]["requests"][0]["updateConditionalFormatRule"]
        self.assertEqual((req["sheetId"], req["index"]), (7, 1))

    def test_dry_run_writes_nothing_and_errors_do_not_stop_the_sync(self):
        book = _Book([_rule("=A1=1", (0, 9, 0, 1))])
        H.ensure(book, ["D2D OBCL 1.4"], dry_run=True)
        self.assertEqual(book.sent, [])
        H._done.clear()
        self.assertEqual(H.ensure(_Book([], fail=True), ["D2D OBCL 1.4"],
                                  dry_run=False), {})


if __name__ == "__main__":
    unittest.main()
