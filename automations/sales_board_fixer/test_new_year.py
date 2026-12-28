"""python -m unittest automations.sales_board_fixer.test_new_year

Monday 12/28/2026: this week's tab is named by a Sunday in 2027 (Omar's
'01/03'), and every reader of tab names has to see it as this week's."""
import datetime as dt
import unittest

from automations.sales_board_fixer import last_week as LW, run as R, sunday_late as SL, week_tab as W

MON = dt.date(2026, 12, 28)
SUN = dt.date(2027, 1, 3)


def meta(*titles):
    return {"sheets": [{"properties": {"title": t, "sheetId": i, "index": i}}
                       for i, t in enumerate(titles)]}


class NewYear(unittest.TestCase):
    def test_every_naming_reads_its_own_new_tab(self):
        for fmt in ("{mm}/{dd}", "Sales Board W.E {m}.{d}", "WE {m}.{dd}", "{m}.{d}",
                    "W.E {m}/{d}/{yy}", "Sales Board WE {m}.{d}"):
            nm = W.Naming(fmt)
            for day in range(7):
                self.assertEqual(nm.date(nm.name(SUN), MON + dt.timedelta(days=day)), SUN, fmt)

    def test_newest_week_is_the_january_tab(self):
        got = W.newest_week(meta("Line Up", "01/03", "12/27", "12/20")["sheets"], MON)
        self.assertEqual((got[0], got[1]["title"]), (SUN, "01/03"))

    def test_last_january_stays_last_january(self):
        self.assertEqual(W.tab_date("01/04", MON), dt.date(2026, 1, 4))
        self.assertEqual(W.tab_date("12/27", dt.date(2027, 1, 4)), dt.date(2026, 12, 27))
        self.assertEqual(LW.week_sunday("Sales Board WE 1.4", MON), dt.date(2026, 1, 4))

    def test_late_sunday_finds_both_weeks(self):
        self.assertEqual(SL.week_titles(meta("01/03", "12/27"), {}, MON), ("01/03", "12/27"))

    def test_the_fixer_picks_the_january_tab(self):
        self.assertEqual(R.this_weeks_tab(["01/03", "12/27", "12/20"], MON, True), "01/03")
        self.assertEqual(R.this_weeks_tab(["1.3", "12.27", "1.4"], MON, True), "1.3")
        self.assertEqual(R.this_weeks_tab(["12/28", "12/21", "1/5"], MON), "12/28")
        self.assertEqual(R.this_weeks_tab(["1/4", "12/28"], dt.date(2027, 1, 5)), "1/4")

    def test_lanes_move_onto_the_january_tab(self):
        self.assertEqual(R.lane_weeks(["01/03", "12/27", "12/20"], dt.date(2026, 12, 29), True),
                         {"current": "01/03", "last": "12/27"})

    def test_last_weeks_tab_from_the_january_one(self):
        self.assertEqual(LW.week_sunday("Sales Board WE 1.3", MON), SUN)


if __name__ == "__main__":
    unittest.main()
