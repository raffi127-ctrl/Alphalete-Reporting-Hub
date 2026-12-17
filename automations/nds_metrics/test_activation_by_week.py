import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import activation_by_week as AW
from automations.nds_metrics.test_line_revenue import IX, line, order

FRI = dt.date(2026, 11, 6)


class Weeks(unittest.TestCase):
    def test_week_ending_is_sunday(self):
        self.assertEqual(AW.week_ending(dt.date(2026, 10, 19)), dt.date(2026, 10, 25))
        self.assertEqual(AW.week_ending(dt.date(2026, 10, 25)), dt.date(2026, 10, 25))
        self.assertEqual(AW.week_ending(dt.date(2026, 10, 26)), dt.date(2026, 11, 1))

    def test_rows(self):
        o1 = order("A", "DSI1", order_date="10/20/2026", **{"Wireless Status": "Active", "Wireless Line Count": "2", "Port Line Count": "2"})
        o2 = order("B", "DSI2", order_date="10/22/2026", **{"Wireless Status": "Shipped - Delivered", "Wireless Line Count": "1", "Port Line Count": "1"})
        o3 = order("C", "DSI3", order_date="10/28/2026", **{"Wireless Status": "Partial - Active/Shipped", "Wireless Line Count": "3", "Port Line Count": "3"})
        air = order("D", "DSI4", order_date="10/28/2026", **{"Internet Package": "AT&T Internet Air", "Internet Status": "Active"})
        lines = [line("DSI1", 1, "Active", tn="1110000001"), line("DSI1", 2, "Disconnected", tn="1110000002"),
                 line("DSI2", 1, "Delivered", tn="1110000003")]
        state = {"1110000002": {"first_active": "2026-10-22", "src": "order"}}
        rows = AW.rows_for((IX, [o1, o2, o3, air], None), lines, state, FRI)
        self.assertEqual([r["we"] for r in rows], [dt.date(2026, 10, 25), dt.date(2026, 11, 1)])
        w1, w2 = rows
        self.assertEqual((w1["orders"], w1["lines"], w1["activated"], w1["churned"], w1["pending"], w1["orders_act"]),
                         (2, 3, 2, 1, 1, 1))
        self.assertAlmostEqual(w1["rate"], 2 / 3)
        # order off the report: Partial = one line activated, the rest pending
        self.assertEqual((w2["orders"], w2["lines"], w2["activated"], w2["pending"], w2["orders_act"]), (1, 3, 1, 2, 1))
        self.assertFalse(w1["current"])
        self.assertTrue(AW.rows_for((IX, [order("E", "DSI9", order_date="11/05/2026", **{"Wireless Status": "Pending Shipment", "Wireless Line Count": "1"})], None), [], {}, FRI)[0]["current"])

    def test_per_rep_cells_and_columns(self):
        o1 = order("Nick", "DSI1", order_date="10/20/2026", **{"Wireless Status": "Active", "Wireless Line Count": "2", "Port Line Count": "2"})
        o2 = order("Jacob", "DSI2", order_date="10/22/2026", **{"Wireless Status": "Shipped - Delivered", "Wireless Line Count": "1", "Port Line Count": "1"})
        lines = [line("DSI1", 1, "Active", tn="2220000001"), line("DSI1", 2, "Shipped", tn="2220000002"),
                 line("DSI2", 1, "Delivered", tn="2220000003")]
        weeks, data = AW.aggregate((IX, [o1, o2], None), lines, {}, FRI)
        self.assertEqual(weeks, [dt.date(2026, 10, 25)])
        self.assertEqual(data["Nick"][weeks[0]]["activated"], 1)
        self.assertEqual(data["Jacob"][weeks[0]]["activated"], 0)
        self.assertEqual(data[AW.TOTAL][weeks[0]]["lines"], 3)
        self.assertEqual(AW._color(dt.date(2026, 10, 25), FRI, 0.8), "Green")
        self.assertEqual(AW._color(dt.date(2026, 10, 25), FRI, 0.5), "Red")


if __name__ == "__main__":
    unittest.main()


class TableauTwin(unittest.TestCase):
    """2026-11-13: the same board off the Tableau order-log lines."""
    HDR = ["Rep", "sp.Order Date (copy)", "DTR Status", "Product Type (Broken Out)",
           "sp.SPM Number", "spe.Name"]

    def _row(self, rep, od, st, prod="WIRELESS", spm="DSI1", spe="SPE-1"):
        return [rep, od, st, prod, spm, spe]

    def test_counts_like_the_sara_board(self):
        from automations.nds_metrics.run import Cols
        cols = Cols(self.HDR)
        crew = [self._row("Ana", "11/3/2026", "Posted", spm="DSI1", spe="SPE-1"),
                self._row("Ana", "11/3/2026", "Disconnected", spm="DSI1", spe="SPE-2"),   # was active: activated + churned
                self._row("Ana", "11/4/2026", "Shipped", spm="DSI2", spe="SPE-3"),         # pending
                self._row("Ana", "11/4/2026", "Canceled", spm="DSI2", spe="SPE-4"),        # never posted: cancelled
                self._row("Ana", "11/4/2026", "Posted", prod="AIR", spm="DSI2", spe="SPE-5"),   # Air: not a wireless sale
                self._row("Ben", "11/10/2026", "", spm="DSI3", spe="SPE-6"),               # blank status: pending
                self._row("Ben", "11/10/2026", "", spm="DSI3", spe="SPE-6")]               # duplicate measure row
        today = dt.date(2026, 11, 13)
        weeks, data = AW.aggregate_tableau(cols, crew, today)
        self.assertEqual(weeks, [dt.date(2026, 11, 8), dt.date(2026, 11, 15)])
        t1 = data[AW.TOTAL][dt.date(2026, 11, 8)]
        self.assertEqual((t1["lines"], t1["activated"], t1["churned"], t1["cancelled"], t1["pending"]),
                         (4, 2, 1, 1, 1))
        self.assertEqual((t1["orders"], t1["orders_act"]), (2, 1))
        t2 = data[AW.TOTAL][dt.date(2026, 11, 15)]
        self.assertEqual((t2["lines"], t2["activated"], t2["pending"], t2["orders"]), (1, 0, 1, 1))
        self.assertEqual(data["Ana"][dt.date(2026, 11, 8)]["activated"], 2)
        rows = AW.rows_from(weeks, data, today)
        self.assertEqual(rows[0]["rate"], 0.5)
        self.assertTrue(rows[1]["current"])


class NotSaveable(unittest.TestCase):
    """2026-11-15: lines marked Not saveable on the NDS Order Log tab leave
    the pending count for their own row; activated / cancelled unchanged."""

    def test_marked_pending_lines_get_their_own_count(self):
        o1 = order("Jacob", "DSI1", order_date="10/20/2026", **{"Wireless Status": "Shipped - Delivered", "Wireless Line Count": "4", "Port Line Count": "4"})
        o2 = order("Eddie", "DSI2", order_date="10/22/2026", **{"Wireless Status": "Pending Shipment", "Wireless Line Count": "2", "Port Line Count": "2"})
        lines = [line("DSI1", 1, "Delivered", tn="8172965740"), line("DSI1", 2, "Delivered", tn="8176733727"),
                 line("DSI1", 3, "Active", tn="9452430223"), line("DSI1", 4, "Cancelled", tn="9452334914"),
                 line("DSI2", 1, "Pending", tn="9404332268"), line("DSI2", 2, "Pending", tn="9404332269")]
        marks = {"dsi_line": {("dsi1", "1"), ("dsi1", "3"), ("dsi1", "4")},    # 3 = active, 4 = cancelled: never moved
                 "phone": {"8176733727", "9404332268"}, "n": 5}
        we = dt.date(2026, 10, 25)
        weeks, data = AW.aggregate((IX, [o1, o2], None), lines, {}, FRI, marks=marks)
        t = data[AW.TOTAL][we]
        self.assertEqual((t["lines"], t["activated"], t["cancelled"], t["pending"], t["not_saveable"]), (6, 1, 1, 1, 3))
        _, plain = AW.aggregate((IX, [o1, o2], None), lines, {}, FRI)          # no marks: nothing moves
        self.assertEqual((plain[AW.TOTAL][we]["pending"], plain[AW.TOTAL][we]["not_saveable"]), (4, 0))
        rows = AW.rows_from(weeks, data, FRI)
        self.assertEqual((rows[0]["pending"], rows[0]["not_saveable"]), (1, 3))
        col = "WE 10/25 (2 sales)"
        crew = AW.crew_rows(weeks, data, FRI, {we: col}, not_saveable_row=True)
        self.assertEqual([r[0] for r in crew][2:], ["Crew Total \u2014 lines still pending", "Crew Total \u2014 not saveable"])
        self.assertEqual(crew[2][3][col]["rate"], "1 of 6")
        self.assertEqual(crew[3][3][col]["rate"], "3")
        blank = AW.crew_rows(weeks, data, FRI, {we: col}, not_saveable_row=True, marks_missing=True)
        self.assertEqual(blank[3][3][col], {})
        self.assertEqual(len(AW.crew_rows(weeks, data, FRI, {we: col})), 3)      # the Tableau twin: no such row

    def test_an_order_the_feed_forgot_counts_its_marks_by_dsi(self):
        # past the feed's 31-day window the order falls back to its SOH status:
        # the tab still carries the lines and their marks
        o = order("Jacob", "DSI5", order_date="10/19/2026", **{"Wireless Status": "Shipped - Delivered", "Wireless Line Count": "3", "Port Line Count": "3"})
        marks = {"dsi_line": {("dsi5", "1"), ("dsi5", "2")}, "phone": set(), "n": 2}
        _, data = AW.aggregate((IX, [o], None), [], {}, FRI, marks=marks)
        t = data[AW.TOTAL][dt.date(2026, 10, 25)]
        self.assertEqual((t["lines"], t["pending"], t["not_saveable"]), (3, 1, 2))
        self.assertEqual(AW.marked_lines_of("DSI5", marks), 2)
        self.assertEqual(AW.marked_lines_of("", marks), 0)
        self.assertTrue(AW.is_marked(line("DSI5", 1, "Delivered", tn=""), marks))
        self.assertFalse(AW.is_marked(line("DSI5", 3, "Delivered", tn="9990000000"), marks))


class NewestLeft(unittest.TestCase):
    """Carlos 2026-12-06 ("yes"): the crew's two boards in the NDS Metrics
    thread show the last 6 weeks with the newest on the far left, like the
    owners' table (owner_weeks)."""

    HDR = ["Rep", "sp.Order Date (copy)", "DTR Status", "Product Type (Broken Out)",
           "sp.SPM Number", "spe.Name"]
    TODAY = dt.date(2026, 12, 6)       # a Sunday: WE 12/6 is the week in progress

    def _crew(self):
        # one posted line a week, WE 10/18 .. WE 12/6 = 8 weeks of data
        rows, d = [], dt.date(2026, 10, 13)
        for i in range(8):
            od = d + dt.timedelta(days=7 * i)
            rows.append(["Ana", "%d/%d/2026" % (od.month, od.day), "Posted", "WIRELESS",
                         "DSI%d" % i, "SPE-%d" % i])
        return rows

    def test_six_weeks(self):
        from automations.nds_metrics.run import Cols
        weeks, _ = AW.aggregate_tableau(Cols(self.HDR), self._crew(), self.TODAY)
        self.assertEqual(len(weeks), 6)
        self.assertEqual(weeks[-1], dt.date(2026, 12, 6))          # aggregate: still oldest first
        self.assertEqual(AW.newest_first(weeks)[0], dt.date(2026, 12, 6))

    def test_tableau_board_renders_newest_left(self):
        from unittest import mock
        from automations.nds_metrics.run import Cols
        with mock.patch.object(AW, "render", return_value="png") as render:
            AW.build_tableau(Cols(self.HDR), self._crew(), self.TODAY, mock.MagicMock(),
                             log=lambda *_a, **_k: None)
        shown = render.call_args[0][0]
        self.assertEqual(shown, sorted(shown, reverse=True))
        self.assertEqual((len(shown), shown[0], shown[-1]), (6, dt.date(2026, 12, 6), dt.date(2026, 11, 1)))
        self.assertIn("last 6 weeks, newest on the left", render.call_args[1]["sub"])

    def test_sara_board_renders_newest_left(self):
        from unittest import mock
        from automations.nds_metrics import line_revenue as LR
        weeks = [dt.date(2026, 11, 1) + dt.timedelta(days=7 * i) for i in range(6)]
        data = {AW.TOTAL: {we: __import__("collections").Counter(lines=1) for we in weeks}}
        with mock.patch.object(LR, "soh_dates", return_value=({}, None)), \
             mock.patch.object(LR, "cached_feeds", return_value=[]), \
             mock.patch.object(LR, "replay", return_value=({}, self.TODAY, [])), \
             mock.patch.object(AW, "aggregate", return_value=(weeks, data)), \
             mock.patch.object(AW, "rows_from", return_value=[]), \
             mock.patch.object(AW, "render", return_value="png") as render:
            AW.build((IX, [], None), self.TODAY, mock.MagicMock(), log=lambda *_a, **_k: None, marks={"n": 0})
        self.assertEqual(render.call_args[0][0], list(reversed(weeks)))

    def test_default_sub_says_so(self):
        from unittest import mock
        from automations.b2b_metrics import rep_boards
        we = dt.date(2026, 12, 6)
        data = {AW.TOTAL: {we: __import__("collections").Counter(lines=1, orders=1)}}
        with mock.patch.object(rep_boards, "render_table_png", return_value="png") as rt:
            AW.render([we], data, mock.MagicMock(), today=self.TODAY)
        self.assertIn("last 6 weeks, newest on the left", rt.call_args[0][1])


class EveryBoardCountsEverySale(unittest.TestCase):
    """2026-12-17, Carlos over the by-team board: "Why is we 12/6 activation
    rate different on here than it is other reports". The rep board, the two
    week-ending boards and the Revenue Board's card counted only the logins on
    his rep list. One order, four lines here: Ana's, rung under Old Login."""
    TODAY = dt.date(2026, 12, 17)
    WE = dt.date(2026, 12, 6)
    HDR = ["Owner", "Rep", "sp.Order Date (copy)", "DTR Status", "spe.Status", "Product Type (Broken Out)",
           "sp.SPM Number", "spe.Name", "Customer Name"]
    RULES = [{"to": "Ana Cruz", "from": ["old", "login"], "start": dt.date(2026, 11, 16), "end": None,
              "customer": [], "date": None, "why": "stretch"}]
    LIST = ("Ana Cruz", "Ben Soto")

    def setUp(self):
        from automations.nds_metrics import rep_order_log as ROL
        from automations.nds_metrics import run as R
        self.R = R

        def rows(rep, spm, n, posted):
            return [["CARLOS HIDALGO", rep, "12/3/2026", "Posted" if i < posted else "", "Pending Shipment",
                     "WIRELESS", spm, "%s-%d" % (spm, i), "Customer " + spm] for i in range(n)]
        mine = (rows("Ana Cruz", "DSI1", 3, 3) + rows("Ben Soto", "DSI2", 3, 2)
                + rows("Old Login", "DSI3", 4, 0)          # really Ana's
                + rows("Gone Rep", "DSI4", 2, 1))          # off the list, nobody else's
        self.cols = R.Cols(self.HDR)
        self.cols.owner_lines, self.cols.on_list = mine, lambda n: n in self.LIST
        self.crew = [r for r in mine if r[1] in self.LIST]
        for p in (mock.patch.object(ROL, "sold_under_rules", return_value=self.RULES),
                  mock.patch.object(AW, "render", side_effect=self._keep)):
            p.start()
            self.addCleanup(p.stop)
        self.drawn = []

    def _keep(self, weeks, data, out, **kw):
        self.drawn.append((data, kw))
        return out

    def _total(self, data):
        c = data[AW.TOTAL][self.WE]
        return c["orders"], c["lines"], c["activated"]

    def test_the_tableau_board_has_the_by_team_boards_total(self):
        from automations.nds_metrics import team_activation as TA
        logs = []
        self.R.build_activation_by_week_tableau(self.cols, self.crew, self.TODAY, log=logs.append)
        data, kw = self.drawn[0]
        with mock.patch.object(TA, "render", side_effect=self._keep):
            TA.build(self.cols, self.crew, self.TODAY, Path("x.png"), log=lambda _m: None,
                     teams={"Ana Cruz": "One", "Ben Soto": "Two"})
        self.assertEqual(self._total(data), (4, 12, 6))
        self.assertEqual(self._total(self.drawn[1][0]), (4, 12, 6))
        self.assertEqual((data["Ana Cruz"][self.WE]["lines"], data["Ana Cruz"][self.WE]["activated"]), (7, 3))
        self.assertNotIn("Old Login", data)
        self.assertTrue(any("in the total only: Gone Rep=2" in m for m in logs), logs)
        self.assertIn("counts for the real seller", kw["sub"])

    def test_the_sara_board_too_by_the_customer_on_the_wireless_report(self):
        from automations.nds_metrics import line_revenue as LR
        rules = [dict(self.RULES[0], to="Ben Soto", customer=["juan", "perez"])] + self.RULES
        got = []
        for who, oid in (("ANA CRUZ", "DSI1"), ("OLD LOGIN", "DSI3"), ("OLD LOGIN", "DSI5"), ("Gone Rep", "DSI4")):
            got.append(order(who, oid, order_date="12/03/2026", **{"Wireless Status": "Active", "Wireless Line Count": "1",
                                                                  "Port Line Count": "1"}))
        lines = [dict(line(oid, 1, "Active", tn="55500000%02d" % i), customer=cu)
                 for i, (oid, cu) in enumerate((("DSI1", "Ann Lee"), ("DSI3", "Bo Kim"), ("DSI5", "JUAN PEREZ"), ("DSI4", "Cy")))]
        with mock.patch.object(LR, "cached_feeds", return_value=[]), \
                mock.patch.object(LR, "replay", return_value=({}, self.TODAY, lines)):
            AW.build((IX, got, dt.datetime(2026, 12, 17, 6, 23)), self.TODAY, Path("x.png"), log=lambda _m: None,
                     rules=rules, on_list=lambda n: n.title() in self.LIST)
        data, kw = self.drawn[0]
        self.assertEqual(self._total(data), (4, 4, 4))
        self.assertEqual(data["ANA CRUZ"][self.WE]["lines"], 2)       # hers + the stretch's, in SaraPlus's spelling
        self.assertEqual(data["Ben Soto"][self.WE]["lines"], 1)       # one named sale beats the stretch
        self.assertNotIn("OLD LOGIN", data)
        self.assertFalse(kw["on_list"]("Gone Rep"))

    def test_a_rep_off_the_list_is_in_the_total_with_no_row(self):
        weeks, data = AW.aggregate_tableau(self.cols, self.cols.owner_lines, self.TODAY)
        mock.patch.stopall()
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", side_effect=lambda *a: a) as png:
            AW.render(weeks, data, Path("x.png"), today=self.TODAY, on_list=self.cols.on_list)
            title, sub, columns, rows, _out = png.call_args[0]
        self.assertEqual([r[0] for r in rows if not r[2]], ["Ana Cruz", "Ben Soto"])
        self.assertEqual(rows[0][3][columns[0]]["act"], "12")
        self.assertIn("in the total only", sub)

    def test_the_rep_board_moves_the_sale_and_totals_everyone(self):
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", side_effect=lambda *a: a) as png:
            self.R.build_activation_png(self.cols, self.crew, self.TODAY, log=lambda _m: None)
        rows = {r[0]: r[3]["0-30 Day"] for r in png.call_args[0][3]}
        self.assertEqual({k: (v["disc"], v["act"]) for k, v in rows.items()},
                         {"Crew Total (all reps)": ("6", "12"), "Ana Cruz": ("3", "7"), "Ben Soto": ("2", "3")})

    def test_the_revenue_boards_card_counts_every_reps_orders(self):
        from automations.nds_metrics import line_revenue as LR
        from automations.nds_metrics import revenue_extras as RX
        mk = lambda who, oid, st: order(who, oid, order_date="12/03/2026", **{      # noqa: E731
            "Wireless Status": st, "Wireless Line Count": "1", "Port Line Count": "1"})
        on, off = mk("Ana Cruz", "DSI1", "Active"), mk("Old Login", "DSI3", "Shipped - Delivered")
        with mock.patch.object(RX, "load_soh", return_value=(IX, [on], None)), \
                mock.patch.object(RX, "load_soh_everyone", return_value=(IX, [on, off], None)), \
                mock.patch.object(LR, "prepare", side_effect=RuntimeError("not here")), \
                mock.patch.object(LR, "cached_feeds", return_value=[]), \
                mock.patch.object(LR, "replay", return_value=({}, None, [])), \
                mock.patch.object(RX, "churn_export", side_effect=RuntimeError("not here")):
            got = RX.gather(self.cols, self.cols.owner_lines, self.TODAY, log=lambda _m: None)
        self.assertEqual([(r["lines"], r["activated"]) for r in got["weeks"] if r["we"] == self.WE], [(2, 1)])

