import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics import run as R


class TextSections(unittest.TestCase):
    D = dt.date(2026, 11, 14)

    def test_churn_shot_is_texted_once_per_day(self):
        calls = []
        state = {"ts": "1", "posted": ["customer_churn"]}
        with mock.patch.object(R, "_text_section", lambda sid, title, paths, today, log=print: calls.append((sid, title, paths)) or True):
            R.text_sections({"customer_churn": "/x/churn.png", "churn_by_rep": "/x/r.png",
                             "pct_on_board": "/x/p.png"}, self.D, state)
            R.text_sections({"customer_churn": "/x/churn.png", "churn_by_rep": "/x/r.png"}, self.D, state)
        self.assertEqual(calls, [("churn_by_rep", "NDS Churn by Rep", ["/x/r.png"]),
                                 ("customer_churn", "NDS Customer Churn", ["/x/churn.png"])])
        self.assertEqual(state["texted"], ["churn_by_rep", "customer_churn"])

    def test_force_retexts(self):
        calls = []
        state = {"texted": ["customer_churn"]}
        with mock.patch.object(R, "_text_section", lambda *a, **k: calls.append(a[0]) or True):
            R.text_sections({"customer_churn": "/x/c.png"}, self.D, state, force=True)
        self.assertEqual(calls, ["customer_churn"])

    def test_failed_queue_is_not_marked_texted(self):
        state = {}
        with mock.patch.object(R, "_text_section", lambda *a, **k: False):
            R.text_sections({"customer_churn": "/x/c.png"}, self.D, state)
        self.assertEqual(state["texted"], [])

    def test_route_goes_to_the_morning_pdf(self):
        # Carlos 2026-11-27: customer churn + revenue board ride the 7:30
        # Morning Reports PDF to both chains; churn by rep stops texting.
        # 2026-12-10: the Activation Report + Revenue Overview rode it too;
        # 2026-12-14 the four-week team boards took its place.
        from automations.b2b_dispositions import config as B
        for sid in ("customer_churn", "revenue_board", "team_activation_week", "team_rep_activation"):
            self.assertIn(sid, R.TEXT_SECTIONS)
            self.assertEqual(B.TEXT_ROUTES[("NDS METRICS", "nds_" + sid)],
                             ["BUNDLE:morning:" + sid])
        self.assertEqual(B.TEXT_ROUTES[("NDS METRICS", "nds_churn_by_rep")], [])

    def test_churn_rates_stopped_everywhere(self):
        """Carlos 2026-11-27: "11 lets stop sending on this thread and stop
        sending via text" -- off the thread, off the texts, no route left,
        and even an --only run cannot text or post it."""
        from automations.b2b_dispositions import config as B
        self.assertNotIn("churn_rates", R.TEXT_SECTIONS)
        self.assertNotIn(("NDS METRICS", "nds_churn_rates"), B.TEXT_ROUTES)
        self.assertNotIn("churn_rates", [s[0] for s in R.thread_sections()])
        self.assertNotIn("churn_rates", [s[0] for s in R.postable_sections()])
        calls = []
        with mock.patch.object(R, "_text_section", lambda *a, **k: calls.append(a[0]) or True):
            R.text_sections({"churn_rates": "/x/r.png"}, self.D, {})
        self.assertEqual(calls, [])

    def test_teams_board_goes_to_leaders_only(self):
        """Carlos 2026-11-20: the Teams board texts the B2B leaders chain."""
        from automations.b2b_dispositions import config as B
        self.assertIn("teams_board", R.TEXT_SECTIONS)
        self.assertEqual(B.TEXT_ROUTES[("NDS METRICS", "nds_teams_board")],
                         [B.TEXT_GROUP_ATT])


class DailyBoards(unittest.TestCase):
    """Yesterday's board and the week to date (board_shots): both are pages of
    the Morning Reports PDF since 2026-12-11."""

    def _grid(self, *reps):                          # each = the seven day cells, Mon..Sun
        from automations.sales_boards import render as R2
        g = [[""] * 12 for _ in range(5 + len(reps))]
        for i, days in enumerate(reps):
            for j, v in enumerate(days):
                g[5 + i][R2.FIRST_DAY_COL - 1 + j] = v
        return g, 6, 5 + len(reps), R2.FIRST_DAY_COL

    def test_the_week_keeps_the_days_roster(self):
        from automations.nds_metrics.board_shots import kept_rows
        g, a, z, c = self._grid(["4", "0", "X", "", "", "", ""], ["0", "2", "0", "", "", "", ""], ["1", "T", "T", "T", "T", "T", "T"])
        self.assertEqual(kept_rows(g, a, z, c + 2, dt.date(2026, 12, 9)), ({7}, {7}))          # Wed: X and T are off both

    def test_a_day_off_leaves_the_week(self):
        from automations.nds_metrics.board_shots import kept_rows
        g, a, z, c = self._grid(["4", "0", "0", "2", "X", "", ""], ["0", "X", "1", "0", "", "", ""], ["X", "X", "X", "X", "X", "", ""])
        self.assertEqual(kept_rows(g, a, z, c + 4, dt.date(2026, 12, 25)), (set(), {6, 7}))

    def test_one_sunday_sale_is_not_a_one_rep_week(self):
        from automations.nds_metrics.board_shots import kept_rows
        g, a, z, c = self._grid(["4", "0", "0", "2", "1", "0", ""], ["0", "0", "0", "0", "0", "0", "1"])
        self.assertEqual(kept_rows(g, a, z, c + 6, dt.date(2026, 12, 13)), ({7}, {6, 7}))
        g, a, z, c = self._grid([""] * 7, [""] * 7)                                            # Monday, already rolled
        self.assertEqual(kept_rows(g, a, z, c + 6, dt.date(2026, 12, 13)), (set(), set()))


class OnRequest(unittest.TestCase):
    """2026-11-19: the Teams board went out when Carlos asked. 2026-12-09
    ("include this screenshot every morning in the NDS metrics thread"): it is
    a morning section now, in the thread -- texted only when named
    (`--only teams_board --post`)."""

    def test_teams_board_is_in_the_morning_thread(self):
        self.assertNotIn("teams_board", R.ON_REQUEST)
        morning = [s[0] for s in R.thread_sections()]
        self.assertEqual(morning[morning.index("pct_on_board") + 1], "teams_board")
        postable = [s[0] for s in R.postable_sections()]
        self.assertEqual([s for s in postable if s not in R.ON_REQUEST | R.SARA_ONLY], morning)
        for sid in R.HELD_FROM_THREAD | R.RETIRED:
            self.assertNotIn(sid, postable)

    def test_teams_board_texts_only_when_named(self):
        calls = []
        with mock.patch.object(R, "_text_section", lambda *a, **k: calls.append(a[0]) or True):
            state = {}
            R.text_sections({"teams_board": "/x/t.png", "revenue_board": "/x/r.png"},
                            dt.date(2026, 12, 10), state)
            self.assertEqual(calls, ["revenue_board"])
            self.assertNotIn("teams_board", state["texted"])
            calls.clear()
            R.text_sections({"teams_board": "/x/t.png"}, dt.date(2026, 12, 10), state,
                            named={"teams_board"})
            self.assertEqual(calls, ["teams_board"])

    def test_no_text_posts_in_the_thread_only(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            sp = Path(d) / "thread.json"
            sp.write_text('{"ts": "1.2", "posted": ["revenue_board"]}')
            with mock.patch.object(R, "_state_path", return_value=sp), mock.patch.object(R.time, "sleep"), \
                    mock.patch("automations.shared.slack_metrics_post._client") as client, \
                    mock.patch.object(R, "text_sections") as text:
                R.post_thread({"revenue_board": "/x/r.png"}, dt.date(2026, 12, 17), log=lambda _m: None,
                              force=True, named={"revenue_board"}, texts=False)
                text.assert_not_called()
                client.return_value.files_upload_v2.assert_called_once()
                R.post_thread({"revenue_board": "/x/r.png"}, dt.date(2026, 12, 17), log=lambda _m: None,
                              force=True, named={"revenue_board"})
                text.assert_called_once()

    def test_teams_last_week_is_thread_only(self):
        """2026-11-23: last week's team totals -- on request, in the thread,
        never texted (Carlos asked for the thread only)."""
        self.assertIn("teams_last_week", R.ON_REQUEST)
        self.assertNotIn("teams_last_week", [s[0] for s in R.thread_sections()])
        self.assertIn("teams_last_week", [s[0] for s in R.postable_sections()])
        self.assertNotIn("teams_last_week", R.TEXT_SECTIONS)

    def test_a_morning_run_builds_teams_board_not_last_week(self):
        built = []
        with mock.patch.object(R, "SECTIONS", [(sid, e, t, (lambda sid: lambda *a: built.append(sid) or "/x/%s.png" % sid)(sid))
                                               for sid, e, t, _fn in R.SECTIONS]), \
                mock.patch.object(R, "pull", lambda today: "p"), \
                mock.patch.object(R, "load_crew", lambda path: ({}, [])), \
                mock.patch.object(R, "source_for", lambda sid: None):
            self.assertEqual(R.main(["--today", "2026-11-19"]), 0)
            self.assertIn("teams_board", built)
            self.assertNotIn("teams_last_week", built)
            self.assertNotIn("order_log", built)
            self.assertIn("pct_on_board", built)
            built.clear()
            self.assertEqual(R.main(["--today", "2026-11-19", "--only", "teams_board"]), 0)
            self.assertEqual(built, ["teams_board"])


class TeamsBoxRows(unittest.TestCase):
    def _grid(self, names):
        g = [["", "REP", "Current Week"]] + [["", "x"]] * 3
        g.append(["", "Teams — Current Week", "Apps", "Total Head Count", "Leaders",
                  "Entry Level", "In Training", "Sales Avg by Rep"])
        g += [["", n, "1"] for n in names]
        return g

    def test_ends_on_unaccounted_for(self):
        from automations.sales_boards.teams_box import box_rows
        g = self._grid(["AT&T NDS", "Cinthya", "Diego", "Unaccounted For"]) + [["", "something below"]]
        self.assertEqual(box_rows(g), (5, 9, 8))

    def test_a_blank_rank_row_does_not_cut_the_box(self):
        from automations.sales_boards.teams_box import box_rows
        g = self._grid(["AT&T NDS", "Cinthya", "", "Unaccounted For"])
        self.assertEqual(box_rows(g), (5, 9, 8))

    def test_no_closing_row_ends_at_the_last_filled_row(self):
        from automations.sales_boards.teams_box import box_rows
        g = self._grid(["AT&T NDS", "Cinthya", "Diego"]) + [["", ""], ["", "far below"]]
        self.assertEqual(box_rows(g), (5, 8, 8))

    def test_the_picture_leaves_unaccounted_for_on_the_board(self):
        """Carlos 2026-12-11: "The unaccounted-for can stay on the board, but
        we don't need them in the screenshot." """
        from automations.sales_boards.teams_box import box_rows, picture_rows
        g = self._grid(["AT&T NDS", "Cinthya", "Corvex", "Unaccounted For"]) + [["", "something below"]]
        self.assertEqual((picture_rows(g), box_rows(g)), ((5, 8, 8), (5, 9, 8)))     # the live text still reads the whole box
        self.assertEqual(picture_rows(self._grid(["AT&T NDS", "Cinthya", "", "Unaccounted For"])), (5, 7, 8))
        self.assertEqual(picture_rows(self._grid(["AT&T NDS", "Cinthya"])), (5, 7, 8))
        self.assertEqual(picture_rows(self._grid(["AT&T NDS", "Unaccounted For"])), (5, 6, 8))

    def test_no_box_raises(self):
        from automations.sales_boards.teams_box import box_rows
        with self.assertRaises(RuntimeError):
            box_rows([["", "REP"], ["", "Teams"]])


if __name__ == "__main__":
    unittest.main()


class MorningOrder(unittest.TestCase):
    """2026-11-27: 5+6 one picture, Churn Rates and Pending Orders stopped,
    the highlighted NDS Tracker added after the Top 50."""

    def test_the_morning_list(self):
        self.assertEqual([s[0] for s in R.thread_sections()], [
            "day_board", "week_board", "revenue_board", "team_leaderboard", "owner_leaders",
            "pct_on_board", "teams_board",
            "team_activation_week", "team_rep_activation", "activation_by_rep", "activation_by_week",
            "activation_by_week_tableau", "activation_by_team", "customer_churn", "churn_by_rep",
            "rep_tiers", "top_reps", "nds_tracker", "team_tree", "knocks_final"])

    def test_the_stopped_ones_never_post(self):
        postable = [s[0] for s in R.postable_sections()]
        for sid in ("pending_orders", "churn_rates", "activation_overview",
                    "activation_revenue"):
            self.assertIn(sid, R.RETIRED)
            self.assertNotIn(sid, postable)
            self.assertIn(sid, [s[0] for s in R.SECTIONS])   # still previewable

    def test_combined_title_and_source(self):
        titles = {s[0]: s[2] for s in R.SECTIONS}
        self.assertEqual(titles["activation_combined"],
                         "NDS Activation Report + Revenue Overview")
        self.assertEqual(R.source_for("activation_combined"), "Tableau")   # both halves, 2026-12-10
        self.assertEqual(titles["nds_tracker"], "NDS Tracker")
        self.assertIsNone(R.source_for("nds_tracker"))
