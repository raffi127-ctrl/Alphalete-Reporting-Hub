"""Offline: what makes a rep DNQ (rep_dnq), each test as Smart Circle graded the weeks of 11/16 - 12/7."""
import datetime as dt
import unittest

from automations.nds_metrics import rep_dnq as D
from automations.nds_metrics.run import Cols

HDR = ["Rep", "sp.Order Date (copy)", "Product Type (Broken Out)", "DTR Status", "Status Date", "DTR Active Date", "spe.TN Type",
       "spe.Wireless Type 2", "Device Description", "Package", "Wireless Installment Plan", "Rep Tier Bonus Status"]
COLS = Cols(HDR)
NEW, OWN = "iPhone 18 Pro - 256GB - Black", "XT2215-1"
MON = dt.date(2026, 11, 30)


def ln(act="11/10/26", gone="", sold="11/8/2026", dev=NEW, tn="port", wt="Phone", tier="", rep="Andrew De La Torre"):
    st = "Disconnected" if gone else "Posted" if act else "Shipped"
    return [rep, sold, "WIRELESS", st, gone or act, act, tn, wt, dev, "AT&T Extra 2.0", "BYOD" if dev == OWN else "Next36 w/o Next Up", tier]


def many(n, gone=0, when="11/24/2026", **kw):
    return [ln(gone=when if i < gone else "", **kw) for i in range(n)]


def why(rows, monday=MON):
    lines = D.lines_of(COLS, rows)["Andrew De La Torre"]
    return D.why(D.tally(lines, monday - dt.timedelta(days=2)))


class Rule(unittest.TestCase):
    def test_churn_over_7_with_20_activations(self):
        self.assertEqual(why(many(16, 5) + many(9, 2, dev=OWN)), "churn 31% (5 of 16), limit 7%")      # Andrew, week of 11/30
        self.assertEqual(why(many(20, 1)), "")                                                         # 5%
        self.assertEqual(why(many(19, 5)), "")                                                         # under 20 activations

    def test_mostly_byod_is_judged_on_byod_at_25(self):
        # Diego went into 11/16 and 11/23 with 2 of 10 / 2 of 13 new phones gone and was never marked: more BYOD than
        # new. At 16 and 16 the new phones decide again, and the week of 11/30 was DNQ.
        self.assertEqual(why(many(10, 2) + many(15, 1, dev=OWN)), "")
        self.assertEqual(why(many(13, 2) + many(16, 3, dev=OWN)), "")
        self.assertEqual(why(many(16, 2) + many(16, 3, dev=OWN)), "churn 12% (2 of 16), limit 7%")
        self.assertEqual(why(many(11, 2) + many(12, 4, dev=OWN)), "BYOD churn 33% (4 of 12), limit 25%")  # Nathaly, 11/23

    def test_only_phones_only_the_last_30_days_only_what_was_known(self):
        self.assertEqual(why(many(19, 3) + [ln(tn="upgrade"), ln(tn="new", wt="Wearable", dev="SM-L325U")]), "")
        self.assertNotEqual(why(many(19, 3) + [ln(tn="new")]), "")
        self.assertEqual(why(many(19, 3) + [ln(act="10/30/26", sold="10/28/2026")]), "")               # 31 days before the Sunday
        self.assertNotEqual(why(many(19, 3) + [ln(act="10/31/26", sold="10/28/2026")]), "")
        self.assertEqual(why(many(25, 5, when="11/29/2026")), "")                                      # gone the day before: next week's

    def test_activation_rate_on_sales_31_to_59_days_old(self):
        sold = "10/20/2026"
        self.assertEqual(why(many(11, act="10/24/26", sold=sold) + many(9, act="", sold=sold)), "activation rate 55% (11 of 20), needs 60%")
        self.assertEqual(why(many(12, act="10/24/26", sold=sold) + many(8, act="", sold=sold)), "")
        self.assertEqual(why(many(10, act="10/24/26", sold=sold) + many(9, act="", sold=sold)), "")     # 19 sales


class Weeks(unittest.TestCase):
    def test_the_stamp_wins_and_the_rule_fills_the_next_week(self):
        old = many(20, 5)
        rows = old + [ln(act="", sold="12/6/2026", tier="DNQ"), ln(act="", sold="12/9/2026")]
        got = D.weeks(COLS, rows)
        self.assertEqual(got[("Andrew De La Torre", MON)], "churn 25% (5 of 20), limit 7%")             # stamped, Sunday 12/6 in it
        self.assertIn(("Andrew De La Torre", dt.date(2026, 12, 7)), got)                               # not stamped: the rule
        rows[-2][-1] = "0"
        self.assertNotIn(("Andrew De La Torre", MON), D.weeks(COLS, rows))                             # Smart Circle says he qualifies
        self.assertNotIn(("Andrew De La Torre", dt.date(2026, 11, 2)), got)                            # the week those were sold

    def test_a_week_stamped_for_anybody_is_never_guessed(self):
        rows = many(20, 5) + [ln(act="", sold="12/2/2026"), ln(act="", sold="12/2/2026", tier="30", rep="Roseanna Jurado")]
        self.assertEqual(D.weeks(COLS, rows), {})

    def test_week_and_zero(self):
        self.assertEqual([D.sale_week(dt.date(2026, 12, d)) for d in (6, 7, 13)], [MON, dt.date(2026, 12, 7), dt.date(2026, 12, 7)])
        self.assertEqual(D.DNQ + 213.0, 213.0)
        self.assertTrue(D.is_dnq("DNQ - 0-30D Churn") and not D.is_dnq("0") and not D.is_dnq(None))


if __name__ == "__main__":
    unittest.main()
