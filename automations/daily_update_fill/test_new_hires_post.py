"""Val's Daily Update post (new_hires_post.py): the words and the order, on made-up rows."""
import datetime as dt
import unittest

from automations.daily_update_fill import new_hires_post as N

WED, THU, FRI = dt.date(2026, 12, 30), dt.date(2026, 12, 31), dt.date(2027, 1, 8)


def row(name, d2, show="Showed", bob="", camp="NDS", second="Sebastian Avellaneda", status="Not Active", orient=None):
    return {"row": 9, "status": status, "campaign": camp, "name": name, "phone": "12145550100", "email": "",
            "date2_s": "%d/%d/%d" % (d2.month, d2.day, d2.year), "date2": d2, "second": second, "show": show,
            "offered": "Y", "bob": bob, "orient_s": "", "orient": orient, "secondary": ""}


class Words(unittest.TestCase):
    def test_day_words(self):
        self.assertEqual(N.day_words(WED, WED), "Today Wednesday")
        self.assertEqual(N.day_words(WED, THU), "Yesterday Wednesday")
        self.assertEqual(N.day_words(dt.date(2027, 1, 2), dt.date(2027, 1, 4)), "Saturday")

    def test_order_is_vals(self):
        rows = [row("No One", WED, show="No Show", bob="", camp="", second="Isabella Upegui"),
                row("Lm One", WED, bob="LM"), row("Vz Bob", WED, bob="BOB", camp="VERIZON"),
                row("Nds Bob", WED, bob="BOB"), row("Blank One", WED, bob=""), row("Dno One", WED, bob="Didn't offer them ")]
        self.assertEqual([r["name"] for r in N.day_rows(rows, WED)],
                         ["Nds Bob", "Vz Bob", "Dno One", "Lm One", "Blank One", "No One"])

    def test_next_week_counts(self):
        mon = dt.date(2027, 1, 4)
        rows = [row("A", WED, bob="BOB", status="Orientation Scheduled", orient=mon),
                row("B", WED, bob="BOB", camp="VERIZON", status="Orientation Scheduled", orient=mon),
                row("C", WED, bob="BOB", camp="VERIZON", status="Orientation Scheduled", orient=mon),
                row("D", WED, bob="BOB", status="Not Active", orient=mon)]
        got_mon, st = N.starts_next_week(rows, THU)
        self.assertEqual(got_mon, mon)
        self.assertEqual(N.starts_lines(got_mon, st), ("Next week 1/4 new starts", ["NDS: 1", "VZ: 2"]))


class Confirmations(unittest.TestCase):
    def test_when(self):
        hol = {dt.date(2027, 1, 1)}
        self.assertTrue(N.confirm_day_due(THU, hol))                 # Friday 1/1 is off
        self.assertFalse(N.confirm_day_due(dt.date(2027, 1, 1), hol))
        self.assertTrue(N.confirm_day_due(FRI, hol))
        self.assertFalse(N.confirm_day_due(dt.date(2027, 1, 7), hol))

    def test_status(self):
        mon = dt.date(2027, 1, 11)
        r = row("Ann One", dt.date(2027, 1, 5), bob="BOB", status="Orientation Scheduled", orient=mon)
        conf = {"cells": ["Ann", "One", "(214) 555-0100"], "selects": ["followUp=Confirmed by Text"]}
        na = {"cells": ["Ann", "One", "(214) 555-0100"], "selects": ["followUp=Left Message"]}
        self.assertEqual(N.confirm_status(r, conf, FRI)[0], N.CONFIRMED)
        self.assertEqual(N.confirm_status(r, na, FRI)[0], N.NA_CLASS)
        self.assertEqual(N.confirm_status(r, None, FRI)[0], N.NOT_ON_CAL)
        today = row("Bo Two", FRI, bob="BOB", status="Orientation Scheduled", orient=mon)
        self.assertEqual(N.confirm_status(today, None, FRI)[0], N.HIRED_TODAY)
        rows = N.mark_confirmations([r], [conf], FRI)
        self.assertEqual(N.confirm_counts(rows), [("NDS", 1, 1)])


if __name__ == "__main__":
    unittest.main()
