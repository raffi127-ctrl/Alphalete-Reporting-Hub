import datetime as dt
import unittest

from automations.six_days_by_rep import run as R, sheet as S

D = dt.date
HEAD = ["Owner Name", "Rep", "sp.Order Date (copy)", "Product Type (Broken Out)",
        "spe.Install Date", "Order Status", "First available date"]


def sale(rep="Al", install="1/5/2027", fad="", status="Approved", sold="12/28/2026",
         product="NEW INTERNET", owner="Ann O'Neil"):
    return [owner, rep, sold, product, install, status, fad]


class Split(unittest.TestCase):
    def test_who_caused_the_wait(self):
        s = D(2026, 12, 22)
        self.assertEqual(R.bucket(s, D(2026, 12, 27), None), "under")
        self.assertEqual(R.bucket(s, D(2026, 12, 28), D(2026, 12, 24)), "rep")
        self.assertEqual(R.bucket(s, D(2026, 12, 30), D(2026, 12, 28)), "att")
        self.assertEqual(R.bucket(s, D(2026, 12, 30), D(2036, 12, 31)), "att")
        self.assertEqual(R.bucket(s, D(2026, 12, 30), None), "nofad")

    def test_never_counts_sales_from_before_the_fad_was_locked(self):
        self.assertEqual(R.window(D(2026, 12, 24)), (D(2026, 12, 22), D(2026, 12, 24)))
        self.assertEqual(R.window(D(2027, 2, 1))[0], D(2027, 1, 5))

    def test_count_filters(self):
        c = R.count([HEAD, sale(fad="12/29/2026"), sale(status="Canceled"),
                     sale(product="WIRELESS"), sale(install=""), sale(sold="12/21/2026")],
                    D(2026, 12, 22), D(2026, 12, 31))
        self.assertEqual({k: dict(v) for k, v in c.items()}, {("ann oneil", "Al"): {"rep": 1}})

    def test_old_fad_column_name_and_missing_column(self):
        old = HEAD[:-1] + ["spe.dtr First Available Date"]
        self.assertTrue(R.count([old, sale()], D(2026, 12, 22), D(2026, 12, 31)))
        with self.assertRaises(ValueError):
            R.count([HEAD[:-1], sale()[:-1]], D(2026, 12, 22), D(2026, 12, 31))

    def test_tab_adds_sales_not_percentages(self):
        g = [R.LOG_HEADER]
        for o, rep, n, a in (("BIG", "Total", 9, 0), ("BIG", "x", 9, 0),
                             ("Small", "Total", 1, 1), ("Small", "y", 1, 1)):
            g.append(["2026-12-24", "Raf's Team", o, rep, str(n), str(a), "0", "0"])
        g.append(["2026-12-23", "Raf's Team", "BIG", "Total", "4", "2", "1", "1"])
        rows, kinds, days = S.render("Raf's Team", g)
        self.assertEqual(rows[4], ["Captainship Total", "", 10, 0.1, 0.1, 0.0, 0.0,
                                   4, 1.0, 0.5, 0.25, 0.25])
        self.assertEqual(rows[3][2:], list(S.COLS) * 2)
        self.assertEqual(rows[2][:3], ["Status by", "", "Thu 12/24/26"])
        # most "Rep" first, each owner followed by their own reps
        self.assertEqual([(r[0], r[1].strip()) for r in rows[5:]],
                         [("Small", "Office total"), ("", "Y"),
                          ("Big", "Office total"), ("", "X")])
        self.assertEqual((days, [k[1] for k in kinds].count("owner")), (2, 2))

    def test_rerun_with_no_sales_owner_is_blank_not_zero(self):
        rows = R.log_rows(D(2026, 12, 24), [("Raf's Team", "Ann")], {})
        self.assertEqual(rows, [["2026-12-24", "Raf's Team", "Ann", "Total", 0, 0, 0, 0]])
        self.assertEqual(S._cells([0, 0, 0, 0]), [""] * 5)


if __name__ == "__main__":
    unittest.main()
