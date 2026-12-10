"""Offline tests for the read-only search for AT&T's activation date (activation_hunt.py)."""
import datetime as dt
import unittest

from automations.nds_metrics import activation_hunt as H


class TestTable(unittest.TestCase):
    def test_csv_answer(self):
        h, rows = H.table(b"\xef\xbb\xbfRep,DTR Active Date\nA,12/2/26\n,\nB,\n")
        self.assertEqual(h, ["Rep", "DTR Active Date"])
        self.assertEqual(len(rows), 2)

    def test_sign_in_page_is_not_a_table(self):
        self.assertEqual(H.table(b"<!DOCTYPE html><html><body>Sign in</body></html>"), ([], []))
        self.assertEqual(H.table(b""), ([], []))


class TestDateColumns(unittest.TestCase):
    def test_newest_and_after(self):
        h = ["Rep", "Order Date", "Posted", "Units"]
        rows = [["A", "12/5/2026", "11/30/26", "1"], ["B", "12/1/2026", "12/02/26", "2"], ["C", "11/1/2026", "", "3"]]
        got = {c[0]: c[1:] for c in H.date_columns(h, rows)}
        self.assertEqual(set(got), {"Order Date", "Posted"})
        self.assertEqual(got["Order Date"], (3, dt.date(2026, 11, 1), dt.date(2026, 12, 5), 1))
        self.assertEqual(got["Posted"], (2, dt.date(2026, 11, 30), dt.date(2026, 12, 2), 0))


class TestFacts(unittest.TestCase):
    H_ = ["spe.Name", "spe.Status", "DTR Active Date", "sp.Order Date (copy)"]

    def test_two_measure_rows_are_one_line(self):
        rows = [["1", "Active", "", "12/4/2026"], ["1", "Active", "", "12/4/2026"], ["2", "Active", "12/1/26", "11/30/2026"],
                ["3", "Shipped", "", "12/5/2026"]]
        f = H.facts(self.H_, rows)
        self.assertEqual((f["lines"], f["active"], f["active_no_day"]), (3, 2, 1))
        self.assertEqual(f["ids"], frozenset({"1", "2", "3"}))
        self.assertEqual(f["sold"], "2026-11-30 .. 2026-12-05")

    def test_url_carries_the_window_and_the_choice(self):
        u = H.order_log_url(dt.date(2026, 12, 3), dt.date(2026, 12, 10), "Activation Date")
        self.assertIn("Start%20Date=2026-12-03&End%20Date=2026-12-10&Search%20Date%20Range=Activation%20Date", u)


if __name__ == "__main__":
    unittest.main()
