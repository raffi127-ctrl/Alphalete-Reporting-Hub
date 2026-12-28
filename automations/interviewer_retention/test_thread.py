"""The day's names under the nightly DM (Megan 12/4: "I want it posted like this
in the thread"). Pure text: nothing here talks to Slack or a Sheet.

    python -m unittest automations.interviewer_retention.test_thread
"""
import datetime as dt
import unittest

from automations.interviewer_retention import parallel as pl
from automations.interviewer_retention.from_calendar import NOT_MARKED

D = dt.date(2026, 12, 3)
NAMES = {"Victoria Bustillo": "Victoria", "Ludmila Alvarellos": "Ludmila"}
ROWS = [  # the Differences tab's shape: date, name, what, AppStream, typed, int (AppStream), int (typed)
    ["12/3", "Amy Dimas", "Done By blank in AppStream", "(blank)", "Violeta", NOT_MARKED, "Violeta"],
    ["12/3", "Ryan Stallmer", "Not typed in the tracker", "Qualify · - · -", "", NOT_MARKED, ""],
    ["12/3", "Justin Nettles", "Not typed in the tracker", "Qualify · - · -", "", "Mavi", ""],
    ["12/3", "Shiksha Pandey", "Done By blank in AppStream", "(blank)", "Rafaela", NOT_MARKED, "Rafaela"],
    ["12/3", "Shiksha Pandey", "Star Rating", "(blank)", "3 Star", NOT_MARKED, "Rafaela"],
    ["12/3", "Jett Santos", "Qualify", "Qualify", "Disqualify - Declined", "Victoria", "Victoria"],
    ["12/3", "Jett Santos", "Answer Call", "Answered", "(blank)", "Victoria", "Victoria"],
    ["12/3", "Jett Santos", "Booked to 2nd", "Not Booked", "(blank)", "Victoria", "Victoria"],
    ["12/3", "Sandy Bosenge", "Answer Call", "Answered", "(blank)", "Ludmila", "Ludmila"],
    ["12/3", "Sandy Bosenge", "Booked to 2nd", "Booked", "(blank)", "Ludmila", "Ludmila"],
    ["12/3", "Sandy Bosenge", "Date 2nd Rd", "12/4", "(blank)", "Ludmila", "Ludmila"],
    ["12/3", "Sandy Bosenge", "Star Rating", "1 Star", "(blank)", "Ludmila", "Ludmila"],
    ["12/3", "Misty Flowers", "Qualify", "Disqualify", "Disqualify - Declined", "Natalia T", "Natalia T"],
    ["12/3", "Rebecca Hart", "Qualify", "Disqualify", "Disqualify - Declined", "Natalia T", "Natalia T"],
    ["12/3", "Bryce Wittlin", "Interviewer", "Victoria", "Owner", "Victoria", "Owner"],
    ["12/3", "Agus New", "Interviewer", "Agustina Gomez", "Agustina", "Agustina Gomez", "Agustina"],
    ["12/3", "Samuel Abiodun", "Ad Title", "AT&T Retail Associate", "Retail Associate", "Francesca", "Francesca"],
]
N = {"both": 75, "same": 56, "differ": 19, "not_typed": 6, "not_in_appstream": 0}


class DayBreakdown(unittest.TestCase):
    def setUp(self):
        self.text = pl.day_breakdown(ROWS, N, D, NAMES)

    def test_header(self):
        self.assertTrue(self.text.startswith("*Thu 12/3:* 56 of 81 interviews matched. Goal: 100%"))

    def test_sections_in_order_and_numbered(self):
        heads = [ln for ln in self.text.splitlines() if ln.startswith("*_")]
        self.assertEqual(heads, ['*_1. NOT Marked "Done By" in AppStream_*',
                                 "*_2. NO star rating in AppStream (skip a duplicate AppStream won't let you save)_*",
                                 '*_3. Said no IN the interview? Click "Decline" in AppStream '
                                 '("Declined Next Round" = said no when we called back)_*', "*_4. Missing from the tracker_*",
                                 "*_5. Which one is right?_*"])

    def test_names_land_where_they_belong(self):
        t = self.text
        self.assertIn("• Amy Dimas (Violeta)", t)
        self.assertIn("• Ryan Stallmer (who did it?)", t)
        self.assertLess(t.index("Amy Dimas"), t.index("Ryan Stallmer"))       # "who did it?" last
        self.assertIn("• Justin Nettles (Mavi)", t)
        self.assertIn("• Jett Santos (Victoria)", t)
        self.assertIn("• Sandy Bosenge (Ludmila): Answered, booked 12/4, 1 star", t)
        self.assertIn("• Misty Flowers, Rebecca Hart: Disqualified or Declined?", t)
        self.assertIn("• Bryce Wittlin: Victoria or Owner?", t)

    def test_our_side_stays_out(self):
        self.assertNotIn("Agus New", self.text)          # a name not on our list: ours to fix
        self.assertNotIn("Samuel Abiodun", self.text)    # ad wording: Differences tab only
        self.assertEqual(self.text.count("Jett Santos"), 1)   # said-no rows aren't repeated as blanks

    def test_all_match_and_empty_day(self):
        self.assertIn("all 10 interviews matched", pl.day_breakdown(
            [], {"both": 10, "same": 10, "differ": 0, "not_typed": 0, "not_in_appstream": 0}, D, NAMES))
        self.assertEqual(pl.day_breakdown(
            [], {"both": 0, "same": 0, "differ": 0, "not_typed": 0, "not_in_appstream": 0}, D, NAMES), "")


if __name__ == "__main__":
    unittest.main()
