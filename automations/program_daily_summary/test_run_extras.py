"""python -m unittest automations.program_daily_summary.test_run_extras

Parsers for Raf's 2026-11-29 additions, on the real crosstab shapes pulled
that day (D2D1-PAGERV4 'Summary Product by Day', the ICD Summary 'Rep Count'
grand total, the NDS tracker's 'Currently Viewing' week)."""
import datetime as dt
import unittest

from automations.program_daily_summary import run as R

D = dt.date
TODAY = D(2026, 11, 29)

BYDAY = [
    ["", "", "This Week", "This Week", "This Week", "This Week", "This Week",
     "This Week", "This Week", "Grand Total"],
    ["Product Type (Broken Out)", "Test is best day ever?", "Mon (11-23)",
     "Tue (11-24)", "Wed (11-25)", "Thu (11-26)", "Fri (11-27)", "Sat (11-28)",
     "Sun (11-29)", "Total"],
    ["AIR", "False", "7", "4", "12", "", "12", "9", "1", ""],
    ["NEW INTERNET", "False", "914", "925", "808", "27", "970", "856", "49", ""],
    ["Grand Total", "Total", "1,493", "1,517", "1,364", "65", "1,702", "1,446",
     "95", ""],
]


class Parsers(unittest.TestCase):
    def test_new_internet_by_date(self):
        got = R.parse_product_by_day(BYDAY, TODAY)
        self.assertEqual(got[D(2026, 11, 23)], 914)
        self.assertEqual(got[D(2026, 11, 29)], 49)
        self.assertEqual(len(got), 7)

    def test_grand_total_row_is_the_board_row(self):
        got = R.parse_product_by_day(BYDAY, TODAY, product="GRAND TOTAL")
        self.assertEqual(got[D(2026, 11, 23)], 1493)

    def test_blank_cell_is_missing_not_zero(self):
        got = R.parse_product_by_day(BYDAY, TODAY, product="AIR")
        self.assertNotIn(D(2026, 11, 26), got)

    def test_dec_jan_week_year(self):
        rows = [["Product Type", "Mon (12-29)", "Thu (01-01)"],
                ["NEW INTERNET", "5", "6"]]
        got = R.parse_product_by_day(rows, D(2027, 1, 2))
        self.assertEqual(sorted(got), [D(2026, 12, 29), D(2027, 1, 1)])

    def test_rep_count_grand_total(self):
        rows = [["ICD Owner Name", "Ranking", "Rep Count", "New Internet"],
                ["CHAN PARK", "1", "36", "168"],
                ["Grand Total", "Total", "1,130", "4,549"]]
        self.assertEqual(R.parse_rep_total(rows), 1130)

    def test_nds_total_row_first(self):
        rows = [["Owner & Area", "Ranking", "Currently Viewing", "Rep Count"],
                ["Total", "Total", "Total", "700"],
                ["JAIRO RUIZ\r[Doral, FL]", "1", "11/23 - 11/28", "37"]]
        self.assertEqual(R.parse_rep_total(rows), 700)
        self.assertEqual(R.parse_viewing_monday(rows, TODAY), D(2026, 11, 23))

    def test_credico_week_maps_to_board_monday(self):
        got = R.credico_reps({"Fios": {D(2026, 11, 28): 555}, "Frontier": {}})
        self.assertEqual(got, {"Fios": {D(2026, 11, 23): 555}})


if __name__ == "__main__":
    unittest.main()
