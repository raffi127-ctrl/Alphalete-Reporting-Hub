"""python -m unittest automations.spectrum_order_log.test_paid"""
import datetime as dt
import unittest

from automations.spectrum_order_log import paid as P

D = dt.date
HEAD = ["AgentName", "CommissionItem", "ProductCategory", "TransAmt", "AppID",
        "ExternalID", "CommissionWeek"]


def dd_rows(*lines):
    return [["Lee, Ann", item, cat, amt, app, ext, "841: Dec 6 - Dec 12 2026"]
            for item, cat, amt, app, ext in lines]


def rec(**kw):
    r = {"Rep": "Ann Lee", "Status": "Installed", "Usage": "Usage",
         "Sale Date": "12/08/2026", "Product Type": "Internet",
         "Order #": "", "Account Number": "", "_ext": ""}
    r.update(kw)
    return r


class Dates(unittest.TestCase):
    def test_sale_week_pays_two_weeks_later_on_wednesday(self):
        self.assertEqual(P.first_dd(D(2026, 12, 6)), D(2026, 12, 23))
        self.assertEqual(P.first_dd(D(2026, 12, 12)), D(2026, 12, 23))
        self.assertEqual(P.first_dd(D(2026, 12, 13)), D(2026, 12, 30))

    def test_usage_cutoff_is_the_sunday_before(self):     # Raf 12/21: Monday left out
        self.assertEqual(P.usage_cutoff(D(2026, 12, 30)), D(2026, 12, 27))

    def test_usage_flag(self):
        for v in ("Usage", "true", "Yes", "Has Usage"):
            self.assertTrue(P.has_usage(v), v)
        for v in ("No Usage", "false", "No", "", None):
            self.assertFalse(P.has_usage(v), v)


class Place(unittest.TestCase):
    TODAY = D(2026, 12, 21)

    def paid(self):
        p = P.Paid()
        p.add_dd(D(2026, 12, 16), HEAD, dd_rows(
            ("ISOFee", "Internet", 100, "555", "111~2026~1"),
            ("ISOFee", "Mobile", 50, "555", "111M~2026~1"),
            ("PIA Bonus", "Internet", 25, "555", "111~2026~1"),
            ("ISOFee", "Internet", -100, "777", "222~2026~1")))
        return p

    def test_paid_by_external_id(self):
        kind, dd = P.place(rec(_ext="111~2026~1", **{"Sale Date": "12/01/2026"}),
                           self.paid(), self.TODAY)
        self.assertEqual((kind, dd), ("paid", D(2026, 12, 16)))

    def test_paid_line_used_once_and_bonus_and_clawback_ignored(self):
        p = self.paid()
        a = P.place(rec(**{"Order #": "555"}), p, self.TODAY)
        b = P.place(rec(**{"Order #": "555"}), p, self.TODAY)
        self.assertEqual(a[0], "paid")
        self.assertEqual(b[0], "pay")
        self.assertEqual(P.place(rec(**{"Order #": "777"}), p, self.TODAY)[0], "pay")

    def test_mobile_matched_by_app_and_type(self):
        p = self.paid()
        self.assertEqual(P.place(rec(**{"Order #": "555", "Product Type": "Mobile"}),
                                 p, self.TODAY)[0], "paid")

    def test_this_weeks_dd(self):
        self.assertEqual(P.place(rec(), self.paid(), self.TODAY),
                         ("pay", D(2026, 12, 23)))

    def test_next_weeks_sales_go_to_the_30th(self):
        self.assertEqual(P.place(rec(**{"Sale Date": "12/15/2026"}), self.paid(), self.TODAY),
                         ("pay", D(2026, 12, 30)))

    def test_old_sale_not_paid_moves_to_next_dd_not_out(self):
        self.assertEqual(P.place(rec(**{"Sale Date": "11/20/2026"}), self.paid(), self.TODAY),
                         ("pay", D(2026, 12, 23)))

    def test_no_usage_pending_and_canceled(self):
        p = self.paid()
        self.assertEqual(P.place(rec(Usage="No Usage"), p, self.TODAY), ("waiting", None))
        self.assertEqual(P.place(rec(Status="Pending"), p, self.TODAY), ("pending", None))
        self.assertEqual(P.place(rec(Status="Submitted"), p, self.TODAY), ("pending", None))
        self.assertEqual(P.place(rec(Status="Canceled"), p, self.TODAY), ("canceled", None))
        self.assertEqual(P.place(rec(Status="Disconnect"), p, self.TODAY), ("canceled", None))
        self.assertEqual(P.place(rec(Status="Pending Usage"), p, self.TODAY), ("waiting", None))

    def test_no_dd_read_moves_past_dds_up(self):
        self.assertEqual(P.place(rec(**{"Sale Date": "11/20/2026"}), P.Paid(), self.TODAY),
                         ("pay", D(2026, 12, 23)))


class CommissionWeek(unittest.TestCase):
    def test_pay_week_label_gives_its_wednesday(self):
        rows = [["", "", "", "", "", "", "843: Dec 13 - Dec 19 2026"]]
        sat = P._commission_saturday(HEAD, rows)
        self.assertEqual(sat - dt.timedelta(days=3), D(2026, 12, 16))


class SampleReps(unittest.TestCase):
    def test_few_reps_cover_every_section(self):
        recs = []
        for rep, kinds in {"A": ["pay"], "B": ["pay", "paid", "waiting"],
                           "C": ["canceled"], "D": ["pay"], "E": ["waiting"]}.items():
            for k in kinds:
                recs.append({"Rep": rep, "_pay": (k, D(2026, 12, 23) if k in ("pay", "paid") else None)})
        got = P.sample_reps(recs, 4)
        self.assertEqual(got[:2], ["B", "C"])
        self.assertLessEqual(len(got), 4)


if __name__ == "__main__":
    unittest.main()
