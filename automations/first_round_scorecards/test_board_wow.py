"""Week over Week tab: one row per recruiter (fakes only, no reads)."""
import datetime as dt
import unittest

from automations.first_round_scorecards import board, names

W1, W2, W3 = dt.date(2026, 11, 23), dt.date(2026, 11, 30), dt.date(2026, 12, 7)
SHOWN = [W1, W2, W3]
DAY = "2026-12-01"
ROWS = [
    # id, office, Date 1st Rd, 1st Round Interviewer, Full Name
    ["1", "office-a", DAY, "Naiara Ruiz", "Pat Doe"],
    ["2", "office-a", DAY, "Naiara Ruiz", "Sam Roe"],
    ["3", "office-b", DAY, "Leny Menji", "Lee Poe"],
    ["4", "office-b", DAY, "Somebody New", "Kim Moe"],
]
ROSTER = ["Naiara Ruiz", "Leny Menji", "Amy Sol"]
OFFICES = [["office-a", "Alex Owner"], ["office-b", "Blake Owner"]]


def tracker():
    return names.Tracker(ROWS, ROSTER, [], OFFICES)


def doc(thread, office="Alex Owner", applicants=(), date=DAY, score=60):
    return {"interviewer": thread, "date": date, "doc": "x", "score": score, "office": office,
            "applicants": list(applicants)}


class ParseTest(unittest.TestCase):
    def test_applicants_from_the_header(self):
        text = ("1st Round AI Audit — Ana, Dec 08 12:31 PM\r\n"
                "Interviewer: Ana (ARS 18) · Office: Alex Owner · Applicants: Pat (Pat Doe, Jr), "
                "Sam Roe\r\nScorecard: 55 / 100\r\n")
        got = board.parse_doc(text)
        self.assertEqual(got["applicants"], ["Pat (Pat Doe, Jr)", "Sam Roe"])
        self.assertEqual((got["score"], got["office"]), (55, "Alex Owner"))

    def test_no_applicants_heard(self):
        text = "Interviewer: Ana () · Applicants: —\nScorecard: 70 / 100\n"
        self.assertEqual(board.parse_doc(text)["applicants"], [])


class CreditTest(unittest.TestCase):
    def who(self, *rows, m=None):
        return [r["recruiter"] for r in board.credit(list(rows), tracker(), m)]

    def test_zoom_call_goes_to_the_tracker_interviewer(self):
        self.assertEqual(self.who(doc("ZOOM 14", applicants=["Pat (Pat Doe)"])), ["Naiara"])

    def test_misheard_name_goes_to_the_tracker_interviewer(self):
        self.assertEqual(self.who(doc("Nayara", applicants=["Sam Roe"])), ["Naiara"])

    def test_tracker_wins_over_the_heard_name(self):
        # the tracker has Leny for this applicant: the call is hers
        self.assertEqual(self.who(doc("Amy", office="Blake Owner", applicants=["Lee Poe"])),
                         ["Leny"])

    def test_thread_on_the_list_kept_when_the_tracker_has_nobody(self):
        self.assertEqual(self.who(doc("Amy", applicants=["Nobody Typed"])), ["Amy"])

    def test_heard_name_one_letter_off_someone_on_that_office(self):
        self.assertEqual(self.who(doc("Nayara", applicants=[])), ["Naiara"])

    def test_same_person_yes_is_used_for_the_heard_name(self):
        self.assertEqual(self.who(doc("Ammie", applicants=[]), m={"Ammie": "Amy"}), ["Amy"])

    def test_not_on_the_list_is_not_matched(self):
        # typed in the tracker, but not on its Interviewers list
        self.assertEqual(self.who(doc("Gabi", office="Blake Owner", applicants=["Kim Moe"])),
                         [None])
        self.assertEqual(self.who(doc("Raf's Zoom", applicants=["Nobody Typed"])), [None])


def credited(name, date, score):
    return {"recruiter": name, "date": date, "score": score}


class LinesTest(unittest.TestCase):
    def rows(self):
        return [credited("Ana", "2026-11-23", 60), credited("Ana", "2026-11-24", 40),
                credited("Ana", "2026-12-01", 70), credited("Ana", "2026-12-08", 65),
                credited("Eva", "2026-11-25", 80), credited("Eva", "2026-12-09", 90),
                credited("Old", "2026-11-23", 99),                 # nothing in the last 2 weeks
                credited(None, "2026-12-08", 20), credited(None, "2026-12-09", 30),
                credited("Ana", "2026-11-10", 10)]                 # before the weeks shown

    def test_week_averages_and_changes(self):
        lines, other, team = board.wow_lines(self.rows(), SHOWN)
        by = {p["name"]: p for p in lines}
        self.assertEqual(by["Ana"]["avgs"], [50, 70, 65])
        self.assertEqual((by["Ana"]["change"], by["Ana"]["since"], by["Ana"]["n"]), (-5, 15, 4))
        self.assertEqual(by["Eva"]["avgs"], [80, None, 90])
        self.assertEqual((by["Eva"]["change"], by["Eva"]["since"]), (10, 10))   # vs her last week
        self.assertEqual((by["Old"]["change"], by["Old"]["since"]), (None, None))
        self.assertEqual(other, {"n": 2})
        # TEAM = every interview that week, matched or not
        self.assertEqual(team, [round((60 + 40 + 80 + 99) / 4), 70, round((65 + 90 + 20 + 30) / 4)])

    def test_order_best_latest_first_inactive_last(self):
        lines, _, _ = board.wow_lines(self.rows(), SHOWN)
        self.assertEqual([p["name"] for p in lines], ["Eva", "Ana", "Old"])

    def test_layout(self):
        grid = board.wow_values(SHOWN, *board.wow_lines(self.rows(), SHOWN))
        self.assertEqual(grid[2], ["Recruiter", "WE 11.29", "WE 12.6", "WE 12.13",
                                   "Change vs her week before", "Change since her first week shown",
                                   "Interviews (all weeks shown)"])
        self.assertNotIn("Office", grid[2])
        self.assertEqual(grid[3], ["Eva", 80, "", 90, "▲ +10", "▲ +10", 2])
        self.assertEqual(grid[4], ["Ana", 50, 70, 65, "▼ -5", "▲ +15", 4])
        self.assertEqual(grid[6], [board.NOT_MATCHED, "", "", "", "", "", 2])
        self.assertEqual(grid[7][0], "TEAM")
        self.assertEqual(grid[7][-1], 4 + 2 + 1 + 2)                # every interview shown
        self.assertIn("NEW ending", grid[8][0])

    def test_no_grey_line_when_everything_matched(self):
        rows = [r for r in self.rows() if r["recruiter"]]
        grid = board.wow_values(SHOWN, *board.wow_lines(rows, SHOWN))
        self.assertNotIn(board.NOT_MATCHED, [line[0] for line in grid])

    def test_weeks_end_with_the_days_week(self):
        self.assertEqual(board.wow_weeks(dt.date(2026, 12, 9), 3), SHOWN)
        self.assertEqual(len(board.wow_weeks(dt.date(2026, 12, 13))), board.WOW_WEEKS)


class FakeSheets:
    """Just enough of the Sheets client to capture write_wow's requests."""

    def __init__(self):
        self.reqs = []

    def spreadsheets(self):
        return self

    def get(self, **_):
        return self._exec({"sheets": [{"properties": {"title": board.WOW_TAB, "sheetId": 7}}]})

    def batchUpdate(self, body, **_):
        self.reqs += body["requests"]
        return self._exec({})

    @staticmethod
    def _exec(value):
        return type("R", (), {"execute": staticmethod(lambda: value)})()


class WriteTest(unittest.TestCase):
    def test_frozen_columns_undone_before_any_merge(self):
        # someone froze columns A-B on the tab; merging the title across them made
        # every write fail ("You can't merge frozen and non-frozen columns")
        rows = LinesTest().rows()
        grid = board.wow_values(SHOWN, *board.wow_lines(rows, SHOWN))
        fake = FakeSheets()
        board.write_wow(grid, "sheet", fake)
        kinds = [next(iter(r)) for r in fake.reqs]
        props = fake.reqs[kinds.index("updateSheetProperties")]["updateSheetProperties"]
        self.assertEqual(props["properties"]["gridProperties"]["frozenColumnCount"], 0)
        self.assertIn("gridProperties.frozenColumnCount", props["fields"])
        self.assertLess(kinds.index("updateSheetProperties"), kinds.index("mergeCells"))

    def test_filter_covers_the_recruiters_only(self):
        rows = LinesTest().rows()
        grid = board.wow_values(SHOWN, *board.wow_lines(rows, SHOWN))
        fake = FakeSheets()
        board.write_wow(grid, "sheet", fake)
        f = next(r["setBasicFilter"] for r in fake.reqs if "setBasicFilter" in r)["filter"]["range"]
        self.assertEqual((f["startRowIndex"], f["endRowIndex"]), (2, 3 + 3))   # header + 3 people


if __name__ == "__main__":
    unittest.main()
