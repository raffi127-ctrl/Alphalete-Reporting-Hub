"""The interviewers' weekly report in Raf's DM (interviewers.py)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.raf_daily_update import interviewers as I
from automations.shared import ars_web_rows as W

MON = dt.date(2026, 12, 21)
SPEC = {s["key"]: s for s in I.SPECS}


def row(who, d1, q="Qualify", ans="", booked="", d2="", showed="", offered="",
        bob="", office="vincent-dodson"):
    return {"office": office, W.WHO: who, W.DATE: d1, W.QUALIFY: q, W.ANSWER: ans,
            W.BOOKED: booked, W.DATE2: d2, W.SHOWED: showed,
            "Offered Position": offered, "BOB": bob}


ROWS = [
    row("Ann", "2026-12-21", ans="Answered", booked="Booked", d2="2026-12-26",
        showed="Showed", offered="Yes", bob="BOB"),
    row("Ann", "2026-12-21", q="Disqualify"),
    row("Ann", "2026-12-26", q="Disqualify - Declined"),            # a Saturday
    row("Bea", "2026-12-22", ans="Not Contacted"),
    row("Cat", "2026-12-18", booked="Booked", d2="2026-12-22", showed="No Show"),
    row("Ann", "2026-12-28"),                                       # next week
]


class Boxes(unittest.TestCase):
    def test_first_round_boxes_go_by_first_round_date_saturday_in_the_total(self):
        b = I.box(SPEC["qualified"], ROWS, MON)
        self.assertEqual([r[0] for r in b], ["Ann", "Bea", "TOTALS"])
        self.assertEqual(len(b[0][1]), 5)
        self.assertEqual(b[0][1][0], {"Q": 1, "Di": 1, "De": 0})
        self.assertEqual(b[0][2], {"Q": 1, "Di": 1, "De": 1})
        self.assertEqual(b[-1][2], {"Q": 2, "Di": 1, "De": 1})

    def test_second_round_boxes_go_by_second_round_date(self):
        b = {r[0]: r for r in I.box(SPEC["showed"], ROWS, MON)}
        self.assertEqual(set(b), {"Ann", "Cat", "TOTALS"})
        self.assertEqual(b["Cat"][1][1]["NS"], 1)
        self.assertEqual(b["Ann"][1][5]["S"], 1)
        o = {r[0]: r for r in I.box(SPEC["offered"], ROWS, MON)}
        self.assertEqual(o["Ann"][2]["YES"], 0)     # the web's total is Mon-Fri

    def test_colors(self):
        qr = SPEC["qualified"]["cols"][3]
        self.assertEqual(I.cell(qr, {"Q": 3, "Di": 2}), ("60%", "ok"))
        self.assertEqual(I.cell(qr, {"Q": 1, "Di": 1}), ("50%", "bad"))
        self.assertEqual(I.cell(qr, {}), ("0%", "zero"))
        ar = SPEC["answered"]["cols"][4]
        self.assertEqual(I.cell(ar, {"A": 8, "Q": 10}), ("80%", "mid"))


class Report(unittest.TestCase):
    def go(self, day, rows=ROWS):
        with tempfile.TemporaryDirectory() as t, \
             mock.patch.object(I.W, "read_web", return_value=rows), \
             mock.patch.object(I.W, "office_names",
                               return_value={"vincent-dodson": "Vincent Dodson"}):
            text, image = I.report("Vincent Dodson", day, Path(t) / "x.png")
            return text, bool(image and image.exists())

    def test_picture_and_note_when_the_day_is_not_typed_in(self):
        self.assertEqual(self.go(MON), ("*Vincent Dodson* \u2014 Interviewers Report", True))
        self.assertIn("no 1st rounds entered for Friday 12/25",
                      self.go(dt.date(2026, 12, 25))[0])
        self.assertNotIn("entered", self.go(dt.date(2026, 12, 26))[0])   # Saturday

    def test_empty_week_is_text(self):
        text, image = self.go(dt.date(2027, 1, 12))
        self.assertIn("no interviews this week", text)
        self.assertFalse(image)

    def test_an_office_the_web_does_not_know_raises(self):
        with self.assertRaises(RuntimeError):
            I.office_rows("Nobody Here", ROWS, {"vincent-dodson": "Vincent Dodson"})


if __name__ == "__main__":
    unittest.main()
