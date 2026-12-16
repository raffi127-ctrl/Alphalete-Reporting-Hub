"""Period guesses cross the year: on 1/4/27 December's periods (2026-12/13)
must still be pulled, labelled with 2026, not 'Period 2027-0'."""
import datetime as dt
import unittest

from automations.carlos_security_ledger import run as L


class PeriodsAround(unittest.TestCase):
    def test_january_reaches_back_into_last_year(self):
        got = L.periods_around(dt.date(2027, 1, 4), (1, 0, -1))
        self.assertEqual(got, [(2027, 2), (2027, 1), (2026, 13), (2026, 12)])
        self.assertEqual([L.period_label(p) for p in got][2:],
                         ["Period 2026-13", "Period 2026-12"])

    def test_december_keeps_period_13_in_the_same_year(self):
        self.assertEqual(L.periods_around(dt.date(2026, 12, 16), (1, 0, -1)),
                         [(2026, 13), (2026, 12), (2026, 11)])

    def test_mid_year_unchanged(self):
        self.assertEqual(L.periods_around(dt.date(2026, 7, 9), (0, -1, 1)),
                         [(2026, 7), (2026, 6), (2026, 8)])

    def test_bare_number_is_this_year(self):
        self.assertEqual(L.period_label(7), "Period %d-7" % dt.date.today().year)


if __name__ == "__main__":
    unittest.main()
