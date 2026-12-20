# -*- coding: utf-8 -*-
"""NDS Revenue Board extras (Carlos 2026-11-15): tier chip, lines activated
($), port lines on the badge, the two cards, sales per rep.

  python -m unittest automations.nds_metrics.test_revenue_extras
"""
import datetime as dt
import unittest

from automations.nds_metrics import revenue_extras as RX
from automations.nds_metrics import run as R

BANDS = [(4, 30.0), (5, 50.0), (7, 75.0), (9, 110.0)]


class OneAway(unittest.TestCase):
    def test_the_row_lights_up_one_order_short_of_a_tier(self):
        bands = [(4, 30.0), (5, 50.0), (7, 75.0), (9, 110.0)]
        self.assertEqual([n for n in range(0, 14) if RX.one_away(n, bands)], [3, 4, 6, 8])
        for n in range(0, 14):          # the same reps whose tier cell says "+1"
            self.assertEqual(RX.one_away(n, bands), any(c["cls"] == "one" for c in RX.row_extras(n, n, None, bands)[0]))


class Chip(unittest.TestCase):
    def test_tier_names(self):
        self.assertEqual([RX.tier_name(n, BANDS) for n in (0, 3, 4, 5, 6, 7, 8, 9, 12)],
                         ["—", "—", "T1", "T2", "T2", "T3", "T3", "T4", "T4"])

    def test_badge_carries_the_port_lines(self):
        self.assertEqual(RX.rep_badge(5, 23), "5 orders · 23 port lines")
        self.assertEqual(RX.rep_badge(1, 1), "1 order · 1 port line")


class Row(unittest.TestCase):
    def test_lines_activated_replaces_the_port_lines_cell(self):
        cells, badge, tier = RX.row_extras(4, 13, (12, 2556.0), BANDS)
        self.assertEqual([c["text"] for c in cells],
                         ["12 ($2,556)", "✓ $390 now", "+1 → $700", "+3 → $1,200", "+5 → $1,980"])
        self.assertEqual(cells[0]["cls"], "ct")
        self.assertEqual(badge, "4 orders · 13 port lines")
        self.assertEqual(tier, "T1")

    def test_blank_zero_and_dollars_only(self):
        self.assertEqual(RX.activated_cell(None)["text"], "")        # source unreadable
        self.assertEqual(RX.activated_cell((0, 0.0))["text"], "0")
        self.assertEqual(RX.activated_cell((0, 93.0))["text"], "0 ($93)")   # Air only


class Activated(unittest.TestCase):
    RES = {"detail": [
        {"rep": "Ana Lopez", "line": "1", "bucket": "posted_this"},
        {"rep": "Ana Lopez", "line": "2", "bucket": "posted_this+can"},   # activated, died later: still activated
        {"rep": "Ana Lopez", "line": "3", "bucket": "posted_last"},
        {"rep": "Ana Lopez", "line": "4", "bucket": "open"},
        {"rep": "Ana Lopez", "line": "AIR", "bucket": "posted_this"},     # an install, not a line
        {"rep": "Ana Lopez", "line": "PROTECT", "bucket": "posted_this"},
        {"rep": "Ben Diaz", "line": "(order)", "bucket": "posted_this"},  # order-level: $ only
    ], "tables": {"this": {"rows": [{"rep": "Ana Lopez", "posted": 621},
                                    {"rep": "Ben Diaz", "posted": 213}]}}}

    def test_counts_wireless_lines_and_takes_the_table_dollars(self):
        self.assertEqual(RX.activated_this_week(self.RES),
                         {"Ana Lopez": (2, 621.0), "Ben Diaz": (0, 213.0)})

    def test_board_rep_matched_by_name(self):
        act = RX.activated_this_week(self.RES)
        self.assertEqual(RX.activated_for("Ana Maria Lopez", act), (2, 621.0))   # middle name on Tableau
        self.assertEqual(RX.activated_for("Ben Diaz", act), (0, 213.0))
        self.assertEqual(RX.activated_for("Cara Diaz", act), (0, 0.0))           # nothing activated
        self.assertIsNone(RX.activated_for("Cara Diaz", None))                   # source missing


STEF = "Stefany Michelle Zaldivar Justiniano"
YAHIR_RULES = [{"to": "Yahir Uriel Lopez", "from": ["stefany", "zaldivar"], "start": None, "end": None,
                "customer": ["maria", "ruiz", "de", "hernandez"], "date": None, "why": "tab row 11"},
               {"to": "Yahir Uriel Lopez", "from": ["stefany", "zaldivar"], "start": None, "end": None,
                "customer": ["felix", "antonio", "rodriguez", "betances"], "date": None, "why": "tab row 12"}]


class SoldUnder(unittest.TestCase):
    """Carlos 11/28: "Maria R. sold on 11/25, and Felix sold yesterday, belongs to Yahir. Can you get
    that changed on the revenue sales board" -- both orders were rung under Stefany's login."""
    RES = {"detail": [
        {"rep": STEF, "customer": "Maria Ruiz De Hernandez", "order_date": "11/25/2026", "line": "1",
         "bucket": "posted_this", "base": 168.0, "addon": 10.0, "tier": 50.0, "bundle": 0.0},
        {"rep": STEF, "customer": "Maria Ruiz De Hernandez", "order_date": "11/25/2026", "line": "3",
         "bucket": "posted_this", "base": 168.0, "addon": 10.0, "tier": 50.0, "bundle": 0.0},
        {"rep": STEF, "customer": "Maria Ruiz De Hernandez", "order_date": "11/25/2026", "line": "2",
         "bucket": "open", "base": 213.0, "addon": 10.0, "tier": 0.0, "bundle": 0.0},   # shipped: not activated
        {"rep": STEF, "customer": "Daniela Lopez", "order_date": "11/24/2026", "line": "1",
         "bucket": "posted_this", "base": 213.0, "addon": 10.0, "tier": 50.0, "bundle": 0.0},   # her own
        {"rep": "Yahir Lopez", "customer": "Daniel Santacruz", "order_date": "11/23/2026", "line": "3",
         "bucket": "posted_this", "base": 188.0, "addon": 10.0, "tier": 0.0, "bundle": 0.0},
    ], "tables": {"this": {"rows": [{"rep": STEF, "posted": 729}, {"rep": "Yahir Lopez", "posted": 198}]}}}

    def test_activated_lines_and_dollars_follow_the_real_seller(self):
        self.assertEqual(RX.activated_this_week(self.RES), {STEF: (3, 729.0), "Yahir Lopez": (1, 198.0)})
        logs = []
        act = RX.activated_this_week(self.RES, rules=YAHIR_RULES, log=logs.append)
        self.assertEqual(act, {STEF: (1, 273.0), "Yahir Lopez": (3, 654.0)})    # filed under SaraPlus's spelling
        self.assertEqual(RX.activated_for("Yahir Uriel Lopez", act), (3, 654.0))
        self.assertEqual(RX.activated_for("Stefany Zaldivar", act), (1, 273.0))
        self.assertEqual(logs, ["[nds] revenue board: lines activated -- 2 moved %s -> Yahir Lopez (sold under)" % STEF])

    def test_a_seller_with_nothing_of_their_own_gets_the_rules_name(self):
        res = {"detail": self.RES["detail"][:2], "tables": {"this": {"rows": [{"rep": STEF, "posted": 456}]}}}
        act = RX.activated_this_week(res, rules=YAHIR_RULES)
        self.assertEqual(act, {STEF: (0, 0.0), "Yahir Uriel Lopez": (2, 456.0)})

    def test_no_rules_no_change(self):
        self.assertEqual(RX.activated_this_week(self.RES, rules=[]), RX.activated_this_week(self.RES))

    def test_board_lines_move_to_the_real_seller(self):
        from unittest import mock
        cols = R.Cols(["Rep", "Order Date", "Customer Name"])
        crew = [[STEF, "11/25/2026", "MARIA R"], [STEF, "11/27/2026", "DANIELA L"],
                [STEF, "11/27/2026", "FELIX ANTONIO R"], ["Yahir Uriel Lopez", "11/23/2026", "DANIEL S"]]
        owner = crew + [["Off Roster", "11/24/2026", "MARIA R"]]
        logs = []
        with mock.patch("automations.nds_metrics.rep_order_log.sold_under_rules", lambda log=print: YAHIR_RULES):
            c2, l2, rules = R.sold_under_lines(cols, crew, owner, log=logs.append)
        self.assertEqual([r[0] for r in c2], ["Yahir Uriel Lopez", STEF, "Yahir Uriel Lopez", "Yahir Uriel Lopez"])
        self.assertEqual([r[0] for r in l2][-1], "Off Roster")                  # another login's Maria R stays
        self.assertEqual(crew[0][0], STEF)                                       # the caller's rows untouched
        self.assertIs(rules, YAHIR_RULES)
        self.assertEqual(logs, ["[nds] revenue board: sold under -- 2 line(s) %s -> Yahir Uriel Lopez" % STEF])
        with mock.patch("automations.nds_metrics.rep_order_log.sold_under_rules", lambda log=print: []):
            self.assertEqual(R.sold_under_lines(cols, crew, owner, log=logs.append), (crew, owner, []))

    def test_an_unreadable_list_keeps_the_logins(self):
        from unittest import mock
        cols = R.Cols(["Rep", "Order Date", "Customer Name"])
        crew = [[STEF, "11/25/2026", "MARIA R"]]
        logs = []

        def boom(log=print):
            raise RuntimeError("quota")
        with mock.patch("automations.nds_metrics.rep_order_log.sold_under_rules", boom):
            self.assertEqual(R.sold_under_lines(cols, crew, crew, log=logs.append), (crew, crew, []))
        self.assertTrue(logs[0].startswith("[nds] revenue board: NOTE sold-under moves not applied (RuntimeError"))


class Cards(unittest.TestCase):
    def test_weeks_boxes_oldest_first_with_bands(self):
        rows = [{"we": dt.date(2026, 10, 25), "rate": 0.772, "lines": 92},
                {"we": dt.date(2026, 11, 1), "rate": 0.69, "lines": 103},
                {"we": dt.date(2026, 11, 8), "rate": 0.55, "lines": 126},
                {"we": dt.date(2026, 11, 15), "rate": 0.0, "lines": 0}]
        html = RX.weeks_card(rows)
        green, yellow, red, grey = (RX._BOX[k][0] for k in ("Green", "Yellow", "Red", "Grey"))
        self.assertIn('>WE 10/25</div><div style="font-size:19px;font-weight:800">77%</div>', html)
        self.assertLess(html.index("10/25"), html.index("11/8"))
        boxes = html.split('<div style="background:')[1:]
        self.assertEqual([b.split(";")[0] for b in boxes], [green, yellow, red, grey])   # 77 / 69 / 55 / no sales
        self.assertIn(">\u2014</div>", boxes[3])
        self.assertEqual(RX.weeks_card(None), "\u2014")

    def test_churn_coloured_by_the_sow_chart(self):
        self.assertEqual([RX.churn_color(p) for p in (0.0, 2.2, 2.21, 4.85, 4.86, 7.5, 7.51, 12.2)],
                         ["Green", "Green", "Green", "Green", "Yellow", "Yellow", "Red", "Red"])
        html = RX.churn_card({"act": 115, "disc": 14, "pend": 9})
        self.assertTrue(html.startswith('<span style="color:#b3261e">12.2%</span> '))
        self.assertIn("14 of 115 activated in the last 30 days", html)
        self.assertIn('color:#1e7d32">4.2%', RX.churn_card({"act": 71, "disc": 3}))
        self.assertEqual(RX.churn_card({"act": 0, "disc": 0}), "\u2014")
        self.assertEqual(RX.churn_card(None), "\u2014")

    def test_the_churn_card_counts_scis_own_export(self):
        """12/10: the SaraPlus-filled file made the card disagree with the
        NDS CHURN tab; it reads the untouched copy when there is one."""
        import pathlib
        import tempfile
        from unittest import mock
        day = dt.date(2026, 12, 10)
        with tempfile.TemporaryDirectory() as d:
            out = pathlib.Path(d)
            filled = out / "nds_orderlog_2026-12-10.csv"
            filled.write_text("filled")
            with mock.patch.object(RX, "OUT_DIR", out):
                self.assertEqual(RX.churn_export(day), filled)      # no fill that day: the daily file
                raw = out / "nds_raw_orderlog_2026-12-10.csv"
                raw.write_text("raw")
                self.assertEqual(RX.churn_export(day), raw)

    def test_mix_card_and_the_card_set(self):
        off = {"apps": 134, "byod": 39, "air": 3, "premium": 43, "extra": 71, "nextup": 1}
        html = RX.mix_card(off)
        for lab, pct in (("BYOD", "29%"), ("Air", "2%"), ("Premium", "32%"), ("Extra", "53%"), ("Next Up", "1%")):
            self.assertIn('>%s</div><div style="font-size:19px;font-weight:800">%s</div>' % (lab, pct), html)
        self.assertEqual(RX.mix_card({"apps": 0}), "\u2014")
        self.assertEqual([lab for lab, _v in RX.cards(None, None, off)],
                         ["ACTIVATION RATE BY WEEK-ENDING", "0\u201330 DAY CHURN \u00b7 WIRELESS NON-BYOD",
                          "APP MIX THIS WEEK"])

    def test_brand_header(self):
        self.assertTrue(RX.BRAND["title"].startswith("AT&amp;T<svg"))        # wordmark, globe, then the name
        self.assertTrue(RX.BRAND["title"].endswith("NDS Revenue Sales Board"))
        self.assertEqual((RX.BRAND["color"], RX.BRAND["fg"]), ("#000000", "#00a8e0"))   # black band, blue wording
        self.assertEqual(RX.BRAND["logo"], "")                               # nothing top-left

    def test_week_total_card_suffix(self):
        self.assertIn("\u00b7 19 reps \u00b7 7.1 sales / rep (134 apps)", RX.week_extra(19, 134))
        self.assertIn("\u00b7 1 rep \u00b7 0.0 sales / rep (0 apps)", RX.week_extra(1, 0))
        self.assertIn("\u00b7 0 reps \u00b7 \u2014 sales / rep (0 apps)", RX.week_extra(0, 0))

    def test_sales_per_rep_is_apps_per_rep(self):
        self.assertTrue(RX.reps_extra(19, 134).startswith(" <span"))    # rides after the count
        self.assertIn("7.1 sales per rep (134 apps this week)", RX.reps_extra(19, 134))
        self.assertIn("— sales per rep", RX.reps_extra(0, 0))


RATES = {"wireless": {"port_nonbyod": {"OOF": 213, "INFP": 193}, "port_byod": {"OOF": 188, "INFP": 168},
                      "new_line": 25, "upgrade_voice": 30, "tablet_wearable_nonbyod": 25},
         "internet_air": {"activation": 93, "auto_bill_pay_bonus": 30}}


def _rec(prod="WIRELESS", tn="port", device="iPhone 18 Pro - 256GB - Black", package="AT&T Extra 2.0",
         wt="Phone", wip="Pending", ifoof="OOF", abp="Y"):
    from automations.nds_churn import compute as NC
    return {"prod": NC.product_of(prod), "tn_type": tn, "device": device, "package": package,
            "wireless_type": wt, "wireless_ip": wip, "if_oof": ifoof, "abp": abp}


class Kinds(unittest.TestCase):
    def test_what_sold(self):
        self.assertEqual(RX.line_kind(_rec()), "new phone")                          # financed, ported
        self.assertEqual(RX.line_kind(_rec(wip="BYOD", device="SM-S928U")), "byod")  # own phone, plan says so too
        self.assertEqual(RX.line_kind(_rec(device="XT2215-1")), "byod")             # pending: bare model = own phone
        # The PHONE decides, as on Tableau (Carlos 11/28): a new phone with 'BYOD' in the plan
        # field is a new phone (Beth Childs); an own phone on a Next36 plan is a BYOD (Kenny
        # Nguyen -- the deposit paid it 'BYOD - Port' $188).
        self.assertEqual(RX.line_kind(_rec(wip="BYOD")), "new phone")
        self.assertEqual(RX.line_kind(_rec(wip="Next36 w/o Next Up", device="SM-G991U")), "byod")
        self.assertEqual(RX.line_kind(_rec(prod="AIR", tn="", wt="Unknown", package="AT&T Internet Air")), "air")
        self.assertEqual(RX.line_kind(_rec(tn="new", wt="Wearable", device="Apple Watch Ultra 2")), "device")
        self.assertEqual(RX.line_kind(_rec(tn="new")), "new number")
        self.assertEqual(RX.line_kind(_rec(tn="upgrade")), "upgrade")
        self.assertEqual(RX.line_kind(_rec(prod="INTERNET")), "internet")

    def test_next_up_and_plan(self):
        self.assertTrue(RX.has_next_up(_rec(wip="Next36 w/ Next Up Anytime")))
        self.assertFalse(RX.has_next_up(_rec(wip="Next36 w/o Next Up")))
        self.assertFalse(RX.has_next_up(_rec(wip="Pending")))
        self.assertEqual([RX.plan_of(_rec(package=p)) for p in ("AT&T Premium 2.0", "AT&T Extra 2.0", "AT&T Value 2.0", "AT&T Internet Air")],
                         ["premium", "extra", "value", ""])


class Pricing(unittest.TestCase):
    def test_deposit_rates(self):
        self.assertEqual(RX.board_line_price(_rec(), RATES), 213)
        self.assertEqual(RX.board_line_price(_rec(ifoof="IF"), RATES), 193)
        self.assertEqual(RX.board_line_price(_rec(wip="BYOD", device="SM-S928U"), RATES), 188)
        self.assertEqual(RX.board_line_price(_rec(wip="BYOD", device="SM-S928U", ifoof="IF"), RATES), 168)
        self.assertEqual(RX.board_line_price(_rec(wip="BYOD", device="SM-S928U", tn="new"), RATES), 25)  # own phone, new number
        self.assertEqual(RX.board_line_price(_rec(wip="BYOD"), RATES), 213)              # a new phone, whatever the plan says
        self.assertEqual(RX.board_line_price(_rec(tn="new"), RATES), 25)
        self.assertEqual(RX.board_line_price(_rec(tn="upgrade"), RATES), 30)
        self.assertEqual(RX.board_line_price(_rec(tn="new", wt="Wearable"), RATES), 25)
        self.assertEqual(RX.board_line_price(_rec(prod="AIR", tn="", wt="Unknown", abp="Y"), RATES), 123)
        self.assertEqual(RX.board_line_price(_rec(prod="AIR", tn="", wt="Unknown", abp="N"), RATES), 93)
        self.assertEqual(RX.board_line_price(_rec(prod="INTERNET"), RATES), 0)


class Breakdown(unittest.TestCase):
    HDR = ["Rep", "sp.Order Date (copy)", "sp.SPM Number", "Product Type (Broken Out)", "spe.TN Type",
           "Device Description", "Package", "spe.Wireless Type", "Wireless Installment Plan", "IF/OOF", "Auto Bill Pay"]

    def _row(self, rep, od, spm, prod="WIRELESS", tn="port", dev="iPhone 18 Pro - 256GB - Black",
             pkg="AT&T Extra 2.0", wt="Phone", wip="Pending", ifoof="OOF", abp="Y"):
        return [rep, od, spm, prod, tn, dev, pkg, wt, wip, ifoof, abp]

    def test_apps_and_the_payout_variables(self):
        cols = R.Cols(self.HDR)
        rows = [self._row("Ana Lopez", "11/9/2026", "DSI1"),                                   # new phone, Extra
                self._row("Ana Lopez", "11/9/2026", "DSI1", wip="BYOD", dev="SM-S928U", pkg="AT&T Premium 2.0"),  # BYOD, Premium
                self._row("Ana Lopez", "11/9/2026", "DSI1", dev="XT2215-1", pkg="AT&T Value 2.0"),  # BYOD by device, Value
                self._row("Ana Lopez", "11/10/2026", "DSI2", wip="Next36 w/ Next Up Anytime"),  # new phone + Next Up
                self._row("Ana Lopez", "11/10/2026", "DSI2", tn="new", wt="Wearable", dev="Apple Watch"),  # device: not an app
                self._row("Ana Lopez", "11/11/2026", "DSI3", prod="AIR", tn="", wt="Unknown", pkg="AT&T Internet Air"),  # Air: an app
                self._row("Ben Diaz", "11/12/2026", "DSI4", ifoof="IF"),
                self._row("Ben Diaz", "11/8/2026", "DSI5"),                                    # Sunday before: out
                self._row("Ben Diaz", "11/16/2026", "DSI6")]                                   # after today: out
        idx = RX.column_index(cols)
        bd = RX.apps_breakdown(cols, rows, idx, 1, dt.date(2026, 11, 9), dt.date(2026, 11, 15))
        ana, off = bd["Ana Lopez"], bd[RX.OFFICE]
        self.assertEqual((ana["orders"], ana["apps"], ana["new phone"], ana["byod"], ana["air"], ana["device"]),
                         (3, 5, 2, 2, 1, 1))
        self.assertEqual((ana["nextup"], ana["premium"], ana["extra"], ana["value"]), (1, 1, 2, 1))
        self.assertEqual((off["orders"], off["apps"], off["new phone"]), (4, 6, 3))
        self.assertEqual(RX.badge(5, ana), "5 orders · 5 apps")
        self.assertEqual(RX.tags_html(ana), "2 new phones · 2 BYOD · 1 Air<br>1 Next Up · 1 Premium · 2 Extra · 1 Value")
        self.assertEqual(RX.badge(1, None), "1 order · 0 apps")
        self.assertEqual(RX.name_lines("Stefany Michelle Zaldivar Justiniano"), ["Stefany", "Michelle Zaldivar Justiniano"])
        self.assertEqual(RX.name_lines("Cher"), ["Cher"])
        # the same rows priced like the deposit
        total = sum(RX.board_line_price(RX.line_rec(cols, r, idx), RATES) for r in rows[:7])
        self.assertEqual(total, 213 + 188 + 188 + 213 + 25 + 123 + 193)


if __name__ == "__main__":
    unittest.main()
