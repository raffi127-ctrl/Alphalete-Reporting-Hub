# -*- coding: utf-8 -*-
"""Each disconnected line, SaraPlus next to Tableau (Carlos 2026-12-10).

  python -m unittest automations.nds_churn.test_sara_lines
"""
import datetime as dt
import unittest

from automations.nds_churn import sara_lines as SL

TODAY = dt.date(2026, 12, 10)
D = lambda m, d: dt.date(2026, m, d)                                         # noqa: E731


def feed(*lines):
    return [{"order_id": o, "tn": tn, "line_status": st} for o, tn, st in lines]


DAYS = [(D(11, 30), feed(("NG1", "2145550001", "Active"), ("NG2", "2145550002", "Active"), ("NG3", "2145550003", "Active"))),
        (D(11, 21), feed(("NG1", "2145550001", "Shipped"), ("NG2", "2145550002", "Active"))),
        (D(12, 2), feed(("NG1", "2145550001", "Disconnected"), ("NG2", "2145550002", " disconnected "), ("NG3", "2145550003", "Active"))),
        (D(12, 10), feed(("NG1", "2145550001", "Disconnected"), ("NG3", "2145550003", "Active")))]


def line(spe, spm, tn, status, posted, sdate, customer="A B", prod="Wireless", device="iPhone 18 Pro - 256GB - Black", tn_type="port"):
    return {"spe": spe, "spm": spm, "tn": tn, "status": status, "posted": posted, "status_date_d": sdate,
            "order_date": D(11, 20), "customer": customer, "rep": "Rep One", "device": device, "package": "",
            "prod": prod, "byod": False, "tn_type": tn_type, "wireless_type": "Phone"}


class History(unittest.TestCase):
    def test_only_the_changes_oldest_first(self):
        hist, last = SL.status_history(DAYS)
        self.assertEqual(hist[("NG1", "2145550001")],
                         [(D(11, 21), "Shipped"), (D(11, 30), "Active"), (D(12, 2), "Disconnected")])
        self.assertEqual(last[("NG2", "2145550002")], D(12, 2))              # dropped off the feed after that

    def test_find_wants_the_order_then_a_number_on_one_order_only(self):
        hist = {("NG1", "2145550001"): [], ("NG9", "2145550001"): [], ("NG2", "2145550002"): []}
        self.assertEqual(SL.find(hist, "ng9", "(214) 555-0001"), ("NG9", "2145550001"))
        self.assertIsNone(SL.find(hist, "NG7", "2145550001"))                # on two orders: never guessed
        self.assertEqual(SL.find(hist, "NG7", "12145550002"), ("NG2", "2145550002"))
        self.assertIsNone(SL.find(hist, "NG1", ""))


class Compare(unittest.TestCase):
    def rows(self, *lines):
        hist, last = SL.status_history(DAYS)
        return SL.compare(list(lines), hist, last, [d for d, _l in DAYS], TODAY)

    def test_the_three_sides(self):
        rows = self.rows(
            line("s1", "NG1", "2145550001", "Posted", D(11, 23), D(11, 23)),         # SaraPlus only
            line("s2", "NG2", "2145550002", "Disconnected", D(11, 11), D(11, 30)),   # both
            line("s3", "NG3", "2145550003", "Disconnected", D(11, 16), D(11, 27)),   # Tableau only
            line("s4", "NG3", "2145550003", "Posted", D(11, 16), D(11, 16)))         # alive in both
        self.assertEqual([r["side"] for r in rows], ["SARAPLUS ONLY", "TABLEAU ONLY", "BOTH"])
        a = rows[0]
        self.assertEqual((a["since"], a["before"], a["falloff"], a["days_left"]),
                         (D(12, 2), D(11, 30), D(12, 23), 13))
        self.assertIsNone(rows[1]["since"])
        self.assertEqual(rows[2]["days_left"], 1)

    def test_a_line_counts_once_and_text_has_no_number(self):
        one = line("s1", "NG1", "2145550001", "Posted", D(11, 23), D(11, 23))
        rows = self.rows(one, dict(one))
        self.assertEqual(len(rows), 1)
        text = SL.line_text(rows[0])
        self.assertNotIn("2145550001", text)
        self.assertIn("SaraPlus Disconnected since 12/02 (not yet on 11/30)", text)
        self.assertIn("Tableau Posted 11/23", text)
        self.assertIn("falls off after 12/23 (13 days left)", text)
        self.assertIn("11/21 Shipped > 11/30 Active > 12/02 Disconnected, last on the feed 12/10", text)

    def test_summary_counts_the_window_only(self):
        rows = self.rows(line("s1", "NG1", "2145550001", "Posted", D(11, 23), D(11, 23)),
                         line("s2", "NG2", "2145550002", "Disconnected", D(11, 9), D(11, 11)))   # 31 days old
        self.assertEqual(SL.summary(rows), ["SARAPLUS ONLY, 0-30 day: 1 line(s) (Non-BYOD 1)",
                                            "TABLEAU ONLY, 0-30 day: 0 line(s)", "BOTH, 0-30 day: 0 line(s)"])
        self.assertIn("fell off 12/09", SL.line_text(rows[1]))

    def test_never_posted(self):
        r = self.rows(line("s1", "NG1", "2145550001", "", None, None))[0]
        self.assertIn("no activation date", SL.line_text(r))
        self.assertIn("Tableau (blank) -", SL.line_text(r))


if __name__ == "__main__":
    unittest.main()
