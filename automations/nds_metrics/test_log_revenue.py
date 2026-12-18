"""Offline: NDS revenue off the order log (log_revenue), each rule as the 10/25 - 12/6 deposits paid it."""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics import line_revenue as LR
from automations.nds_metrics import log_revenue as LOG
from automations.nds_metrics import revenue_extras as RX
from automations.nds_metrics.run import Cols
from automations.nds_metrics.test_line_revenue import RATES as _R

RATES = dict(_R, addons=dict(_R["addons"], next_up=15, oof_bundle_with_internet_air=25))
THU = dt.date(2026, 12, 10)          # last = 11/30 - 12/6, this = 12/7 - 12/13
HDR = ["Rep", "Customer Name", "sp.Order Date (copy)", "sp.SPM Number", "Product Type (Broken Out)", "DTR Status", "Status Date",
       "DTR Active Date", "cl.DD Date", "spe.TN Type", "spe.Wireless Type 2", "Device Description", "Package",
       "Wireless Installment Plan", "IF/OOF", "Auto Bill Pay", "Rep Tier Bonus Status"]
COLS = Cols(HDR)
NEW, OWN = "iPhone 18 Pro - 256GB - Black", "XT2215-1"


def line(rep="Roseanna Jurado", act="12/1/26", sold="11/28/2026", spm="S1", status="Posted", sdate="", dd="", tn="port", wt="Phone",
         dev=NEW, pack="AT&T Value 2.0", wip="Next36 w/o Next Up", fp="OOF", abp="N", tier="0", prod="WIRELESS", cust="JANE D"):
    return [rep, cust, sold, spm, prod, status, sdate, act, dd, tn, wt, dev, pack, wip, fp, abp, tier]


def posted(rows, today=THU, which="last", **kw):
    return LOG.compute(COLS, rows, today, rates=RATES, double_days=[], **kw)["tables"][which]["totals"]["posted"]


class Price(unittest.TestCase):
    def test_base_and_add_ons(self):
        self.assertEqual(posted([line()]), 213)
        self.assertEqual(posted([line(dev=OWN, wip="BYOD")]), 188)
        self.assertEqual(posted([line(fp="IF")]), 193)
        self.assertEqual(posted([line(pack="AT&T Premium 2.0", wip="Next36 w/ Next Up Anytime", tier="50")]), 213 + 15 + 15 + 50)
        self.assertEqual(posted([line(pack="AT&T Extra 2.0", dev=OWN, fp="IF")]), 168 + 10)
        self.assertEqual(posted([line(tn="upgrade", pack="AT&T Premium 2.0", tier="50")]), 30)         # nothing on top
        self.assertEqual(posted([line(tier="DNQ")]), 213)

    def test_tablets_and_watches(self):
        self.assertEqual(posted([line(wt="Tablet", tn="new", dev="Galaxy Tab S10 FE 5G -128GB")]), 25)
        self.assertEqual(posted([line(wt="Wearable", tn="new", dev="Watch SE 3 GPS + Cellular 44mm - 6")]), 25)
        for dev in ("SM-L325U", "Watch Ultra 3 A", "iPad (A16) A335"):                                  # the customer's own
            self.assertEqual(posted([line(wt="Wearable", tn="new", dev=dev)]), 0, dev)
        self.assertEqual(posted([line(wt="Hotspot / Router", tn="new", dev="GoLink 5G Hotspot - 32GB - Onyx Black")]), 0)

    def test_air_and_its_bundle(self):
        air = dict(prod="AIR", tn="", wt="", dev="", pack="AT&T Internet Air", wip="", fp="IF", abp="Y")
        self.assertEqual(posted([line(sold="11/2/2026", act="12/1/26", spm="A", **air)]), 123)
        self.assertEqual(posted([line(sold="11/28/2026", act="12/1/26", spm="A", **air)]), 113)
        both = [line(spm="A", act="12/1/26", **air), line(spm="A"), line(spm="A", fp="IF"), line(spm="B")]
        self.assertEqual(posted(both), 113 + (213 + 25) + 193 + 213)


class Dnq(unittest.TestCase):
    """Carlos 12/10: "If rep is dnq then yes, we should remove it" -- the week Smart Circle has not stamped yet."""

    def rows(self, gone):
        # 20 phones activated in the 30 days before the week of 12/7, `gone` of them disconnected by Saturday 12/5
        old = [line(act="11/20/26", sold="11/17/2026", spm="O%d" % i, status="Disconnected" if i < gone else "Posted",
                    sdate="12/4/2026" if i < gone else "") for i in range(20)]
        new = [line(act="12/9/26", sold="12/7/2026", spm="N%d" % i, tier="") for i in range(4)]     # 4 orders: Tier 1, $30
        return old + new

    def test_the_rule_holds_the_week_in_progress(self):
        self.assertEqual(posted(self.rows(1), which="this"), 4 * (213 + 30))        # 1 of 20 = 5%: fine
        self.assertEqual(posted(self.rows(2), which="this"), 4 * 213)               # 2 of 20 = 10%: DNQ
        stamped = self.rows(2)
        for r in stamped[-4:]:
            r[HDR.index("Rep Tier Bonus Status")] = "30"                            # Smart Circle's stamp wins
        self.assertEqual(posted(stamped, which="this"), 4 * (213 + 30))


class Counts(unittest.TestCase):
    """The Activation Report over the $ table: the same lines, counted."""

    def tables(self, rows, **kw):
        return LOG.count_tables(LOG.compute(COLS, rows, THU, rates=RATES, double_days=[], **kw))

    def test_the_deposits_weeks_one_per_line(self):
        rows = [line(act="11/30/26"), line(act="12/6/26"), line(act="12/7/26"), line(act="11/29/26"),
                line(act="", status="Shipped"), line(rep="ANAIRT TRIANA", act="", status="Shipped")]
        t = self.tables(rows)
        self.assertEqual([t["last"]["label"], t["this"]["label"]], ["WE 12.6: 11.30 - 12.6", "WE 12.13: 12.7 - 12.13"])
        self.assertEqual(t["last"]["rows"], [{"rep": "Roseanna Jurado", "posted": 2, "pending": 1, "canceled": 0},
                                             {"rep": "Anairt Triana", "posted": 0, "pending": 1, "canceled": 0}])
        self.assertEqual(t["this"]["totals"], {"posted": 1, "pending": 2, "canceled": 0})

    def test_gone_lines_sit_in_the_week_they_died(self):
        rows = [line(act="12/1/26", status="Disconnected", sdate="12/8/2026"),       # paid last week, gone this week
                line(act="12/1/26", status="Disconnected", sdate="12/3/2026"),       # same week: never paid
                line(act="", status="Canceled", sdate="12/9/2026")]
        t = self.tables(rows)
        self.assertEqual(t["last"]["totals"], {"posted": 1, "pending": 0, "canceled": 1})
        self.assertEqual(t["this"]["totals"], {"posted": 0, "pending": 0, "canceled": 2})

    def test_only_lines_the_deposit_pays(self):
        rows = [line(), line(wt="Wearable", tn="new", dev="SM-L325U"), line(wt="Tablet", tn="new", dev="Galaxy Tab S10 FE 5G -128GB"),
                line(tn="upgrade")]
        self.assertEqual(self.tables(rows)["last"]["totals"]["posted"], 3)            # not the customer's own watch
        plan = {"S1": {"sold": "1", "plan": "Protect Advantage", "customer": "JANE D", "status": "Active"}}
        self.assertEqual(self.tables([line()], protect=plan)["last"]["totals"]["posted"], 1)


class Weeks(unittest.TestCase):
    def test_att_day_decides_the_week(self):
        rows = [line(act="11/30/26"), line(act="12/6/26"), line(act="12/7/26"), line(act="11/29/26")]
        self.assertEqual((posted(rows), posted(rows, which="this")), (426, 213))

    def test_same_week_disconnect_never_pays_a_later_one_does(self):
        gone = line(act="12/1/26", status="Disconnected", sdate="12/4/2026")
        later = line(act="12/1/26", status="Disconnected", sdate="12/8/2026", pack="AT&T Extra 2.0")
        t = LOG.compute(COLS, [gone, later], THU, rates=RATES, double_days=[])["tables"]
        self.assertEqual((t["last"]["totals"]["posted"], t["last"]["totals"]["canceled"], t["this"]["totals"]["canceled"]), (223, 213, 213))

    def test_the_deposit_that_paid_it_wins(self):
        self.assertEqual(LOG.pay_day(dt.date(2026, 11, 8), dt.date(2026, 11, 15), 213, set()), dt.date(2026, 11, 15))
        self.assertEqual(LOG.pay_day(dt.date(2026, 11, 14), dt.date(2026, 11, 15), 213, set()), dt.date(2026, 11, 14))
        self.assertEqual(LOG.pay_day(None, dt.date(2026, 12, 6), 213, set()), dt.date(2026, 12, 6))     # paid, no day anywhere
        # its week's deposit is in and skipped it: the next one
        in_ = {dt.date(2026, 12, 6)}
        self.assertEqual(LOG.pay_day(dt.date(2026, 12, 3), None, 213, in_), dt.date(2026, 12, 7))
        self.assertEqual(LOG.pay_day(dt.date(2026, 12, 3), None, 0, in_), dt.date(2026, 12, 3))         # an unpaid watch stays put
        self.assertIsNone(LOG.pay_day(None, None, 213, in_))

    def test_open_is_the_last_31_days(self):
        rows = [line(act="", status="Shipped", sold="11/20/2026"), line(act="", status="Confirmed", sold="10/20/2026"),
                line(act="", status="Canceled", sdate="12/2/2026", sold="11/20/2026")]
        t = LOG.compute(COLS, rows, THU, rates=RATES, double_days=[])["tables"]["last"]["totals"]
        self.assertEqual(t, {"posted": 0, "pending": 213, "canceled": 213})


class Reps(unittest.TestCase):
    def test_everyone_is_on_it_and_names_read_the_same(self):
        rows = [line(rep="ESMERALDA GONZALEZ"), line(rep="Elisa diaz-garcia", dev=OWN)]
        t = LOG.compute(COLS, rows, THU, rates=RATES, double_days=[])["tables"]["last"]
        self.assertEqual([(r["rep"], r["posted"]) for r in t["rows"]], [("Esmeralda Gonzalez", 213), ("Elisa Diaz-Garcia", 188)])

    def test_the_tier_is_the_logins_not_the_sellers(self):
        # four orders rung under Esmeralda this sale week, one of them Eduardo's: SCI has no status yet
        logins = [line(rep="Esmeralda Gonzalez", spm="S%d" % i, sold="12/7/2026", act="12/8/26", tier="") for i in range(4)]
        moved = [list(r) for r in logins]
        moved[0][0] = "Eduardo Alvarez"
        res = LOG.compute(COLS, moved, THU, rates=RATES, double_days=[], logins=logins)
        self.assertEqual({r["rep"]: r["posted"] for r in res["tables"]["this"]["rows"]},
                         {"Esmeralda Gonzalez": 3 * 243, "Eduardo Alvarez": 243})

    def test_lines_activated_column_reads_it(self):
        res = LOG.compute(COLS, [line(act="12/8/26"), line(act="12/9/26", pack="AT&T Extra 2.0")], THU, rates=RATES, double_days=[])
        self.assertEqual(RX.activated_this_week(res), {"Roseanna Jurado": (2, 436.0)})

    def test_protect_rides_the_first_activated_line(self):
        pr = {"s1": {"sold": "1", "plan": "Protect Advantage for 1"}, "gone": {"sold": "1", "plan": "x"}}
        self.assertEqual(posted([line(spm="S1"), line(spm="S1", act="12/8/26")], protect=pr), 213 + 15)


class DoubleTierFloor(unittest.TestCase):
    """Carlos 12/17: "Tableau may not reflect it right away early in the morning, but any sales made today was
    technically double tiers" -- in a week holding a double-tier day, a stamp SCI has not caught up on never
    undercounts a line no deposit has paid yet."""
    WED = dt.date(2026, 12, 9)                         # the double day, in the week of 12/7 - 12/13

    def test_tier_dollars(self):
        mon = LR.tier_week(self.WED)
        counts = {("Rep One", mon): 5}                  # 3 orders + 1 on the double day = 5: Tier 2, $50
        fw = LOG.floor_weeks_of(["2026-12-09"])
        self.assertEqual(fw, {mon})
        self.assertEqual(LOG.tier_dollars("30", "Rep One", self.WED, counts, RATES, floor_weeks=fw), 50.0)
        self.assertEqual(LOG.tier_dollars("30", "Rep One", self.WED, counts, RATES), 30.0)          # no double day: SCI's
        self.assertEqual(LOG.tier_dollars("110", "Rep One", self.WED, counts, RATES, floor_weeks=fw), 110.0)   # never lowered
        self.assertEqual(LOG.tier_dollars("DNQ", "Rep One", self.WED, counts, RATES, floor_weeks=fw), 0.0)
        self.assertEqual(LOG.tier_dollars("30", "Rep One", self.WED, counts, RATES,
                                          dnq={("Rep One", mon): "churn"}, floor_weeks=fw), 30.0)
        self.assertEqual(LOG.tier_dollars("", "Rep One", self.WED, counts, RATES, floor_weeks=fw), 50.0)
        self.assertEqual(LOG.floor_weeks_of(["not a day", "2026-12-17"]), {dt.date(2026, 12, 14)})

    def test_only_lines_no_deposit_has_paid(self):
        def rows(dd=""):
            out = [line(spm="S%d" % i, sold="12/8/2026", act="12/9/26", tier="30", dd=dd) for i in range(3)]
            return out + [line(spm="S3", sold="12/9/2026", act="12/9/26", tier="30", dd=dd)]

        def this_week(rs, days):
            return LOG.compute(COLS, rs, THU, rates=RATES, double_days=days)["tables"]["this"]["totals"]["posted"]
        self.assertEqual(this_week(rows(), []), 4 * (213 + 30))                    # SCI's stamp
        self.assertEqual(this_week(rows(), ["2026-12-09"]), 4 * (213 + 50))        # 3 + 2 = 5 orders: Tier 2
        self.assertEqual(this_week(rows(dd="12/13/26"), ["2026-12-09"]), 4 * (213 + 30))   # paid: what the deposit paid


class Deposit(unittest.TestCase):
    def test_parts(self):
        hdr = ["Week Ending", "Rep Name", "Total $ to ICD", "Campaign", "Product", "Commission Type", "Category"]
        rows = [["12.6", "ANAIRT TRIANA", "$213.00", "RES-ATT-OOF", "Port Line", "Base", "WIRELESS"],
                ["12.6", "ANAIRT TRIANA", "$50.00", "RES-ATT-OOF", "Tier Volume Bonus", "Campaign", "Volume Bonus"],
                ["12.6", "ANAIRT TRIANA", "$15.00", "RES-ATT-OOF", "Next Up", "Add On", "WIRELESS"],
                ["12.6", "ANAIRT TRIANA", "$10.00", "RES-ATT-OOF", "AT&T Unlimited Extra", "Add On", "WIRELESS"],
                ["12.6", "ANAIRT TRIANA", "-$213.00", "RES-ATT-OOF", "Port Line", "Base", "WIRELESS"],
                ["12.6", "X", "$99.00", "ATT B2B", "Port Line", "Base", "WIRELESS"]]
        d = LOG.deposit_parts([hdr] + rows)["12.6"]
        self.assertEqual(dict(d["parts"]), {"base": 213, "tier": 50, "nextup": 15, "plan": 10, "chargeback": -213})
        self.assertEqual((d["lines"], d["reps"]["Anairt Triana"]), (1, 75))


class Fallback(unittest.TestCase):
    """line_revenue.prepare: the order log first, SaraPlus's count when it can't be read."""
    SARA = {"tables": {w: {"label": w, "rows": [], "totals": {"posted": 1, "pending": 0, "canceled": 0}} for w in ("last", "this")},
            "detail": [], "stats": {}, "double_days": ["2026-11-27"], "feed_date": None, "pulled_at": None}

    def run_it(self, tableau, soh=("ix", [], None)):
        with mock.patch.object(LR, "prepare_sara", lambda *_a, **_k: dict(self.SARA)), \
                mock.patch.object(LR, "load_protect", lambda *_a, **_k: {}):
            return LR.prepare(soh, THU, log=lambda *_a: None, tableau=tableau)

    def test_order_log_first(self):
        res = self.run_it((COLS, [line()]))
        self.assertEqual((res["source"], res["tables"]["last"]["totals"]["posted"]), ("log", 213))

    def test_saraplus_when_the_log_is_unreadable(self):
        self.assertNotIn("source", self.run_it((Cols(["Rep"]), [["x"]])))
        self.assertNotIn("source", self.run_it(None))


if __name__ == "__main__":
    unittest.main()
