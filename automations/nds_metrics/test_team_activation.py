"""NDS Activation Rate by Week Ending, by TEAM (Carlos 2026-12-14: "Do a 6
week activation board by teams and post on the nDS metrics thread").
Made-up reps and teams.

  python -m unittest automations.nds_metrics.test_team_activation
"""
import collections
import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_metrics import activation_by_week as AW
from automations.nds_metrics import run as R
from automations.nds_metrics import team_activation as TA

TODAY = dt.date(2026, 12, 14)
W1, W2 = dt.date(2026, 12, 6), dt.date(2026, 12, 13)


def grid():
    """The board's shape: rows 1-3 above, the rep header on row 4 (Rep in B,
    a Team column), reps, then the totals block."""
    hdr = ["", "Rep", "Mon", "Tue", "Team", "Term?", "Last Wk"]
    return [["", "NDS Sales Board"], ["", "WE", "", "12/20/2026"], [""], hdr,
            ["", "Ann One", "", "", "Red Team", "", "4"],
            ["", "Bo Two Long", "", "", "Blue Team", "1", "2"],      # left: still on Blue
            ["", "Cy Three", "", "", "", "", "1"],                     # no team
            ["", "AT&T NDS", "", "", "99", "", "7"],                   # the totals block starts
            ["", "Red Team", "", "", "x", "", ""]]                      # the Teams box: never a rep


def counter(lines, activated, orders=1, cancelled=0):
    return collections.Counter(lines=lines, activated=activated, orders=orders,
                               orders_act=1 if activated else 0, cancelled=cancelled,
                               pending=lines - activated - cancelled)


class Teams(unittest.TestCase):
    def test_rep_rows_only_down_to_the_totals(self):
        self.assertEqual(TA.teams_from_grid(grid()),
                         {"Ann One": "Red Team", "Bo Two Long": "Blue Team", "Cy Three": ""})

    def test_a_board_without_its_totals_never_ends_the_run(self):
        g = [r for r in grid() if r[1:2] != ["AT&T NDS"]][:-1]
        with self.assertRaises(RuntimeError):         # not SystemExit
            TA.teams_from_grid(g)

    def test_names_match_like_the_revenue_board(self):
        teams = TA.teams_from_grid(grid())
        self.assertEqual(TA.team_of("Ann One", teams), "Red Team")
        self.assertEqual(TA.team_of("Bo Two", teams), "Blue Team")          # words in order
        self.assertEqual(TA.team_of("Cy Three", teams), TA.UNACCOUNTED)      # no team
        self.assertEqual(TA.team_of("Dee Gone", teams), TA.UNACCOUNTED)      # off the board


class Rollup(unittest.TestCase):
    def setUp(self):
        self.data = {AW.TOTAL: {W1: counter(10, 6, 4), W2: counter(8, 5, 3)},
                     "Ann One": {W1: counter(4, 3, 2), W2: counter(5, 4, 2)},
                     "Bo Two": {W1: counter(3, 2)},
                     "Ann Ex": {W1: counter(1, 0)},
                     "Dee Gone": {W1: counter(2, 1), W2: counter(3, 1)}}
        self.teams = {"Ann One": "Red Team", "Bo Two Long": "Blue Team", "Ann Ex": "Red Team"}

    def test_teams_add_up_to_the_total(self):
        t, members = TA.by_team(self.data, self.teams)
        self.assertEqual(t[AW.TOTAL], self.data[AW.TOTAL])
        self.assertEqual((t["Red Team"][W1]["lines"], t["Red Team"][W1]["activated"]), (5, 3))
        self.assertEqual(t["Red Team"][W2]["lines"], 5)
        self.assertEqual(t["Blue Team"][W1]["lines"], 3)
        self.assertEqual(members[TA.UNACCOUNTED], ["Dee Gone"])
        for we in (W1, W2):
            self.assertEqual(sum((t[k].get(we) or {}).get("lines", 0) for k in t if k != AW.TOTAL),
                             sum((self.data[k].get(we) or {}).get("lines", 0)
                                 for k in self.data if k != AW.TOTAL))

    def test_most_lines_first_unaccounted_last(self):
        t, _ = TA.by_team(self.data, self.teams)
        self.assertEqual(TA.team_order(t, [W1, W2]), ["Red Team", "Blue Team", TA.UNACCOUNTED])
        self.assertEqual(TA.team_order(t, [W1, W2], unaccounted=False), ["Red Team", "Blue Team"])


class Picture(unittest.TestCase):
    HDR = ["Rep", "sp.Order Date (copy)", "DTR Status", "spe.Status", "Product Type (Broken Out)",
           "sp.SPM Number", "spe.Name"]

    def _row(self, rep, od, st, spe_st="", spm="DSI1", spe="SPE-1"):
        return [rep, od, st, spe_st, "WIRELESS", spm, spe]

    def test_build_counts_sara_active_and_draws_newest_left(self):
        cols = R.Cols(self.HDR)
        crew = [self._row("Ann One", "12/8/2026", "Posted", spm="D1", spe="S1"),
                self._row("Ann One", "12/8/2026", "Shipped", "Active", spm="D1", spe="S2"),   # SaraPlus says Active
                self._row("Bo Two", "12/9/2026", "Canceled", spm="D2", spe="S3"),
                self._row("Bo Two", "12/2/2026", "Posted", spm="D3", spe="S4"),
                self._row("Dee Gone", "12/3/2026", "Shipped", spm="D4", spe="S5"),
                self._row("Ann One", "12/1/2026", "Posted", spm="D5", spe="S6")]
        teams = {"Ann One": "Red Team", "Bo Two Long": "Blue Team"}
        with mock.patch.object(R, "sold_under_lines", lambda c, cr, ln, log=print: (cr, ln, [])), \
                mock.patch("automations.b2b_metrics.rep_boards.render_table_png",
                           side_effect=lambda t, s, c, rows, out: (t, s, c, rows)) as draw:
            TA.build(cols, crew, TODAY, Path("/tmp/x.png"), teams=teams, log=lambda *_a: None)
        title, sub, columns, rows = draw.call_args[0][:4]
        self.assertEqual(title, TA.TITLE)
        self.assertEqual(columns, ["WE 12/13 (2 sales)", "WE 12/6 (3 sales)"])   # newest on the left
        # Unaccounted For (Dee Gone) is in the total, never a row (Carlos 2026-12-11)
        self.assertEqual([r[0] for r in rows], [TA.TOTAL_LABEL, "Red Team", "Blue Team"])
        self.assertEqual(rows[0][3]["WE 12/6 (3 sales)"]["act"], "3")
        red = rows[1][3]["WE 12/13 (2 sales)"]
        self.assertEqual((red["act"], red["disc"], red["rate"]), ("2", "2", "100.0%"))  # sold, activated
        blue = rows[2][3]["WE 12/13 (2 sales)"]
        self.assertEqual((blue["act"], blue["disc"]), ("1", "0"))
        self.assertIn("NDS Sales Board", sub)


class Section(unittest.TestCase):
    def test_on_request_after_the_tableau_week_board(self):
        sids = [s[0] for s in R.SECTIONS]
        self.assertEqual(sids.index("activation_by_team"), sids.index("activation_by_week_tableau") + 1)
        self.assertIn("activation_by_team", R.ON_REQUEST)
        self.assertNotIn("activation_by_team", [s[0] for s in R.thread_sections()])
        self.assertIn("activation_by_team", [s[0] for s in R.postable_sections()])
        self.assertNotIn("activation_by_team", R.TEXT_SECTIONS)
        self.assertEqual(R.source_for("activation_by_team"), "Tableau")

    def test_its_reply_is_not_the_week_boards(self):
        ours = {"text": "\U0001F4C6 *NDS Activation Rate by Week Ending — by Team*\nSource: Tableau",
                "files": [{"name": "nds_activation_by_team_2026-12-14.png"}]}
        self.assertTrue(R.reply_is_section(ours, "activation_by_team",
                                           "NDS Activation Rate by Week Ending — by Team"))
        self.assertFalse(R.reply_is_section(ours, "activation_by_week", "NDS Activation Rate by Week Ending"))



class NoPost(unittest.TestCase):
    def test_no_post_builds_only(self):
        secs = [(sid, e, t, (lambda sid: lambda *a, **k: "/x/%s.png" % sid)(sid))
                for sid, e, t, _fn in R.SECTIONS]
        with mock.patch.object(R, "SECTIONS", secs), \
                mock.patch.object(R, "pull", lambda today: "p"), \
                mock.patch.object(R, "load_crew", lambda path: ({}, [])), \
                mock.patch.object(R, "source_for", lambda sid: None), \
                mock.patch.object(R, "post_thread") as post, \
                mock.patch("automations.nds_metrics.order_log_tab.refresh") as tab:
            self.assertEqual(R.main(["--today", "2026-12-14", "--only", "activation_by_team",
                                     "--post", "--no-post"]), 0)
        post.assert_not_called()
        tab.assert_not_called()


if __name__ == "__main__":
    unittest.main()
