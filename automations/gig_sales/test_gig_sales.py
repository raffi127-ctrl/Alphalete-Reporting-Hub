import datetime as dt
import unittest
from unittest import mock

from automations.gig_sales import run as G

MON = dt.date(2026, 12, 21)


def order(day, pkg="Internet 300 (Fiber 300)", rep="ANA ONE", kind="New"):
    return {"Order Date": day, "Order Type": kind, "User Name": rep,
            "Internet Package": pkg}


class GigSales(unittest.TestCase):
    def test_week_resets_on_tuesday(self):
        self.assertEqual(G.week_start(dt.date(2026, 12, 24)), MON)
        self.assertEqual(G.week_start(dt.date(2026, 12, 28)), MON)
        self.assertEqual(G.week_start(dt.date(2026, 12, 29)), dt.date(2026, 12, 28))

    def test_speed(self):
        for pkg, want in [("Internet 1000 (Fiber 1 GIG)", 1000), ("INTERNET 500", 500),
                          ("Internet 5000 (Fiber 5 GIG)", 1000),
                          ("AT&T Internet Air", None), ("", None)]:
            self.assertEqual(G.speed(pkg), want)

    def test_tally_only_new_internet_monday_to_saturday(self):
        rows = [order("12/21/2026"), order("12/21/2026"),
                order("12/26/2026", "Internet 1000 (Fiber 1 GIG)"),
                order("12/20/2026"), order("12/27/2026"),
                order("12/22/2026", kind="Upgrade"), order("12/22/2026", ""),
                order("12/22/2026", "AT&T Internet Air"),
                order("12/22/2026", rep="GUEST REP")]
        got = G.tally(rows, MON, lambda n: n == "GUEST REP", log=lambda *_: None)
        self.assertEqual(got, {"ANA ONE": {(0, 300): 2, (5, 1000): 1}})

    def test_transfers_move_full_new_internet_only(self):
        head = ["Your Name \ufeff(to)", "Name that the Sale is under",
                "Type of Product Sold", "Cx's Number", "SPM # or NG #",
                "Is this sales transfer of splitting"]
        full, split = "Sales Transfer - 100% of commission", "Splitting 50%"
        rows = [dict(order("12/21/2026"), Phone=p) for p in
                ("(214) 555-0001", "2145550002", "2145550003")]
        form = [head,
                ["Bo Two", "Ana one", "ATT - New Internet", "2145550001", "NG1", full],
                ["Bo Two", "Ana one", "ATT - New Line", "2145550002", "NG2", full],
                ["Bo Two", "Ana one", "ATT - New Internet", "2145550003", "NG3", split]]
        self.assertEqual(G.apply_transfers(rows, form, log=lambda *_: None), 1)
        self.assertEqual([r["User Name"] for r in rows],
                         ["Bo Two", "ANA ONE", "ANA ONE"])

    def test_grid_sorted_and_totalled(self):
        g = G.grid({"Low": {(0, 300): 1}, "Top": {(0, 1000): 1, (1, 500): 1}})
        self.assertEqual([r[0] for r in g], ["Rep Name", "", "Top", "Low", "TOTAL"])
        self.assertTrue(all(len(r) == G.NCOLS for r in g))
        self.assertEqual(g[-1][:10], ["TOTAL", 3, 1, 1, 1, 1, "", 1, "", 1])

    def test_week_total_by_speed_does_not_double_the_total(self):
        g = G.grid({"Ana": {(0, 300): 1, (2, 300): 2, (5, 1000): 1}})
        self.assertEqual(g[0][:6], ["Rep Name", "Total", "WEEK TOTAL", "", "", "Monday"])
        self.assertEqual(g[2][1], 4)
        self.assertEqual(g[2][2:5], [3, "", 1])
        self.assertEqual(g[-1][2:5], [3, "", 1])

    def test_live_run_does_nothing_until_switched_on(self):
        with mock.patch.object(G, "LIVE", False), \
                mock.patch.object(G, "build") as build:
            self.assertEqual(G.main(["--write", "--live-sheet", "--post"]), 0)
        build.assert_not_called()

    def test_posts_once_a_day_and_reports_a_failure(self):
        argv = ["--write", "--live-sheet", "--post"]
        today = G.today_ct().isoformat()
        with mock.patch.object(G, "LIVE", True), \
                mock.patch.object(G, "_manifest") as man, \
                mock.patch.object(G, "posted_on", return_value=today), \
                mock.patch.object(G, "build") as build:
            self.assertEqual(G.main(argv), 0)
            build.assert_not_called()
            G.posted_on.return_value = ""
            build.side_effect = SystemExit("stale")
            with self.assertRaises(SystemExit):
                G.main(argv)
            man.assert_called_once_with(["gig sales"], "stale")

    def test_dry_run_beats_the_live_flags(self):
        with mock.patch.object(G, "build", return_value=0) as build, \
                mock.patch.object(G, "_manifest") as man:
            G.main(["--write", "--live-sheet", "--post", "--dry-run"])
        args = build.call_args[0][0]
        self.assertFalse(args.write or args.post or args.live_sheet)
        man.assert_not_called()

    def test_never_writes_live_by_accident(self):
        for argv in (["--write"], ["--post"], ["--sheet", "x", "--write", "--post"]):
            with self.assertRaises(SystemExit):
                G.main(argv)


if __name__ == "__main__":
    unittest.main()
