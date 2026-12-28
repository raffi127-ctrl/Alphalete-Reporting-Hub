"""Camila's tracker rows -> the ARS shape the comparison reads. No network.

    python -m unittest automations.interviewer_retention.test_tracker
"""
import datetime as dt
import unittest

from automations.interviewer_retention import check as ck
from automations.interviewer_retention import diffs as df
from automations.interviewer_retention import tracker as tr

HEAD = ["id", "office", "Date 1st Rd", "1st Round Interviewer", "Full Name", "Qualify", "Reasons", "Answer Call",
        "Booked to 2nd Rd", "Date 2nd Rd", "Showed Up to 2nd Round", "Offered Position", "BOB", "Ad Title",
        "Star Rating", "updated", "updated_by"]
D = dt.date(2026, 12, 21)
NAMES = {"valentina rusconi": "Valentina R", "maria victoria ferrero": "Mavi",
         "francesca oderda subrini": "Francesca"}


def row(office="rafael-hidalgo", who="Valentina Rusconi", name="Amy Test", d2="2026-12-22", show="Canceled", star="3 stars"):
    return ["x", office, "2026-12-21", who, name, "Qualify", "", "Answered", "Booked", d2, show, "", "", "Ad", star, 1, ""]


def tabs(*rows):
    return {"Interviews": [HEAD, *rows],
            "Offices": [["id", "name"], ["rafael-hidalgo", "Rafael Hidalgo"], ["raf-3", "Raf Hidalgo 3rd Funnel"]],
            "NameMatches": [["office", "name as loaded", "full name", "at", "by"],
                            ["rafael-hidalgo", "Mavi", "Mavi Ferrero"],
                            ["rafael-hidalgo", "Camilo", "Camilo Ovalle"]]}


class Tracker(unittest.TestCase):
    def test_reads_like_an_ars_tab(self):
        g = tr.convert(tabs(row()), "Rafael Hidalgo", NAMES)
        rec = df.typed_rows(g, D, D)[("amy test", D)]
        self.assertEqual((rec["interviewer"], rec["date2"], rec["show2"], rec["rating"]),
                         ("Valentina R", dt.date(2026, 12, 22), "Cancelled", "3 Star"))
        self.assertEqual(ck.interviews(g)[0].date1, D)

    def test_names(self):
        g = tr.convert(tabs(row(who="Mavi Ferrero", name="A"), row(who="Camilo Ovalle", name="B")),
                       "Rafael Hidalgo", NAMES)
        self.assertEqual([r[1] for r in g[1:]], ["Mavi", "Camilo Ovalle"])   # not on our map: full name stays

    def test_one_letter_off_is_the_same_person_but_a_namesake_is_not(self):
        g = tr.convert(tabs(row(who="Francesa Oderda Subrini"), row(who="Valentina Rossi", name="B")),
                       "Rafael Hidalgo", NAMES)
        self.assertEqual([r[1] for r in g[1:]], ["Francesca", "Valentina Rossi"])

    def test_other_offices_and_empty_rows_left_out(self):
        g = tr.convert(tabs(row(office="raf-3"), row(name="")), "Rafael Hidalgo", NAMES)
        self.assertEqual(len(g), 1)

    def test_a_renamed_column_or_office_fails_loudly(self):
        t = tabs(row())
        t["Interviews"][0] = [h.replace("Qualify", "Result") for h in HEAD]
        with self.assertRaises(RuntimeError):
            tr.convert(t, "Rafael Hidalgo", NAMES)
        with self.assertRaises(RuntimeError):
            tr.convert(tabs(row()), "Nobody Here", NAMES)


if __name__ == "__main__":
    unittest.main()
