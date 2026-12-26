import datetime as dt
import unittest

from automations.verizon_office import parse as P


def weeks(*rows):
    return [P.Week(end=dt.date(2026, 12, 26), reps=[
        P.RepWeek(name="Rep %d" % i, sso="", days={}, lines=n, sales=0, vals={"Appr. %": v})
        for i, (n, v) in enumerate(rows)])]


def shares(ws):
    P._approval_shares(ws)
    return [round(r.vals["Appr. %"], 2) for w in ws for r in w.reps]


class ApprovalShares(unittest.TestCase):
    def test_counts_become_shares(self):
        self.assertEqual(shares(weeks((9, 8), (15, 3), (4, 1), (5, 0))), [0.89, 0.2, 0.25, 0.0])

    def test_shares_stay(self):
        self.assertEqual(shares(weeks((9, 0.89), (2, 1.0), (5, 0))), [0.89, 1.0, 0.0])

    def test_count_with_no_valid_lines(self):
        self.assertEqual(shares(weeks((0, 2), (4, 2))), [0.0, 0.5])

    def test_no_such_column(self):
        ws = weeks((3, 0))
        ws[0].reps[0].vals = {}
        P._approval_shares(ws)
        self.assertEqual(ws[0].reps[0].vals, {})


if __name__ == "__main__":
    unittest.main()
