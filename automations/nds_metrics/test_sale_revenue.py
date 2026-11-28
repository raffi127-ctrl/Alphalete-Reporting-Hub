"""nds_metrics.sale_revenue -- every rep's $ for the day, for the sales text; no IO."""
import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import line_revenue as LR
from automations.nds_metrics import sale_revenue as SR

RATES = {
    "wireless": {"port_nonbyod": {"OOF": 213, "INFP": 193},
                 "port_byod": {"OOF": 188, "INFP": 168},
                 "new_line": 25, "upgrade_voice": 30,
                 "tablet_wearable_nonbyod": 25},
    "addons": {"unlimited_premium": 15, "unlimited_extra": 10},
    "internet_air": {"activation": 93, "auto_bill_pay_bonus": 30},
}
FRI = dt.date(2026, 11, 27)


def ln(oid, idx, rep="ANAIRT TRIANA", lt="Port", dtype="Smartphone",
       plan="AT&T Premium 2.0", st="Pending Shipment", date="11/27/2026"):
    """One line as line_revenue.parse_feed hands it over."""
    return {"order_id": oid, "customer": "MIKE MCGINN", "order_date": date,
            "salesperson": rep, "order_status": "", "line_idx": str(idx),
            "line_type": lt, "device_type": dtype, "tn": "81793966%02d" % idx,
            "device": "", "plan": plan, "line_status": st, "ship_date": "",
            "delivered": "", "port_status": ""}


ANAIRT = [ln("DSI164", i) for i in range(1, 7)]


class Pricing(unittest.TestCase):
    def test_six_new_phone_ports_on_premium_is_1368(self):
        # Anairt's 11/27 order: 6 x ($213 port + $15 Premium), out of footprint
        p = SR.price(ANAIRT, RATES)
        self.assertEqual(p["total"], 1368)
        self.assertEqual(SR.describe(p), "6 new phones · Premium")

    def test_in_footprint_prices_193_and_168(self):
        # Carlos 11/28: knocks on Raf's Ownerville -> in footprint. 6 x ($193 + $15) = $1,248
        self.assertEqual(SR.price(ANAIRT, RATES, infp=True)["total"], 1248)
        byod = [ln("D9", 1, dtype="BYOD", plan="AT&T Extra 2.0")]
        self.assertEqual(SR.price(byod, RATES, infp=True)["total"], 168 + 10)
        self.assertEqual(SR.price(byod, RATES)["total"], 188 + 10)

    def test_mixed_order_prices_like_the_board(self):
        order = [ln("D1", 1), ln("D1", 2),
                 ln("D1", 3, dtype="BYOD", plan="AT&T Extra 2.0"),
                 ln("D1", 4, lt="New", plan="AT&T Value 2.0"),
                 ln("D1", 5, st="Cancelled")]
        p = SR.price(order, RATES)
        # 2 x (213 + 15) + (188 + 10) + 25; the cancelled line is $0
        self.assertEqual(p["total"], 2 * 228 + 198 + 25)
        self.assertEqual(p["cancelled"], 1)
        self.assertEqual(SR.describe(p), "2 new phones · 1 BYOD · 1 new number · 2 Premium · 1 Extra")

    def test_upgrade_and_tablet_words(self):
        p = SR.price([ln("D2", 1, lt="Upgrade", plan=""), ln("D2", 2, lt="Tablet", dtype="Tablet", plan="")], RATES)
        self.assertEqual(p["total"], 30 + 25)
        self.assertEqual(SR.describe(p), "1 upgrade · 1 tablet/watch")

    def test_the_plan_add_on_rides_port_lines_only(self):
        # the deposit's rule (Carlos 11/20): an upgrade on Premium is $30 and nothing else
        p = SR.price([ln("D4", 1), ln("D4", 2, lt="Upgrade"), ln("D4", 3, lt="New")], RATES)
        self.assertEqual(p["total"], (213 + 15) + 30 + 25)
        self.assertEqual(SR.describe(p), "1 new phone · 1 new number · 1 upgrade · Premium")

    def test_only_that_days_orders(self):
        lines = ANAIRT + [ln("OLD", 1, date="11/26/2026")]
        self.assertEqual(list(SR.order_groups(lines, FRI)), ["DSI164"])


STEF = "STEFANY MICHELLE ZALDIVAR JUSTINIANO"


class Totals(unittest.TestCase):
    def groups(self):
        return SR.order_groups(ANAIRT + [ln("DSI165", 1, rep=STEF, plan="AT&T Extra 2.0"),
                                         ln("DSI165", 2, rep=STEF, lt="Upgrade", plan=""),
                                         ln("DSI166", 1, rep=STEF, st="Cancelled")], FRI)

    def test_per_login_at_its_footprint(self):
        fp = {"ANAIRT TRIANA": "IF"}
        got = SR.login_totals(self.groups(), lambda login: fp.get(login, "OOF"), RATES)
        self.assertEqual(got["ANAIRT TRIANA"], {"fp": "IF", "phones": 6, "total": 1248.0, "orders": 1, "lines": 6})
        # Stefany: a port on Extra (213 + 10) + an upgrade 30; the all-cancelled order is not one
        self.assertEqual(got[STEF], {"fp": "OOF", "phones": 1, "total": 253.0, "orders": 1, "lines": 2})

    def test_the_tab_block(self):
        totals = SR.login_totals(self.groups(), lambda login: "OOF", RATES)
        now = dt.datetime(2026, 11, 27, 18, 5)
        vals = SR.tab_values(FRI, totals, {"CINTHYA REYES": "IF", "anairt triana": "OOF"}, RATES, now)
        self.assertEqual(vals[0], SR.HEADER)
        self.assertEqual(vals[1], ["2026-11-27", "ANAIRT TRIANA", "OOF", 6, 1368, 1, 213, 93, "2026-11-27T18:05:00"])
        self.assertEqual(vals[2][:7], ["2026-11-27", STEF, "OOF", 1, 253, 1, 213])
        # a relay login with no order yet carries its footprint (an already-priced one is not doubled)
        self.assertEqual(vals[3][:7], ["2026-11-27", "CINTHYA REYES", "IF", 0, 0, 0, 193])
        self.assertEqual(vals[4][:7], ["2026-11-27", "*", "OOF", 0, 0, 0, 213])
        self.assertEqual(len(vals), SR.TAB_ROWS)
        self.assertEqual(vals[-1], [""] * len(SR.HEADER))


class Names(unittest.TestCase):
    def test_esmeraldas_login_is_jacob(self):
        # the shout-outs' standing swap (rep_names.SOLD_UNDER_FROM, 11/25)
        self.assertEqual(SR.seller("ESMERALDA RAMIREZ", FRI), "Jacob Ortega")
        self.assertEqual(SR.seller("ANAIRT TRIANA", FRI), "ANAIRT TRIANA")


class Clock(unittest.TestCase):
    def test_hours(self):
        at = lambda h, m: dt.datetime(2026, 11, 28, h, m)  # noqa: E731
        self.assertIsNone(SR.sale_day(at(9, 59)))
        self.assertEqual(SR.sale_day(at(10, 0)), dt.date(2026, 11, 28))
        self.assertEqual(SR.sale_day(at(23, 59)), dt.date(2026, 11, 28))
        self.assertEqual(SR.sale_day(at(0, 10)), dt.date(2026, 11, 27))   # an 11:58pm sale still counts
        self.assertIsNone(SR.sale_day(at(0, 21)))


class Check(unittest.TestCase):
    def setUp(self):
        self.feed = []
        self.written = []
        for target, value in ((LR, ("sow_rates", lambda: RATES)),
                              (LR, ("parse_feed", lambda data: list(self.feed))),
                              (SR, ("_board_rows", lambda: None)),
                              (SR, ("relay_logins", lambda day: ["ANAIRT TRIANA", "CINTHYA REYES"]))):
            pt = mock.patch.object(target, value[0], value[1])
            pt.start()
            self.addCleanup(pt.stop)
        from automations.nds_metrics import footprint as F
        pt = mock.patch.object(F, "today_footprints", lambda day, rows, log=print: {"name:cinthya reyes": "IF"})
        pt.start()
        self.addCleanup(pt.stop)

    def run_at(self, h, m, **kw):
        logs = []
        SR.check(dt.datetime(2026, 11, 27, h, m), pull=lambda day: b"", log=logs.append,
                 write=lambda vals, log=print: self.written.append(vals), **kw)
        return logs

    def test_publish_writes_the_whole_day(self):
        self.feed = list(ANAIRT) + [ln("DSI170", 1, rep="CINTHYA REYES")]
        self.run_at(21, 55, publish=True)
        vals = self.written[-1]
        by = {r[1]: r for r in vals[1:] if r[1]}
        self.assertEqual(by["ANAIRT TRIANA"][2:5], ["OOF", 6, 1368])
        self.assertEqual(by["CINTHYA REYES"][2:5], ["IF", 1, 208])          # $193 + $15 Premium
        self.assertIn("*", by)

    def test_dry_run_writes_nothing(self):
        self.feed = list(ANAIRT)
        logs = self.run_at(10, 5)
        self.assertEqual(self.written, [])
        self.assertTrue(any("DRY RUN" in l for l in logs))
        self.assertTrue(any("ANAIRT TRIANA" in l and "$1,368" in l for l in logs))

    def test_outside_hours_pulls_nothing(self):
        pulled = []
        SR.check(dt.datetime(2026, 11, 27, 8, 0), publish=True, pull=lambda d: pulled.append(d) or b"",
                 log=lambda *_: None, write=lambda vals, log=print: self.written.append(vals))
        self.assertEqual((pulled, self.written), ([], []))

    def test_post_is_gone(self):
        with mock.patch("sys.stdout"):
            self.assertEqual(SR.main(["--post"]), 2)


class Profile(unittest.TestCase):
    def test_busy_only_while_the_lock_owner_lives(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertFalse(SR.profile_busy(Path(d)))
            os.symlink("lucy2-%d" % os.getpid(), os.path.join(d, "SingletonLock"))
            self.assertTrue(SR.profile_busy(Path(d)))
        with tempfile.TemporaryDirectory() as d:
            os.symlink("lucy2-999999", os.path.join(d, "SingletonLock"))
            self.assertFalse(SR.profile_busy(Path(d)))

    def test_own_feed_copy_is_not_a_morning_feed(self):
        # the revenue board replays every nds_wireless_<date>.html as a morning pull
        self.assertIsNone(LR.FEED_RE.match(SR.FEED.name))


if __name__ == "__main__":
    unittest.main()
