"""Rafael's one row = AT&T heads + the Spectrum reps not already in AT&T."""
import datetime as dt
import unittest

from automations.org_active_headcount import daily as d, spectrum_heads as sh
from automations.org_active_headcount.test_app_avg import _hc

D = lambda day, m=9: dt.date(2026, m, day)
quiet = lambda *_: None


def board(days=("", "", ""), lastw="50"):
    g = _hc()
    for i, v in enumerate(days):
        g[13][2 + 2 * i] = v
    g[13][17] = lastw
    g[0] = g[0] + [""] * 20
    return g


def sales_board(rows):
    """Sales Board tab: '#'/name header row, Campaign column, an Apps column a day."""
    up = ["MON", "TUES", "WED", "THU", "FRI", "SAT", "SUN"]
    g = [["", "", "", "Campaign"] + up, ["", "#", "", ""] + ["Apps"] * 7]
    g += [["", str(i), n, c] + list(x) + [""] * (7 - len(x)) for i, (n, c, x) in enumerate(rows, 1)]
    return g + [["", "", "TOTALS", ""] + [""] * 7]


class Count(unittest.TestCase):
    h = sh.from_boards({D(27): sales_board([
        ("Ann (Wk 2)", "Spectrum", ["2", "1"]), ("Bob", "Spectrum", ["1"]),
        ("Cy (1st Wk)", "Spectrum", ["X", "0", "3"]), ("Zero", "Spectrum", ["0"]),
        ("Bob", "ATT", ["0", "4"]), ("Dee", "ATT", ["1"])])})

    def test_week_to_date_distinct_and_nobody_twice(self):
        self.assertEqual([self.h.on(D(x)) for x in (21, 22, 23)], [2, 1, 2])


class ClosedAvgs(unittest.TestCase):
    def test_late_spectrum_apps_move_last_weeks_average(self):
        g = _hc()
        g[16] = ["WE 9.20", "", "30", "2.0"] + ["", ""] * 6
        ac = [["FIBER", "", "WE 09.27", "WE 09.20"], ["1", "Rafael Hidalgo", "225", "400"],
              ["TOTALS", "", "225", "400"], ["WE 9.20", "", "90"]]
        ups = dict(sh.plan_closed_avgs(g, ac, quiet))
        self.assertEqual(ups, {"F8": 8.0, "F10": 8.0, "D17": 3.0})


class Cell(unittest.TestCase):
    h = sh.Heads([("a", D(21)), ("b", D(21)), ("c", D(22)), ("q", D(20))])

    def plan(self, g, day, att, notes=None, heads="h"):
        out = {}
        real = d.pick_tracker
        d.pick_tracker = lambda *a: att
        d_src, d.CAMPAIGN_SOURCE = d.CAMPAIGN_SOURCE, {**d.CAMPAIGN_SOURCE, "": "att_country"}
        try:
            ups = sh.plan_day(g, day, day + sh.DAY, self.h if heads == "h" else heads,
                              notes=notes, notes_out=out, logfn=quiet,
                              trackers={"att_country": {}}, retail={}, je={}, stand_in=True)
        finally:
            d.pick_tracker, d.CAMPAIGN_SOURCE = real, d_src
        return dict(ups), out

    def test_new_day_is_the_sum_with_its_note(self):
        ups, out = self.plan(board(), D(21), 20)
        self.assertEqual((ups["C14"], out["C14"]), (22, "ATT 20 + Spectrum 2"))

    def test_a_sale_typed_later_corrects_only_spectrum(self):
        ups, out = self.plan(board(("24", "", "")), D(21), 99, {"C14": "ATT 20 + Spectrum 4"})
        self.assertEqual((ups["C14"], out["C14"]), (22, "ATT 20 + Spectrum 2"))

    def test_right_already_or_retyped_is_left_alone(self):
        for cell, note in (("22", "ATT 20 + Spectrum 2"), ("30", "ATT 20 + Spectrum 4"),
                           ("20", "")):
            ups, _ = self.plan(board((cell, "", "")), D(21), 99, {"C14": note})
            self.assertNotIn("C14", ups)

    def test_late_tracker_carries_att_and_adds_spectrum_once(self):
        g, n = board(("22", "", "")), {"C14": "ATT 20 + Spectrum 2"}
        ups, out = self.plan(g, D(22), None, n)
        self.assertEqual(ups["E14"], 23)            # 20 carried + 3
        self.assertTrue(out["E14"].startswith("STAND-IN 20:"))
        g[13][4] = "23"
        ups, out = self.plan(g, D(22), 25, {**n, **out})
        self.assertEqual((ups["E14"], out["E14"]), (28, "ATT 25 + Spectrum 3"))

    def test_monday_carry_takes_spectrum_out_of_last_week(self):
        ups, _ = self.plan(board(), D(21), None)    # 50 last week, 1 of them Spectrum
        self.assertEqual(ups["C14"], 49 + 2)

    def test_bridge_down_keeps_the_last_count_or_waits(self):
        n = {"C14": "ATT 20 + Spectrum 2"}
        self.assertEqual(self.plan(board(("22", "", "")), D(22), 25, n, None)[0]["E14"], 27)
        self.assertNotIn("C14", self.plan(board(), D(21), 20, None, None)[0])


if __name__ == "__main__":
    unittest.main()
