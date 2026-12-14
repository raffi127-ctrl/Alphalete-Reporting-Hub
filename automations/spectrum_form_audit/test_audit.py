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


class InternetOnly(unittest.TestCase):
    """Twaddle 12/14: "it should only be counting internets"."""

    def _res(self, cell, *sold):
        board = A.read_board(_grid([("Al Poe", "Spectrum", [cell] + [""] * 6)]), WE)
        rows = [A.FormRow(MON, "Al Poe", "c%d" % i, "", s)
                for i, s in enumerate(sold)]
        return A.compare(board, rows, [MON])

    def test_phones_and_tv_owe_nothing(self):
        res = self._res(("7", "2"), "INT, Phones", "INT")
        self.assertEqual((res.missing, res.extra), ([], []))
        self.assertEqual(self._res(("4", "0")).missing, [])

    def test_phones_form_does_not_cover_an_internet(self):
        res = self._res(("5", "2"), "INT", "Phones")
        self.assertEqual([(g.board, g.forms) for g in res.missing], [(2, 1)])

    def test_phones_form_is_not_extra(self):
        self.assertEqual(self._res(("5", "1"), "INT", "Phones").extra, [])


class FormIsThereButOff(unittest.TestCase):
    """12/14: 4 of 9 'missing' had a form, dated or named slightly wrong."""

    def _board(self, **ints):
        return A.read_board(_grid([
            (k.replace("_", " "), "Spectrum", v + [""] * (7 - len(v)))
            for k, v in ints.items()]), WE)

    def test_sent_next_morning_with_that_days_date(self):
        tue = MON + dt.timedelta(1)
        row = lambda h: A.FormRow(                               # noqa: E731
            tue, "Ian Ro", "c", "", "INT", "Ian Ro",
            dt.datetime(tue.year, tue.month, tue.day, h))
        b = self._board(Ian_Ro=["1"])
        self.assertEqual(A.compare(b, [row(7)], [MON]).missing, [])
        self.assertEqual(len(A.compare(b, [row(15)], [MON]).missing), 1)

    def test_one_day_off(self):
        b = self._board(Al_Poe=["1", "1"])
        tue = MON + dt.timedelta(1)
        rows = [A.FormRow(tue, "Al Poe", c, "", "INT") for c in "ab"]
        res = A.compare(b, rows, [MON, tue])
        self.assertEqual((res.missing, res.extra), ([], []))

    def test_filed_under_the_teammate_whose_code_it_was(self):
        b = self._board(Jay_Re=["2"], Saf_Ma=["0"], Don_Al=["1"])
        rows = [A.FormRow(MON, "Jay Re", "a", "", "INT", "Saf Ma"),
                A.FormRow(MON, "Saf Ma", "b", "", "INT", "Saf Ma")]
        res = A.compare(b, rows, [MON])
        self.assertEqual([(w.rep, w.filed_under) for w in res.swaps],
                         [("Jay Re", "Saf Ma")])
        self.assertEqual([g.rep for g in res.missing], ["Don Al"])  # no shared code
        self.assertEqual(res.extra, [])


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
