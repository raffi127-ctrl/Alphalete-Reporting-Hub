import datetime as dt
import unittest

from automations.fiber_zip_penetration import core as C, tracker as T

H = ["Current Penetration Rate", "Sales Needed for 1.5%", "Current Sales"]


def tab(dates, data_in=()):
    """Raf's layout: row1 dates, row2 headers, SCI, Office, then zips."""
    r1, r2 = ["", ""], ["", ""]
    for d in dates:
        r1 += [d, "", ""]
        r2 += H
    rows = [r1, r2, ["SCI level", ""], ["Office Level", ""],
            ["Addison, TX", "75001"], ["Plano, TX", "75024"]]
    w = len(r1)
    rows = [r + [""] * (w - len(r)) for r in rows]
    for c in data_in:
        rows[4][c] = "0.50%"
    return rows


SCI = {"75001": {"pct": 0.0074, "sales": 8.0, "leads": 1084.0},
       "75024": {"pct": 0.0016, "sales": 4.0, "leads": 2440.0}}
OFF = {"75001": {"pct": 0.005, "sales": 5.0, "leads": 1000.0}}
LINEUP = [("75001", "Addison, TX", 1000.0), ("75024", "Plano, TX", 2000.0),
          ("76118", "Fort Worth, TX", 2037.0)]


class Tr(unittest.TestCase):
    def test_today_group_reused(self):
        v = tab(["11/30/26", "12/01/26"])
        lay = T.layout(v)
        self.assertEqual(T.pick_group(v, lay, dt.date(2026, 12, 1)), (5, False))

    def test_typo_placeholder_taken_after_last_filled(self):
        v = tab(["11/30/26", "12/01/26", "01/02/26"], data_in=(2, 5))
        lay = T.layout(v)
        self.assertEqual(T.pick_group(v, lay, dt.date(2026, 12, 2)), (8, False))

    def test_new_group_after_last(self):
        v = tab(["11/30/26"], data_in=(2,))
        lay = T.layout(v)
        self.assertEqual(T.pick_group(v, lay, dt.date(2026, 12, 1)), (5, True))

    def test_plan(self):
        v = tab(["11/30/26"])
        lay = T.layout(v)
        w, s = T.plan(v, lay, dt.date(2026, 11, 30), SCI, OFF, LINEUP)
        got = {x["range"]: x["values"][0] for x in w}
        self.assertEqual(s["added"], ["76118"])
        self.assertEqual(got["A7"], ["Fort Worth, TX", 76118])
        self.assertEqual(got["C1"], ["11/30/2026"])
        self.assertEqual(got["C5"], ["0.74%", 15.0, 8])
        self.assertEqual(got["C3"], ["%.2f%%" % (1200 / 3524), round(5037 * 0.015, 1), 12])
        self.assertEqual(got["C4"][0], "0.50%")          # office: only 75001 there
        self.assertEqual(got["C7"], ["", 30.6, ""])       # not in Tableau

    def test_lineup_gap_columns(self):
        hdr = ["Zip Code", "Fiber doors", "Current Penetration Rate",
               "Current sales - 1.5% or above sales needed",
               "Sales needed to be 1.5%+ Over 17 weeks", "Total Current Sales"]
        vals = [hdr, ["75001", "1,000", "", "", "=B2*1%/17", ""], ["Total", "1000", "", "", "", ""]]
        lay = C.layout(vals)
        w, _ = C.plan(vals, vals, lay, {"75001": {"pct": 0.01, "sales": 9.0, "leads": 900.0}})
        got = {x["range"]: x["values"][0][0] for x in w}
        self.assertEqual(got["E2"], "=B2*1.5%")           # old /17 formula replaced
        self.assertEqual(got["D2"], "=F2-E2")
        self.assertEqual(got["E3"], "=B3*1.5%")           # Total row too
        r = C.cf_requests(1, lay, 2, [])
        cols = {q["addConditionalFormatRule"]["rule"]["ranges"][0]["startColumnIndex"] for q in r}
        self.assertEqual(cols, {2, 3})                    # gap colored by the row's rate


if __name__ == "__main__":
    unittest.main()
