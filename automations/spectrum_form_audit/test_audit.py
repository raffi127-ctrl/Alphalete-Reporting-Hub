"""python -m unittest automations.spectrum_form_audit.test_audit"""
import datetime as dt
import unittest

from automations.spectrum_form_audit import audit as A
from automations.spectrum_form_audit import run as R

WE = dt.date(2026, 12, 6)          # Sunday
MON = dt.date(2026, 11, 30)


def _grid(reps):
    """A miniature week tab: row1 day names + Campaign, row3 '#'/Apps."""
    days = ["MON", "TUES", "WED", "THU", "FRI", "SAT", "SUN"]
    row1 = ["", "", "", ""]
    row3 = ["", "#", "WE", "Total Apps"]
    for d in days:
        row1 += [d, ""]
        row3 += ["Apps", "Int"]
    row1 += ["Campaign"]
    row3 += [""]
    g = [row1, [""] * len(row1), row3]
    for i, (name, camp, apps) in enumerate(reps, 1):
        r = ["", str(i), name, ""]
        for a in apps:
            r += list(a) if isinstance(a, tuple) else [a, a]   # (apps, int)
        g.append(r + [camp])
    g.append(["", "", "TOTALS"])
    return g


FORM_HEAD = ["Timestamp", "Sale Date", "Rep First and Last Name",
             "Customer First and Last Name", "Account Number ", "Install Date"]


class MatchTest(unittest.TestCase):
    def test_spellings(self):
        board = ["Nick Whitehead (Wk 2)", "Mohammad Samandary",
                 "Safiya Mahmoud (NC)", "Chloe Johnson ", "Amarea Johnson (Wk 2)"]
        self.assertEqual(A.match_rep("nicholas whitehead ", board), board[0])
        self.assertEqual(A.match_rep("Mohammad Rustam samandary", board), board[1])
        self.assertEqual(A.match_rep("Safiya mahmoud", board), board[2])
        self.assertEqual(A.match_rep("amarea johnson", board), board[4])
        self.assertIsNone(A.match_rep("Zed Johnson", board))   # two Johnsons
        self.assertIsNone(A.match_rep("1000790270034014", board))


class TwoSurnames(unittest.TestCase):
    """12/14: the form drops the second surname — 27 forms read as missing."""

    def test_first_surname_only(self):
        board = ["Rayner Ramirez Delgado (Wk 2)", "Jeny Madrid Pineda (Wk 2)",
                 "Jose Ramirez"]
        self.assertEqual(A.match_rep("Rayner Ramirez", board), board[0])
        self.assertEqual(A.match_rep("Jeny Madrid ", board), board[1])
        self.assertEqual(A.match_rep("Jose Ramirez Soto", board), board[2])

    def test_two_people_fit_is_nobody(self):
        self.assertIsNone(A.match_rep(
            "Ana Ruiz", ["Ana Ruiz Soto", "Ana Ruiz Delgado"]))


class OneFormPerCustomer(unittest.TestCase):
    """Apps counts phones and TV; the form is one per customer."""

    def _res(self, cell, n_forms):
        board = A.read_board(_grid([("Al Poe", "Spectrum", [cell] + [""] * 6)]), WE)
        rows = [A.FormRow(MON, "Al Poe", "c%d" % i, "") for i in range(n_forms)]
        return A.compare(board, rows, [MON])

    def test_phones_and_tv_owe_nothing_extra(self):
        res = self._res(("7", "2"), 2)
        self.assertEqual((res.missing, res.extra), ([], []))

    def test_missing_customer_still_shows(self):
        self.assertEqual([(g.board, g.forms) for g in self._res(("7", "2"), 1).missing],
                         [(2, 1)])

    def test_phones_only_day_owes_one(self):
        self.assertEqual(len(self._res(("4", "0"), 0).missing), 1)
        self.assertEqual(self._res(("4", "0"), 1).missing, [])

    def test_phone_only_customer_is_not_extra(self):
        self.assertEqual(self._res(("5", "1"), 2).extra, [])


class CompareTest(unittest.TestCase):
    def setUp(self):
        self.board = A.read_board(_grid([
            ("Kaniyah Moore (Wk 2)", "Spectrum", ["1", "0", "2", "X", "", "", ""]),
            ("Jay Turnage", "Spectrum", ["0", "0", "0", "0", "0", "0", "0"]),
            ("Dylan Sullivan", "ATT", ["3", "3", "3", "3", "3", "3", "3"]),
        ]), WE)
        self.form = A.read_form([FORM_HEAD,
            ["x", "11/30/2026", "Kaniyah moore", "A", "8260130233563876", ""],
            ["x", "12/2/2026", "Kaniyah Moore", "B", "8260130233563884", ""],
            ["x", "12/2/2026", "Kaniyah Moore", "B", "8260130233563884", ""],  # dup
            ["x", "12/1/2026", "Jay Turnage", "C", "2160443850", ""],
            ["", "", "Leo Buholtz 11/23 missing"],                              # note row
        ])

    def test_only_spectrum_reps_and_days(self):
        self.assertEqual(sorted(self.board.apps), ["Jay Turnage", "Kaniyah Moore (Wk 2)"])
        self.assertEqual(self.board.apps["Kaniyah Moore (Wk 2)"][MON + dt.timedelta(2)], 2)
        self.assertEqual(self.board.apps["Kaniyah Moore (Wk 2)"][MON + dt.timedelta(3)], 0)

    def test_gaps_both_ways(self):
        days = [MON + dt.timedelta(i) for i in range(3)]
        res = A.compare(self.board, self.form, days)
        self.assertEqual([(g.rep, g.day, g.board, g.forms) for g in res.missing],
                         [("Kaniyah Moore (Wk 2)", MON + dt.timedelta(2), 2, 1)])
        self.assertEqual([(g.rep, g.day) for g in res.extra],
                         [("Jay Turnage", MON + dt.timedelta(1))])

    def test_all_good_text(self):
        res = A.compare(self.board, self.form, [MON])
        txt = A.render(res, tags={}, watchers=["URAF"], form_url="F", night=True)
        self.assertIn("We're good", txt)
        self.assertIn("<@URAF>", txt)

    def test_missing_rep_is_tagged(self):
        res = A.compare(self.board, self.form, [MON + dt.timedelta(2)])
        txt = A.render(res, tags={"Kaniyah Moore": "UKAN"}, watchers=[], form_url="F")
        self.assertIn("<@UKAN> — missing *1*", txt)


class WindowTest(unittest.TestCase):
    def test_week_to_yesterday(self):
        self.assertEqual(R.window(dt.date(2026, 11, 30)), [])        # before start
        self.assertEqual(R.window(dt.date(2026, 12, 1)), [MON])
        self.assertEqual(len(R.window(dt.date(2026, 12, 7))), 7)     # Mon: last full week
        self.assertEqual(R.window(dt.date(2026, 12, 8)), [dt.date(2026, 12, 7)])


class FormHeaderRenamed(unittest.TestCase):
    """12/2026: the rep question was reworded and a 'CODE' column added."""

    def test_new_question_text(self):
        head = ["Timestamp", "Sale Date",
                "Who's name should this sale go to for the sales board? "
                "Please provide first and last name",
                "Customer First and Last Name",
                "Account Number Or Order Number. ", "Install Date",
                "Who's CODE was this sales written under? Please provide "
                "First and last name"]
        rows = A.read_form([head, ["x", "12/2/2026", "Kaniyah Moore", "B",
                                   "8260130233563884", "", "Raf Hidalgo"]])
        self.assertEqual(rows[0].rep, "Kaniyah Moore")
        self.assertEqual(rows[0].account, "8260130233563884")

    def test_unknown_header_still_fails_loud(self):
        with self.assertRaises(RuntimeError):
            A.read_form([["Timestamp", "Sale Date", "Seller"]])


if __name__ == "__main__":
    unittest.main()
