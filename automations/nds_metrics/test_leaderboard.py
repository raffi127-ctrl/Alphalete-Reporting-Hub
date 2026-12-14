"""The NDS Team Leaderboard page (Carlos 2026-12-14). Made-up reps only.

  python -m unittest automations.nds_metrics.test_leaderboard
"""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics import leaderboard as LB
from automations.nds_metrics import revenue_extras as RX
from automations.nds_metrics import run as R

MON = dt.date(2026, 12, 14)


def _rep(name, c, lines, rev):
    return {"rep": name, "customers": c, "lines": lines, "revenue": rev}


class Tiers(unittest.TestCase):
    def test_bands(self):
        self.assertEqual([LB.tier_of(n) for n in (0, 3, 4, 5, 6, 7, 8, 9, 20)],
                         [0, 0, 1, 2, 2, 3, 3, 4, 4])
        self.assertEqual(LB.band_labels(), {0: "0–3", 1: "4", 2: "5–6", 3: "7–8", 4: "9+"})

    def test_ranked_by_customers_then_lines_then_revenue(self):
        reps = [_rep("Cy Low", 4, 9, 900), _rep("Al High", 9, 10, 2000),
                _rep("Bo Tie", 4, 12, 800), _rep("Di Tie", 4, 12, 1200)]
        self.assertEqual([r["rep"] for r in LB.ranked(reps)], ["Al High", "Di Tie", "Bo Tie", "Cy Low"])

    def test_week_labels(self):
        self.assertEqual(LB.week_label(dt.date(2026, 12, 7), dt.date(2026, 12, 13), True),
                         "FINAL · MON DEC 7 – SUN DEC 13")
        self.assertEqual(LB.week_label(MON, dt.date(2026, 12, 16), False),
                         "WEEK TO DATE · MON DEC 14 – WED DEC 16")
        self.assertEqual(LB.week_label(MON, MON, False), "WEEK TO DATE · MON DEC 14")

    def test_through_day(self):
        # Monday: the closed week's Sunday; Tuesday on: yesterday, never before Monday
        self.assertEqual(LB.through_day(MON, dt.date(2026, 12, 13)), dt.date(2026, 12, 13))
        self.assertEqual(LB.through_day(dt.date(2026, 12, 15), dt.date(2026, 12, 15)), MON)
        self.assertEqual(LB.through_day(dt.date(2026, 12, 18), dt.date(2026, 12, 18)), dt.date(2026, 12, 17))


class Page(unittest.TestCase):
    def setUp(self):
        self.reps = [_rep("Al High", 10, 22, 4260.0), _rep("Bo Mid", 5, 7, 1305.4),
                     _rep("Cy <Low>", 2, 3, 401.0)]
        self.html = LB.page_html(self.reps, dt.date(2026, 12, 7), dt.date(2026, 12, 13), True)

    def test_customers_and_revenue_not_the_tier_chip(self):
        h = self.html
        for want in ("Team Leaderboard", "FINAL · MON DEC 7 – SUN DEC 13", "CUSTOMERS", "LINES SOLD",
                     "REVENUE", "$4,260", "$1,305", "$401", "RANKED BY CUSTOMERS, THEN LINES",
                     "TEAM: 17 CUSTOMERS · 32 LINES · $5,966 · 3 REPS"):
            self.assertIn(want, h)
        self.assertNotIn("WIRELESS SALES", h.upper())
        # the tier is the SECTION, never a chip on the row
        self.assertEqual(h.count("TIER 4<br>"), 1)
        self.assertNotIn('class="rev" style="background:#5fe0a1">TIER', h)

    def test_sections_top_down_and_empty_tiers_left_out(self):
        h = self.html
        self.assertLess(h.index("TIER 4<br>"), h.index("TIER 2<br>"))
        self.assertLess(h.index("TIER 2<br>"), h.index("TIER 0<br>"))
        self.assertNotIn("TIER 3<br>", h)
        self.assertNotIn("TIER 1<br>", h)

    def test_names_are_escaped(self):
        self.assertIn("Cy &lt;Low&gt;", self.html)

    def test_no_sales_yet(self):
        h = LB.page_html([], MON, MON, False)
        self.assertIn("No sales yet this week.", h)
        self.assertIn("TEAM: 0 CUSTOMERS · 0 LINES · $0 · 0 REPS", h)


class Wiring(unittest.TestCase):
    def test_built_every_morning_in_the_thread_and_texted(self):
        # held from the thread the morning it was made, released the same day
        # (Carlos 2026-12-14: "send on the nds metrics thread ... every morning")
        sids = [s[0] for s in R.SECTIONS]
        self.assertEqual(sids.index("team_leaderboard"), sids.index("revenue_board") + 1)
        self.assertNotIn("team_leaderboard", R.HELD_FROM_THREAD)
        self.assertIn("team_leaderboard", R.TEXT_SECTIONS)
        self.assertNotIn("team_leaderboard", R.TEXT_WHEN_NAMED)
        self.assertNotIn("team_leaderboard", R.RETIRED | R.ON_REQUEST | R.AT_POST_TIME)
        morning = [s[0] for s in R.thread_sections()]
        self.assertEqual(morning[morning.index("revenue_board") + 1:][:2],
                         ["team_leaderboard", "owner_leaders"])
        self.assertIn("team_leaderboard", [s[0] for s in R.postable_sections()])

    def test_routed_into_the_morning_file_before_the_churn(self):
        from automations.b2b_dispositions import config as B
        from automations.text_bundles import config as C
        from automations.text_bundles import store as ST
        self.assertEqual(B.TEXT_ROUTES[(R.TEXT_CAMPAIGN, "nds_team_leaderboard")],
                         ["BUNDLE:morning:team_leaderboard"])
        self.assertEqual(ST.parse_token("BUNDLE:morning:team_leaderboard"), ("morning", "team_leaderboard"))
        parts = C.BUNDLES["morning"]["parts"]
        ids = [p[0] for p in parts]
        # the other owners' leaderboards (owner_leaders, 2026-12-14) follow his, then the churn
        self.assertEqual(ids.index("team_leaderboard") + 1, ids.index("owner_leaders"))
        self.assertEqual(ids.index("team_leaderboard") + 2, ids.index("customer_churn"))
        self.assertEqual(dict((p[0], p[2]) for p in parts)["team_leaderboard"], C.ALL_DAYS)


class TeamWeek(unittest.TestCase):
    HDR = ["Rep", "sp.Order Date (copy)", "Ported From", "spe.TN Type", "Package", "sp.SPM Number",
           "DTR Status", "Product Type (Broken Out)", "Device Description", "Wireless Installment Plan",
           "IF/OOF", "Auto Bill Pay"]

    def _row(self, rep, od, spm, tn="port", prod="Wireless", device="iPhone 18 - 256GB - Black",
             wip="Next36", st="Shipped"):
        return [rep, od, "T-MOBILE" if tn == "port" else "", tn, "AT&T Extra 2.0", spm, st, prod,
                device, wip, "OOF", "N"]

    def test_the_revenue_boards_numbers_for_the_closed_week(self):
        rows = [self._row("Ana Test", "12/7/2026", "DSI1"),                  # order 1: 2 new phones
                self._row("Ana Test", "12/7/2026", "DSI1"),
                self._row("Ana Test", "12/9/2026", "DSI2", device="BYOD"),   # order 2: a BYOD port
                self._row("Ana Test", "12/10/2026", "DSI3", tn="", prod="Internet Air", device=""),  # Air only
                self._row("Ana Test", "12/6/2026", "DSI0"),                  # the week before: out
                self._row("Ben Test", "12/13/2026", "DSI4")]                 # Sunday closes the week
        cols = R.Cols(self.HDR)
        cols.owner_lines = rows
        quiet = lambda *_a, **_k: None  # noqa: E731
        with mock.patch.object(R, "sold_under_lines", lambda c, crew, lines, log=print: (crew, lines, [])), \
             mock.patch("automations.nds_metrics.double_tier.days", lambda seed, log=print: set()):
            monday, asof, reps = R.team_week(cols, rows, MON, log=quiet)
        self.assertEqual((monday, asof), (dt.date(2026, 12, 7), dt.date(2026, 12, 13)))
        got = {r["rep"]: r for r in reps}
        self.assertEqual(set(got), {"Ana Test", "Ben Test"})
        self.assertEqual((got["Ana Test"]["customers"], got["Ana Test"]["lines"]), (2, 4))
        self.assertEqual((got["Ben Test"]["customers"], got["Ben Test"]["lines"]), (1, 1))
        idx = RX.column_index(cols)
        want = sum(RX.board_line_price(RX.line_rec(cols, r, idx), R.sow_rates()) for r in rows[:4])
        self.assertAlmostEqual(got["Ana Test"]["revenue"], want)
        self.assertGreater(want, 0)


if __name__ == "__main__":
    unittest.main()
