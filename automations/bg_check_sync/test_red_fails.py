"""A fail in the BG Status column is red on every OBCL tab the sync reads.

Run: python -m unittest automations.bg_check_sync.test_red_fails
No network: the sheet is a fake.
"""
import unittest

from automations.bg_check_sync import parse, red_fails

N = 13  # 0-based column N, where BG Status sits on today's tabs


def _rule(word, *ranges):
    return {"ranges": list(ranges), "booleanRule": {
        "condition": {"type": "TEXT_EQ", "values": [{"userEnteredValue": word}]}}}


def _sheet(title, rules, sheet_id=7, rows=500):
    return {"properties": {"sheetId": sheet_id, "title": title,
                           "gridProperties": {"rowCount": rows}},
            "conditionalFormats": rules}


class MissingWords(unittest.TestCase):
    def test_no_rules_means_both_words_missing(self):
        self.assertEqual(red_fails.missing_words(_sheet("t", []), N),
                         [parse.SCORE_FAIL, parse.FAILED])

    def test_rule_on_the_wrong_column_does_not_count(self):
        # The 12/9 slip: "Score FAIL" ruled on O (OV BG Status), not N.
        sheet = _sheet("t", [_rule("Score FAIL", {"sheetId": 7, "startRowIndex": 0,
                                                  "endRowIndex": 500,
                                                  "startColumnIndex": 14,
                                                  "endColumnIndex": 15})])
        self.assertIn(parse.SCORE_FAIL, red_fails.missing_words(sheet, N))

    def test_rule_covering_only_some_rows_does_not_count(self):
        sheet = _sheet("t", [_rule("Failed", {"sheetId": 7, "startRowIndex": 0,
                                              "endRowIndex": 112,
                                              "startColumnIndex": 13,
                                              "endColumnIndex": 15})])
        self.assertIn(parse.FAILED, red_fails.missing_words(sheet, N))

    def test_whole_column_rules_count(self):
        sheet = _sheet("t", [
            _rule("Score FAIL", {"sheetId": 7, "startRowIndex": 2,
                                 "endRowIndex": 500, "startColumnIndex": 13,
                                 "endColumnIndex": 31}),
            _rule("failed", {"sheetId": 7, "startColumnIndex": 13,
                             "endColumnIndex": 14})])
        self.assertEqual(red_fails.missing_words(sheet, N), [])


class _FakeBook:
    def __init__(self, sheets):
        self.sheets, self.sent = sheets, []

    def fetch_sheet_metadata(self, params=None):
        return {"sheets": self.sheets}

    def batch_update(self, body):
        self.sent.append(body)


class Ensure(unittest.TestCase):
    def setUp(self):
        red_fails._done.clear()

    def test_adds_whole_column_rules_on_the_bg_column_only_where_missing(self):
        book = _FakeBook([
            _sheet("D2D OBCL 12.14", [], sheet_id=1),
            _sheet("D2D OBCL 12.7", [
                _rule("Score FAIL", {"sheetId": 2, "startRowIndex": 0,
                                     "startColumnIndex": 13, "endColumnIndex": 14}),
                _rule("Failed", {"sheetId": 2, "startRowIndex": 0,
                                 "startColumnIndex": 13, "endColumnIndex": 14})],
                sheet_id=2),
            _sheet("Someone else's tab", [], sheet_id=3)])
        added = red_fails.ensure(book, {"D2D OBCL 12.14": 14, "D2D OBCL 12.7": 14},
                                 dry_run=False)
        self.assertEqual(added, [("D2D OBCL 12.14", parse.SCORE_FAIL),
                                 ("D2D OBCL 12.14", parse.FAILED)])
        reqs = book.sent[0]["requests"]
        self.assertEqual(len(reqs), 2)
        rng = reqs[0]["addConditionalFormatRule"]["rule"]["ranges"][0]
        self.assertEqual((rng["sheetId"], rng["startColumnIndex"],
                          rng["endColumnIndex"]), (1, 13, 14))
        self.assertNotIn("endRowIndex", rng)  # keeps covering added rows

    def test_dry_run_writes_nothing(self):
        book = _FakeBook([_sheet("D2D OBCL 12.14", [], sheet_id=1)])
        added = red_fails.ensure(book, {"D2D OBCL 12.14": 14}, dry_run=True)
        self.assertEqual(len(added), 2)
        self.assertEqual(book.sent, [])

    def test_checked_once_per_run(self):
        book = _FakeBook([_sheet("D2D OBCL 12.14", [], sheet_id=1)])
        red_fails.ensure(book, {"D2D OBCL 12.14": 14}, dry_run=False)
        red_fails.ensure(book, {"D2D OBCL 12.14": 14}, dry_run=False)
        self.assertEqual(len(book.sent), 1)

    def test_a_sheets_error_never_stops_the_sync(self):
        class Broken(_FakeBook):
            def fetch_sheet_metadata(self, params=None):
                raise RuntimeError("quota")
        self.assertEqual(red_fails.ensure(Broken([]), {"t": 14}, dry_run=False), [])


if __name__ == "__main__":
    unittest.main()
