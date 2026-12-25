"""Org share rows: right week, right year, blanks only, safe text."""
import datetime as dt
import unittest

from automations.sci_campaigns import org_share as o

TODAY = dt.date(2026, 12, 24)


def tab():
    return [
        ["SCI Campaign Report", "12/05/26", "11/28/26", "12/06/25"],
        ["AT&T Fiber", "5951", "", "5562"],
        ["AT&T NDS", "7565", "", "-"],
        ["AT&T selling Wireless", "2509", "", "1870"],
        ["Total Units", "37,283.00", "0.00", "29,930.00"],
        ["Alphalete org total Units", "", "", ""],
        ["Alphalete org % of sales ", "", "", ""],
        ["", "", "", ""],
        ["", "", "", ""],
        ["", "", "", ""],
        ["SCI AT&T Fiber + ATT NDS + ATT SElling Wireles", "", "", ""],
        ["Alphalete org total units (only these programs)", "", "", ""],
        ["% of Alphalete org sales to SCI Sales", "", "", ""],
    ]


def board():
    return [
        ["", "ALPHALETE ORG"],
        ["ALPHALETE ORG", "", "WE 12.27", "WE 12.06", "WE 01.04", "WE 12.07"],
        ["ALL TOTALS", "", "2676", "5011", "2888", "3181"],
        ["Retail NL"], ["TOTALS", "", "1", "2", "3", "4"],
        ["ATT Fiber Team"], ["1", "X", "9", "9", "9", "9"],
        ["TOTALS", "", "735", "1544", "886", "565"],
        ["ATT NDS Team"], ["TOTALS", "", "1459", "2609", "1074", "1180"],
        ["B2B"], ["TOTALS", "", "78", "192", "314", "426"],
        ["Verizon"], ["TOTALS", "", "39", "133", "", ""],
    ]


class OrgShareTest(unittest.TestCase):
    def test_year_walks_back(self):
        w = o.board_weeks(board()[1], TODAY)
        self.assertEqual(list(w), [dt.date(2026, 12, 27), dt.date(2026, 12, 6),
                                   dt.date(2026, 1, 4), dt.date(2025, 12, 7)])

    def test_first_week_of_january(self):
        w = o.board_weeks(["WE 01.03", "WE 12.27"], dt.date(2026, 12, 29))
        self.assertEqual(list(w), [dt.date(2027, 1, 3), dt.date(2026, 12, 27)])

    def test_board_numbers(self):
        b = o.read_board(board(), TODAY)
        self.assertEqual(b[dt.date(2026, 12, 6)], o.OrgWeek(4478, 4153, 533))
        self.assertEqual(b[dt.date(2025, 12, 7)], o.OrgWeek(2171, 1745, 1010))

    def test_plan_only_real_weeks(self):
        t = tab()
        self.assertEqual([u["range"] for u in o.add_labels(t)], ["A8", "A9"])
        self.assertEqual(o.add_labels(t), [])
        ups, weeks, absent = o.plan(t, o.read_board(board(), TODAY))
        self.assertEqual(weeks, [dt.date(2026, 12, 5)])   # blank + '-' skipped
        self.assertEqual(absent, [])
        self.assertEqual({u["range"]: u["values"][0][0] for u in ups}, {
            "B6": 4478, "B7": "=B6/B5", "B8": 533, "B9": "=B6+B8",
            "B11": "=B2+B3+B4", "B12": 4153, "B13": "=B12/B11"})

    def test_filled_cells_are_left_alone(self):
        t = tab()
        t[5][1] = "9"
        o.add_labels(t)
        ups, _, _ = o.plan(t, o.read_board(board(), TODAY))
        self.assertNotIn("B6", [u["range"] for u in ups])

    def test_reworded_labels(self):
        t = tab()
        o.add_labels(t)
        want = o.find_rows(t)
        t[9][0] = "ATT"                       # a heading typed over the block
        for label in ("SCI (AT&T Fiber + ATT NDS + ATT SElling Wireles)",
                      "SCI (Fiber + NDS + ATT Selling Wireless)"):
            t[10][0] = label
            self.assertEqual(o.find_rows(t), want)
        t[11][0] = "Alphalete org total units"
        t[12][0] = "Alphalete org % of SCI"
        self.assertEqual(o.find_rows(t), want)
        self.assertEqual(o.add_labels(t), [])

    def test_message(self):
        t = tab()
        o.add_labels(t)
        t[5][1], t[10][1], t[11][1] = "4,478", "16,025", "4,153"
        t[7][1] = "533"
        self.assertIn("Spectrum): 533 units", o.message(t, dt.date(2026, 12, 5)))
        self.assertIn("sold: *5,011* units", o.message(t, dt.date(2026, 12, 5)))
        self.assertIn("*12.0%* (4,478 of 37,283 units)",
                      o.message(t, dt.date(2026, 12, 5)))
        with self.assertRaises(KeyError):
            o.message(t, dt.date(2026, 11, 28))


if __name__ == "__main__":
    unittest.main()
