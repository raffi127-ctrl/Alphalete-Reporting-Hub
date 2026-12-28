"""python -m unittest automations.sales_board_fixer.test_week_tab"""
import datetime as dt
import unittest

from automations.sales_board_fixer import week_tab as W

# Omar's layout, cut down: names in B, the three week-total banners, then MON
# (Apps formula, Int / Cx typed, Roll Call typed) and the trainer column.
BANNER = ["x", "KALKAN", "RUNNING WEEK TOTALS", "", "LAST WEEK'S TOTALS", "",
          "PRIOR WEEK'S TOTALS", "", "MON", "Monday", "", "", "SUN", "Sunday", "", "", "Trainer"]
DATES = [""] * 8 + [19, "", "", "", "=I2+6", "", "", "", ""]
SUB = ["#", "WE9/7-9/13", "APPS", "INT", "APPS", "INT", "Apps", "INT",
       "Apps", "Int", "Cx", "Roll Call", "Apps", "Int", "Cx", "Roll Call", "REP"]


def board():
    rep = [1, "JON", "=SUM(I4,M4)", "=SUM(J4,N4)", 3, 1, 0, 0,
           "=J4+K4", 2, 1, "Here", "=N4+O4", 4, "", "Late", "Omar"]
    totals = ["", "TOTALS", "=SUM(C4:C4)", "=SUM(D4:D4)", 3, 1, 0, 0,
              "=SUM(I4:I4)", "=SUM(J4:J4)", "=SUM(K4:K4)", "", "=SUM(M4:M4)", "", "", "", ""]
    formulas = [BANNER, DATES, SUB, rep, totals]
    raw = [BANNER, DATES, SUB,
           [1, "JON", 9, 6, 3, 1, 0, 0, 3, 2, 1, "Here", 6, 4, "", "Late", "Omar"],
           ["", "TOTALS", 9, 6, 3, 1, 0, 0, 3, 2, 1, "", 6, "", "", "", ""]]
    values = [[str(x) for x in r] for r in raw]
    return values, formulas, raw


class PlanTest(unittest.TestCase):
    def setUp(self):
        v, f, r = board()
        self.cells = W.plan(v, f, r, dt.date(2026, 11, 2))

    def test_typed_day_cells_go_blank_formulas_stay(self):
        for a1 in ("J4", "K4", "L4", "N4", "P4"):
            self.assertEqual(self.cells.get(a1), "", a1)
        for a1 in ("I4", "M4", "C4", "O4"):      # Apps formulas, an empty Cx
            self.assertNotIn(a1, self.cells, a1)

    def test_trainer_column_is_kept(self):
        self.assertNotIn("Q4", self.cells)

    def test_last_week_gets_running_and_prior_gets_last(self):
        self.assertEqual(self.cells["E4"], 9)    # last week Apps <- running Apps
        self.assertEqual(self.cells["F4"], 6)
        self.assertEqual(self.cells["G4"], 3)    # prior week Apps <- last week Apps
        self.assertEqual(self.cells["H4"], 1)
        self.assertEqual(self.cells["E5"], 9)    # the TOTALS row too

    def test_monday_date_and_week_label_move(self):
        self.assertEqual(self.cells["I2"], 2)
        self.assertEqual(self.cells["B3"], "WE11/2-11/8")
        self.assertNotIn("M2", self.cells)       # Sunday's date is a formula


class UntitledDaysTest(unittest.TestCase):
    """Jacob Dover's board: the days only say 'Apps' (2026-12-28)."""

    def test_last_weeks_sales_do_not_stay_on_the_new_week(self):
        v, f, r = board()
        for g in (v, f, r):
            g[0] = BANNER[:8] + ["MON", "", "", "", "TUE", "", "", "", "Trainer"]
            g[2] = SUB[:8] + ["Apps", "", "", "", "Apps", "", "", "", "REP"]
        cells = W.plan(v, f, r, dt.date(2026, 11, 2))
        for a1 in ("J4", "K4", "L4", "N4", "P4"):
            self.assertEqual(cells.get(a1), "", a1)
        for a1 in ("I4", "M4", "Q4", "J3"):  # Apps, trainer, the empty titles
            self.assertNotIn(a1, cells, a1)

    def test_a_board_with_titles_is_read_by_title(self):
        self.assertEqual(W.untitled_day_cols(board()[0]), [])


class FieldStatusTest(unittest.TestCase):
    def test_one_week_further(self):
        self.assertEqual(W.next_week_status("1st Wk"), "2nd Wk")
        self.assertEqual(W.next_week_status("3rd Wk"), "4th Wk")
        self.assertEqual(W.next_week_status("4th Wk"), "5th Wk+")
        self.assertEqual(W.next_week_status("2nd Week"), "3rd Week")

    def test_last_bucket_and_others_stay(self):
        for s in ("5th Wk+", "RT", "Roadtrip", "", "Classroom"):
            self.assertIsNone(W.next_week_status(s), s)

    def test_plan_moves_the_column(self):
        v, f, r = board()
        for g in (v, f, r):
            g[0] = g[0] + ["Field Status"]
            g[2] = g[2] + [""]
            g[3] = g[3] + ["1st Wk"]
            g[4] = g[4] + [""]
        self.assertEqual(W.plan(v, f, r, dt.date(2026, 11, 2))["R4"], "2nd Wk")


class WeekTest(unittest.TestCase):
    def sheets(self, *titles):
        return [{"properties": {"title": t, "sheetId": i, "index": i}} for i, t in enumerate(titles)]

    def test_newest_week_by_date_not_by_position(self):
        today = dt.date(2026, 11, 2)
        d, p = W.newest_week(self.sheets("10/25", "Stations", "11/01", "Lanes"), today)
        self.assertEqual((d, p["title"]), (dt.date(2026, 11, 1), "11/01"))

    def test_december_tab_read_in_january_is_last_year(self):
        self.assertEqual(W.tab_date("12/27", dt.date(2027, 1, 4)), dt.date(2026, 12, 27))

    def test_history_line_is_the_closed_weeks_totals(self):
        v, f, r = board()
        for g in (v, r):
            g += [["", "Reps in the Field", 7], ["", "% of Reps on the Board", 0.5]]
        self.assertEqual(W.history_row(v, r, dt.date(2026, 11, 1)),
                         ["WE 10/26 - 11/1", 9, 6, 3, 1, 0, 0, 7, 0.5])

    def test_name_pads_like_omars(self):
        self.assertEqual(W.tab_name(dt.date(2026, 11, 1)), "11/01")


class OtherOwnersTest(unittest.TestCase):
    """Eve 2026-12-10: Rashad, Atef, Kash, Aya, Salik -- each names weeks its own way."""

    def test_each_board_reads_and_writes_its_own_names(self):
        sun = dt.date(2026, 12, 13)
        today = dt.date(2026, 12, 14)
        for fmt, day, title, nxt in (
                ("Sales Board W.E {m}.{d}", "sunday", "Sales Board W.E 12.13", "Sales Board W.E 12.20"),
                ("WE {m}.{dd}", "sunday", "WE 12.13", "WE 12.20"),
                ("{m}.{d}", "sunday", "12.13", "12.20"),
                ("WE {m}/{d}", "monday", "WE 12/7", "WE 12/14"),
                ("{m}/{d}", "monday", "12/7", "12/14")):
            nm = W.Naming(fmt, day)
            self.assertEqual(nm.date(title, today), sun, title)
            self.assertEqual(nm.name(sun + dt.timedelta(days=7)), nxt, fmt)
        self.assertEqual(W.Naming("WE {m}.{dd}").name(dt.date(2026, 11, 1)), "WE 11.01")
        self.assertIsNone(W.Naming("{m}.{d}").date("Copy of 12.13", today))

    def test_last_decembers_tabs_are_last_year(self):
        # still on Atef's and Kash's boards; Sundays in 2025, not in 2026
        today = dt.date(2026, 12, 14)
        self.assertEqual(W.Naming("{m}.{d}").date("12.21", today), dt.date(2025, 12, 21))
        self.assertEqual(W.Naming("WE {m}.{dd}").date("WE 12.14", today), dt.date(2025, 12, 14))

    def test_status_cap(self):
        self.assertIsNone(W.next_week_status("4th Wk", cap=4))
        self.assertEqual(W.next_week_status("3rd Wk", cap=4), "4th Wk")

    def test_month_end_week_types_every_day(self):
        v, f, r = board()
        f[1] = list(f[1]); f[1][12] = "=L2+1"     # Sunday's date as the boards write it
        cells = W.plan(v, f, r, dt.date(2026, 12, 28))
        self.assertEqual(cells["I2"], 28)
        self.assertEqual(cells["M2"], 3)          # '=L2+1' would say 32
        self.assertNotIn("M2", W.plan(v, f, r, dt.date(2026, 12, 14)))   # same month: formula stays

    def test_atefs_blocks_carry_by_header_and_no_prior(self):
        # Atef: WEEK TOTALS (blank header = Apps) + B2B NL; "Last Week's Totals"
        # over Apps, then LAST WEEK'S TOTALS over B2B NL; no prior block
        banner = ["", "DOMIN8", "WEEK TOTALS", "", "Last Week's Totals", "LAST WEEK'S TOTALS",
                  "MON", "Monday", "", "SUN", "Sunday", ""]
        sub = ["", "WE 12/7-12/13", "", "B2B NL", "Apps", "B2B NL",
               "Apps", "B2B NL", "Roll Call", "Apps", "B2B NL", "Roll Call"]
        dates = [""] * 7 + [7, "", "", 13, ""]
        rep = [1, "ABDEL", "=D4", "=H4+K4", 11, 0, "=H4", 4, "Here", "=K4", 16, "Off"]
        tot = ["", "TOTALS", "=SUM(C4)", "=SUM(D4)", "=SUM(E4)", "=SUM(F4)", "", "", "", "", "", ""]
        raw_rep = [1, "ABDEL", 20, 20, 11, 0, 4, 4, "Here", 16, 16, "Off"]
        raw_tot = ["", "TOTALS", 20, 20, 11, 0, "", "", "", "", "", ""]
        f = [banner, dates, sub, rep, tot]
        r = [banner, dates, sub, raw_rep, raw_tot]
        v = [[str(x) for x in row] for row in r]
        cells = W.plan(v, f, r, dt.date(2026, 12, 14))
        self.assertEqual(cells["E4"], 20)         # last week Apps <- WEEK TOTALS Apps
        self.assertEqual(cells["F4"], 20)         # last week B2B NL <- running B2B NL
        self.assertEqual((cells["H4"], cells["K4"], cells["L4"]), ("", "", ""))
        self.assertEqual((cells["H2"], cells["K2"]), (14, 20))   # typed day numbers under 'Monday'


class LiveTabTest(unittest.TestCase):
    """Cody, Algemar (Eve 2026-12-11): one live tab, the closed week is a dated copy."""

    def test_copy_is_named_like_the_office_does(self):
        mon = dt.date(2026, 12, 7)
        self.assertEqual(W.archive_name("{m}/{d} SB", mon), "12/13 SB")
        self.assertEqual(W.archive_name("Sales Board {m1}/{d1}-{m}/{d}", mon),
                         "Sales Board 12/7-12/13")

    def test_the_fixer_checks_the_tab_in_use(self):
        from automations.sales_board_fixer import run as R
        day = dt.date(2026, 12, 16)
        self.assertEqual(R.newest_week_tab(["12/20 SB", "12/13 SB", "Line Up"], day), "12/20 SB")
        self.assertEqual(R.newest_week_tab(
            ["Sales Board WE 12.20", "Sales Board WE 12.13", "Line Up "], day), "Sales Board WE 12.20")

    def test_which_week_is_on_the_tab(self):
        v, f, r = board()                         # 19 under MON
        self.assertEqual(W.live_monday(v, r, dt.date(2026, 10, 26)), dt.date(2026, 10, 19))
        self.assertEqual(W.live_monday(v, r, dt.date(2026, 10, 21)), dt.date(2026, 10, 19))
        self.assertIsNone(W.live_monday(v, r, dt.date(2026, 11, 2)))     # a week missing

    def test_label_keeps_the_boards_own_way(self):
        for old, new in (("WE 12-7 -12-13", "WE 12-14 -12-20"), ("WE 12/6 - 12/13", "WE 12/14 - 12/20")):
            v, f, r = board()
            f[2] = [f[2][0], old] + f[2][2:]
            self.assertEqual(W.plan(v, f, r, dt.date(2026, 12, 14))["B3"], new)

    def vincent(self):
        # his 12-7 tab: Saturday says 'SAT' 'SUN' and lost its sub-headers;
        # JON's Apps and running total are typed over the formulas
        banner = ["x", "", "RUNNING WEEK TOTALS", "MON", "Monday", "TUE", "Tuesday", "SAT", "SUN", "Trainer"]
        dates = ["", "", "", 7, "", "=D2+1", "", "=F2+4", "", ""]
        sub = ["#", "WE 12-7 -12-13", "APPS", "Apps", "Int", "Apps", "Int", "", "", "REP"]
        rep = lambda r, n: [1, n] + ["=SUM(D%d,F%d,H%d)" % (r, r, r), "=E%d" % r, 1, "=G%d" % r, 2, "=I%d" % r, 3, "Al"]
        tot = ["", "TOTALS", "=SUM(C4:C6)"] + [""] * 7
        f = [banner, dates, sub, rep(4, "JON"), rep(5, "ANA"), rep(6, "LU"), tot]
        f[3][2], f[3][3] = 6, 1
        r = [banner, dates, sub] + [[1, n, 6, 1, 1, 2, 2, 3, 3, "Al"] for n in ("JON", "ANA", "LU")] + [
            ["", "TOTALS", 18] + [""] * 7]
        return W.plan([[str(x) for x in row] for row in r], f, r, dt.date(2026, 12, 14))

    def test_a_day_without_its_headers_still_goes_blank(self):
        cells = self.vincent()
        self.assertEqual([cells.get(a) for a in ("E4", "G4", "I4")], ["", "", ""])
        self.assertEqual((cells["I1"], cells["H3"], cells["I3"]), ("Saturday", "Apps", "Int"))
        self.assertNotIn("J4", cells)

    def test_a_number_typed_over_a_formula_does_not_follow_into_the_new_week(self):
        cells = self.vincent()
        self.assertEqual((cells["C4"], cells["D4"]), ("=SUM(D4,F4,H4)", "=E4"))
        self.assertNotIn("C5", cells)

    def test_letters_over_apps_only_go_when_the_board_asks(self):
        v = [["", "", "", "MON", "Monday"], ["", "", "", "28", ""], ["#", "WE 1/1-1/7", "Apps", "Apps", "Int"]]
        v += [["1", "Rep %d" % r, "0", "0", ""] for r in range(4, 9)] + [["", "TOTALS", "0", "0", "0"]]
        f = [list(r) for r in v]
        for r in range(4, 9):
            f[r - 1][3] = "=E%d" % r
        f[4][3] = "X"
        self.assertNotIn("D5", W.typed_over(v, f))
        self.assertEqual(W.typed_over(v, f, True).get("D5"), "=E5")

    def test_lanes_read_the_new_tab_down_to_its_last_rep(self):
        self.assertEqual(
            W.stale_ref("=FILTER('Sales Board'!B4:B138,'Sales Board'!$C$4:$C$138>9)",
                        "Sales Board", "12-14 Sales Board", 138, 131),
            "=FILTER('12-14 Sales Board'!B4:B131,'12-14 Sales Board'!$C$4:$C$131>9)")


class YearInTheNameTest(unittest.TestCase):
    def test_dover(self):
        nm = W.Naming("W.E {m}/{d}/{yy}")
        self.assertEqual(nm.name(dt.date(2027, 1, 3)), "W.E 1/3/27")
        self.assertEqual(nm.date("W.E 12/20/26", dt.date(2026, 12, 21)), dt.date(2026, 12, 20))
        self.assertIsNone(nm.date("W.E 12/20/25", dt.date(2026, 12, 21)))
        self.assertIsNone(nm.date("Copy of W.E 12/13/26", dt.date(2026, 12, 21)))


if __name__ == "__main__":
    unittest.main()
