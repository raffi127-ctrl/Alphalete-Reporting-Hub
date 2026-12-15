"""Offline tests for the Roadtrip Sales Board. No Sheet, no Tableau.

    python -m unittest automations.roadtrip_board.test_run
"""
from __future__ import annotations

import datetime as dt
import json
import unittest
from pathlib import Path

from automations.roadtrip_board import run as R

HERE = Path(__file__).resolve().parent
# rows 1-3 of the real 'Roadtrips WE 12.6' tab, as Eve built it 11/30
TOP = json.loads((HERE / "fixture_top_12_6.json").read_text(encoding="utf-8"))

HDR = ["Owner Name", "Rep", "Product Type (Broken Out)", "Monday", "Tuesday",
       "Wednesday", "Thursday", "Friday", "Saturday", "Sunday", "Product Total"]


def col(letters: str) -> int:
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def crosstab(sales_total_tue="12"):
    return [
        HDR,
        ["Sales Total", "Total", "Total", "40", sales_total_tue, "", "", "", "", "", "52"],
        ["Oren Shezaf", "Total", "Total", "3", "2", "", "", "", "", "", "5"],
        ["Oren Shezaf", "Nathan Munoz", "NEW INTERNET", "1", "", "", "", "", "", "", "1"],
        ["Oren Shezaf", "Nathan Munoz", "WIRELESS", "1", "2", "", "", "", "", "", "3"],
        ["Oren Shezaf", "Somebody Else", "VIDEO", "1", "", "", "", "", "", "", "1"],
        ["Kareem Abdul Sultan", "New Guy", "UPGRADE INTERNET", "", "1", "", "", "", "", "", "1"],
        ["Kareem Abdul Sultan", "New Guy", "NEW INTERNET", "2", "", "", "", "", "", "", "2"],
        ["Aaron Nimako", "Not Ours", "VIDEO", "5", "5", "", "", "", "", "", "10"],
    ]


class Layout(unittest.TestCase):
    def setUp(self):
        self.lay = R.layout(TOP)

    def test_fixed_columns(self):
        self.assertEqual(self.lay["name"], col("C"))
        self.assertEqual(self.lay["team"], col("DS"))
        self.assertEqual(self.lay["status"], col("DQ"))
        self.assertEqual(self.lay["running_apps"], col("D"))
        self.assertEqual(self.lay["sections"]["last"]["Apps"], col("P"))
        self.assertEqual(self.lay["sections"]["prior"]["NL"], col("AF"))

    def test_day_blocks_survive_stray_row1_labels(self):
        # BW1 = '4' sits inside THU, DD1 = 'Sunday' inside SUN
        self.assertEqual(self.lay["days"][3]["INT"], col("BW"))
        self.assertEqual(self.lay["days"][3]["NL"], col("BZ"))
        self.assertEqual(self.lay["days"][6]["INT"], col("DD"))
        self.assertEqual(self.lay["days"][6]["NL"], col("DG"))
        self.assertEqual(self.lay["days"][0]["Apps"], col("AO"))

    def test_day_inputs_never_include_formula_columns(self):
        ins = set(self.lay["day_inputs"])
        for c in ("AO", "AV", "AW", "AZ", "DC"):          # Apps + rate formulas
            self.assertNotIn(col(c), ins)
        for c in ("AP", "AT", "AY", "DM"):                # Int, TK, Roll Call
            self.assertIn(col(c), ins)


class Crosstab(unittest.TestCase):
    def test_per_day_and_totals(self):
        days = R.week_days(crosstab())
        self.assertNotIn("Aaron Nimako", days)
        nm = days["Oren Shezaf"]["Nathan Munoz"]
        self.assertEqual(nm["NL"][:2], [1, 2])
        self.assertEqual(R.totals(days)["Kareem Abdul Sultan"]["New Guy"],
                         {"INT": 2, "INT UP": 1, "DTV": 0, "NL": 0})

    def test_stale_day(self):
        self.assertTrue(R.tracker_has_day(crosstab(), 1))
        self.assertFalse(R.tracker_has_day(crosstab(sales_total_tue=""), 1))
        self.assertFalse(R.tracker_has_day(crosstab(), 2))


class Plan(unittest.TestCase):
    def setUp(self):
        self.lay = R.layout(TOP)
        self.days = R.week_days(crosstab())
        self.reps = [(5, "Nate Muñoz", "Oren Shezaf"), (6, "Lauren Currivan", "Oren Shezaf")]

    def cells(self, writes):
        return {w["range"].split("!")[1]: w["values"][0][0] for w in writes}

    def test_days_through_yesterday_only(self):
        w, _ = R.plan(self.reps, [30], {}, self.lay, "T", days=self.days, through=1)
        c = self.cells(w)
        self.assertEqual(c["AS5"], 1)        # Mon NL
        self.assertEqual(c["BD5"], 2)        # Tue NL
        self.assertEqual(c["AP6"], 0)        # Lauren, no sales
        self.assertNotIn("BO5", c)           # Wed not reached
        self.assertNotIn("AO5", c)           # day Apps is the tab's formula

    def test_letter_is_never_overwritten(self):
        cur = {(5, col("BD")): "X"}
        w, _ = R.plan(self.reps, [30], {}, self.lay, "T", days=self.days, through=1,
                      current=cur)
        c = self.cells(w)
        self.assertNotIn("BD5", c)
        self.assertIn("BA5", c)

    def test_kareem_rep_added_with_rt_status(self):
        w, _ = R.plan(self.reps, [30], {}, self.lay, "T", days=self.days, through=1)
        c = self.cells(w)
        self.assertEqual(c["C30"], "New Guy")
        self.assertEqual(c["DS30"], "Kareem Sultan")
        self.assertEqual(c["DQ30"], "RT")
        self.assertEqual(c["BB30"], 1)       # Tue Int Up

    def test_oren_extra_is_ignored(self):
        w, lines = R.plan(self.reps, [30], {}, self.lay, "T", days=self.days, through=1)
        self.assertNotIn("Somebody Else", self.cells(w).values())
        self.assertTrue(any("Somebody Else" in ln for ln in lines))

    def test_last_week_totals(self):
        wk = R.totals(self.days)
        w, _ = R.plan(self.reps, [], {"last": wk}, self.lay, "T")
        c = self.cells(w)
        self.assertEqual(c["P5"], 4)         # INT 1 + NL 3
        self.assertEqual(c["T5"], 3)
        self.assertNotIn("AB5", c)           # prior not asked


class RaiseOnly(unittest.TestCase):
    def test_never_lowers_a_number(self):
        lay = R.layout(TOP)
        days = R.week_days(crosstab())
        reps = [(5, "Nate Muñoz", "Oren Shezaf")]
        cur = {(5, col("AS")): "4", (5, col("BD")): "1"}   # Mon NL 4 > 1; Tue NL 1 < 2
        w, _ = R.plan(reps, [], {}, lay, "T", days=days, through=1, current=cur)
        c = {x["range"].split("!")[1]: x["values"][0][0] for x in w}
        self.assertNotIn("AS5", c)
        self.assertEqual(c["BD5"], 2)


class ParentLine(unittest.TestCase):
    def test_added_once(self):
        t = "*:wolf: Alphalete Production 12/01/2026*\n\n:bar_chart: Daily Production"
        new = R.with_parent_line(t)
        self.assertTrue(new.endswith(":red_car: Roadtrips Sales Board"))
        self.assertIsNone(R.with_parent_line(new))


class Dates(unittest.TestCase):
    def test_names(self):
        we = dt.date(2026, 12, 13)
        self.assertEqual(R.tab_name(we), "Roadtrips WE 12.13")
        self.assertEqual(R.week_header(we), "WE 12/7 - 12/13")
        self.assertEqual(R.week_header(dt.date(2026, 12, 6)), "WE 11/30 - 12/6")
        self.assertEqual(R.tab_we("Roadtrips WE 12.6", 2026), dt.date(2026, 12, 6))
        self.assertIsNone(R.tab_we("Sales Board WE 12.6", 2026))

    def test_monday_fills_last_sunday(self):
        day = dt.date(2026, 12, 7) - dt.timedelta(days=1)
        self.assertEqual(R.week_ending(day), dt.date(2026, 12, 6))
        self.assertEqual(day.weekday(), 6)

    def test_formula_free_runs(self):
        cells = [["=x"], [""], ["3"], ["=y"], ["X"]]
        self.assertEqual(R._formula_free(cells, 4, 1, range(4, 9)), [(5, 6), (8, 8)])


class MondayReset(unittest.TestCase):
    def setUp(self):
        self.lay = R.layout(TOP)
        # two rep rows, every column A..EZ: running D=7, E=3, I(TK)=120;
        # last P=4, U(TK)=90
        row = [""] * 160
        row[col("D") - 1], row[col("E") - 1], row[col("I") - 1] = 7, 3, 120
        row[col("P") - 1], row[col("U") - 1] = 4, 90
        self.vals = [list(row), list(row)]

    def cells(self, writes):
        return {w["range"].split("!")[1]: w["values"] for w in writes}

    def test_running_to_last_to_prior(self):
        w, _ = R.reset_plan(self.lay, "T", self.vals, 5, dt.date(2026, 12, 13))
        c = self.cells(w)
        self.assertEqual(c["P4:P5"], [[7], [7]])        # Total Apps -> Apps
        self.assertEqual(c["Q4:Q5"], [[3], [3]])        # INT
        self.assertEqual(c["U4:U5"], [[120], [120]])    # TK
        self.assertEqual(c["AB4:AB5"], [[4], [4]])      # old last -> prior
        self.assertEqual(c["AG4:AG5"], [[90], [90]])    # old last TK -> prior
        self.assertEqual(c["C3"], [["WE 12/7 - 12/13"]])
        self.assertEqual(c["AO2"], [[7]])
        self.assertEqual(c["DC2"], [[13]])

    def test_header_week(self):
        self.assertEqual(R.header_week(TOP, self.lay, 2026), dt.date(2026, 12, 6))

    def test_no_reset_after_the_last_week(self):
        # Monday 12/21 reports Sunday 12/20; the week after starts 12/21 > LAST_DAY
        nxt = R.week_ending(dt.date(2026, 12, 20)) + dt.timedelta(days=7)
        self.assertGreater(nxt - dt.timedelta(days=6), R.LAST_DAY)


class KnockNames(unittest.TestCase):
    def test_guest_pass_tags(self):
        self.assertEqual(R._strip_tags("Isaiah Dyson GP"), "Isaiah Dyson")
        self.assertEqual(R._strip_tags("Logan Sibble Road Trip"), "Logan Sibble")
        self.assertEqual(R._strip_tags("Jean Bueno RT"), "Jean Bueno")
        self.assertEqual(R._strip_tags("Joe RT"), "Joe RT")       # never past 2 words
        self.assertEqual(R._strip_tags("Eddie Cotton"), "Eddie Cotton")


class Stop(unittest.TestCase):
    def test_ends_after_the_20th(self):
        self.assertEqual(R.main(["--today", "2026-12-22"]), 0)


if __name__ == "__main__":
    unittest.main()


class ResetClearsDayInputs(unittest.TestCase):
    """12/14: reset moved the totals + header but left last week's day numbers,
    because the ranges went to gspread's `params` slot instead of the body."""

    def test_clear_sends_ranges_in_body(self):
        import inspect
        src = inspect.getsource(R.reset_week)
        self.assertIn('values_batch_clear(body={"ranges": ranges})', src)
        self.assertNotIn("values_batch_clear(ranges)", src)
