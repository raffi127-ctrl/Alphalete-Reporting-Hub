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

    def test_a_short_first_name_on_the_board(self):
        # 2026-12-14: the board's short first name vs the log's full one
        teams = {"Nick Doe": "Green Team", "Ann One": "Red Team", "Nina Roe": "Blue Team"}
        self.assertEqual(TA.team_of("Nicholas Quinn Doe", teams), "Green Team")
        self.assertEqual(TA.team_of("Nico Roe", teams), TA.UNACCOUNTED)        # Nina is not Nico
        self.assertEqual(TA.team_of("Nicholas Smith", teams), TA.UNACCOUNTED)  # no shared surname
        self.assertEqual(TA.team_of("Annabel One", {"Ann One": "Red", "Anna One": "Blue"}), TA.UNACCOUNTED)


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
        # a morning section + the morning file since 2026-12-14 ("i like this one too")
        self.assertNotIn("activation_by_team", R.ON_REQUEST)
        morning = [s[0] for s in R.thread_sections()]
        self.assertEqual(morning[morning.index("activation_by_week_tableau") + 1], "activation_by_team")
        self.assertIn("activation_by_team", R.TEXT_SECTIONS)
        from automations.b2b_dispositions import config as B
        from automations.text_bundles import config as C
        self.assertEqual(B.TEXT_ROUTES[("NDS METRICS", "nds_activation_by_team")], ["BUNDLE:morning:activation_by_team"])
        ids = [p[0] for p in C.BUNDLES["morning"]["parts"]]
        self.assertEqual(ids[ids.index("team_activation_week") + 1:ids.index("team_activation_week") + 3],
                         ["activation_by_team", "team_rep_activation"])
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



# ------------------------------------------------ the week tables by team ----

def week_tables():
    """log_revenue's per-rep shape: last / this, posted / canceled / pending."""
    return {"last": {"label": "WE 12.13: 12.7 - 12.13",
                     "rows": [{"rep": "Ann One", "posted": 9, "canceled": 1, "pending": 4},
                              {"rep": "Ann Ex", "posted": 3, "canceled": 0, "pending": 1},
                              {"rep": "Bo Two", "posted": 2, "canceled": 2, "pending": 6},
                              {"rep": "Dee Gone", "posted": 5, "canceled": 0, "pending": 0}],
                     "totals": {"posted": 19, "canceled": 3, "pending": 11}},
            "this": {"label": "WE 12.20: 12.14 - 12.20",
                     "rows": [{"rep": "Bo Two", "posted": 0, "canceled": 0, "pending": 6}],
                     "totals": {"posted": 0, "canceled": 0, "pending": 6}}}


class WeekTables(unittest.TestCase):
    def setUp(self):
        self.roster = {"Ann One": ("Red Team", False), "Ann Ex": ("Red Team", True),
                       "Bo Two Long": ("Blue Team", False), "Cy Three": ("", False)}
        self.teams = {k: t for k, (t, _x) in self.roster.items()}

    def test_roster_reads_term(self):
        self.assertEqual(TA.roster_from_grid(grid())["Bo Two Long"], ("Blue Team", True))
        self.assertEqual(TA.roster_from_grid(grid())["Ann One"], ("Red Team", False))
        self.assertEqual(TA.head_counts(self.roster), {"Red Team": 1, "Blue Team": 1})

    def test_summed_by_team_totals_are_everyones(self):
        t, loose = TA.team_week_tables(week_tables(), self.teams, TA.head_counts(self.roster))
        last = {r["rep"]: r for r in t["last"]["rows"]}
        self.assertEqual([r["rep"] for r in t["last"]["rows"]], ["Red Team", "Blue Team"])
        self.assertEqual((last["Red Team"]["posted"], last["Red Team"]["canceled"], last["Red Team"]["pending"]),
                         (12, 1, 5))
        self.assertEqual(t["last"]["totals"], {"posted": 19, "canceled": 3, "pending": 11})   # Dee Gone in
        self.assertEqual(loose, ["Dee Gone"])
        # a team with a line in either week is in both tables
        this = {r["rep"]: r for r in t["this"]["rows"]}
        self.assertEqual(set(this), {"Red Team", "Blue Team"})
        self.assertEqual((this["Red Team"]["posted"], this["Blue Team"]["pending"]), (0, 6))

    def test_colour_is_the_average_per_rep(self):
        t, _ = TA.team_week_tables(week_tables(), self.teams, {"Red Team": 3, "Blue Team": 1})
        last = {r["rep"]: r for r in t["last"]["rows"]}
        self.assertEqual(last["Red Team"]["band"], 4.0)          # 12 posted / 3 reps
        self.assertEqual(last["Blue Team"]["band"], 2.0)
        from automations.box_order_log import png as bpng
        self.assertEqual(bpng._band(last["Red Team"]["band"]), bpng.BANDS[2][1])   # 3+: the reps' yellow

    def test_one_picture_lines_over_dollars(self):
        res = {"tables": week_tables(), "weeks": None}
        with mock.patch("automations.nds_metrics.log_revenue.count_tables", return_value=week_tables()):
            import tempfile
            out = Path(tempfile.mkdtemp()) / "nds_team_activation_week_2026-12-14.png"
            got = TA.build_week(res, TODAY, out, roster=self.roster, log=lambda *_a: None)
        from PIL import Image
        self.assertEqual(got, out)
        lines = Image.open(out.with_name(out.stem + "_lines.png"))
        both = Image.open(out)
        self.assertGreater(both.height, lines.height * 2 - 10)

    def test_footer_names_fit(self):
        self.assertEqual(TA.short_name("Ann Bee Cee Dee"), "Ann Dee")
        self.assertEqual(TA.short_name("Ann Dee"), "Ann Dee")

    def test_renderer_keeps_its_old_footer_and_band(self):
        from automations.box_order_log import png as bpng
        self.assertEqual(bpng._band(9), bpng.BANDS[0][1])


class WeekSection(unittest.TestCase):
    def test_on_request_after_the_per_rep_picture(self):
        sids = [s[0] for s in R.SECTIONS]
        self.assertEqual(sids.index("team_activation_week"), sids.index("activation_combined") + 1)
        # morning sections + the morning file since 2026-12-14 ("replace the ones we currently send")
        self.assertNotIn("team_activation_week", R.ON_REQUEST)
        self.assertIn("team_activation_week", R.TEXT_SECTIONS)
        self.assertIn("activation_combined", R.RETIRED)
        self.assertEqual(R.source_for("team_activation_week"), "Tableau")

    def test_its_reply_is_never_the_per_rep_one(self):
        ours = {"text": "", "files": [{"name": "nds_team_activation_week_2026-12-14.png"}]}
        self.assertTrue(R.reply_is_section(ours, "team_activation_week", "x"))
        self.assertFalse(R.reply_is_section(ours, "activation_combined",
                                            "NDS Activation Report + Revenue Overview"))
        self.assertFalse(R.reply_is_section(ours, "activation_by_team", "y"))



# ------------------------------------------- each team, rep by rep ----

class TeamPages(unittest.TestCase):
    def setUp(self):
        self.teams = {"Ann One": "Red Team", "Ann Ex": "Red Team", "Bo Two Long": "Blue Team"}

    def test_cut_by_team_in_the_sources_order(self):
        t = TA.team_rep_tables(week_tables(), self.teams)
        self.assertEqual(set(t), {"Red Team", "Blue Team"})
        self.assertEqual([r["rep"] for r in t["Red Team"]["last"]["rows"]], ["Ann One", "Ann Ex"])
        self.assertEqual(t["Red Team"]["this"]["rows"], [])
        self.assertEqual([r["rep"] for r in t["Blue Team"]["this"]["rows"]], ["Bo Two"])
        self.assertNotIn("totals", t["Red Team"]["last"])         # TOTAL = the team's own rows

    def test_small_teams_share_a_picture(self):
        sizes = {"Big": 5, "Mid": 4, "Small A": 3, "Small B": 2, "Tiny": 2, "Solo": 1}
        self.assertEqual(TA.group_teams(sizes), [["Big"], ["Mid"], ["Small A", "Small B", "Tiny", "Solo"]])
        self.assertEqual(TA.group_teams(sizes, max_rows=5), [["Big"], ["Mid"], ["Small A", "Small B"],
                                                             ["Tiny", "Solo"]])
        self.assertEqual(TA.group_teams({"Only": 2}), [["Only"]])

    def test_pages_on_disk(self):
        import tempfile
        out_dir = Path(tempfile.mkdtemp())
        res = {"tables": week_tables(), "weeks": None}
        roster = {k: (t, False) for k, t in self.teams.items()}
        with mock.patch("automations.nds_metrics.log_revenue.count_tables", return_value=week_tables()):
            pages = TA.build_team_pages(res, TODAY, out_dir, roster=roster, log=lambda *_a: None)
        self.assertEqual([p.name for p in pages], ["nds_team_rep_activation_2026-12-14_1.png"])  # 2 small teams, 1 page
        from PIL import Image
        self.assertGreater(Image.open(pages[0]).height, 400)

    def test_section(self):
        sids = [s[0] for s in R.SECTIONS]
        self.assertEqual(sids.index("team_rep_activation"), sids.index("team_activation_week") + 1)
        self.assertNotIn("team_rep_activation", R.ON_REQUEST)
        self.assertIn("team_rep_activation", R.TEXT_SECTIONS)
        self.assertEqual(R.source_for("team_rep_activation"), "Tableau")
        ours = {"text": "", "files": [{"name": "nds_team_rep_activation_2026-12-14_1.png"}]}
        self.assertTrue(R.reply_is_section(ours, "team_rep_activation", "x"))
        for other in ("team_activation_week", "activation_combined", "activation_by_team", "activation_by_rep"):
            self.assertFalse(R.reply_is_section(ours, other, "x"), other)



# ------------------------------------------------ four weeks, $ (lines) ----

def _res(labels, money, counts):
    """A log_revenue-shaped result: money / counts = {week: [(rep, posted, canceled, pending)]}."""
    def table(w, rows):
        rs = [{"rep": r, "posted": p, "canceled": c, "pending": o} for r, p, c, o in rows]
        return {"label": labels[w], "rows": rs,
                "totals": {k: sum(x[k] for x in rs) for k in ("posted", "canceled", "pending")}}
    res = {"tables": {w: table(w, money[w]) for w in ("last", "this")}}
    res["_counts"] = {w: table(w, counts[w]) for w in ("last", "this")}
    return res


class FourWeeks(unittest.TestCase):
    def setUp(self):
        self.back = _res({"last": "WE 11.29: 11.23 - 11.29", "this": "WE 12.6: 11.30 - 12.6"},
                         {"last": [("Ann One", 900, 0, 50)], "this": [("Bo Two", 400, 188, 50)]},
                         {"last": [("Ann One", 4, 0, 1)], "this": [("Bo Two", 2, 1, 1)]})
        self.now = _res({"last": "WE 12.13: 12.7 - 12.13", "this": "WE 12.20: 12.14 - 12.20"},
                        {"last": [("Ann One", 1664, 188, 2193), ("Dee Gone", 500, 0, 0)],
                         "this": [("Ann One", 0, 0, 2193), ("Bo Two", 0, 0, 300)]},
                        {"last": [("Ann One", 8, 1, 11), ("Dee Gone", 2, 0, 0)],
                         "this": [("Ann One", 0, 0, 11), ("Bo Two", 0, 0, 2)]})
        self.roster = {"Ann One": ("Red Team", False), "Bo Two Long": ("Blue Team", False)}
        p = mock.patch("automations.nds_metrics.log_revenue.count_tables", side_effect=lambda res: res["_counts"])
        p.start()
        self.addCleanup(p.stop)

    def test_cells(self):
        self.assertEqual(TA.money_n(1664, 8), "$1,664 (8)")
        self.assertEqual(TA.money_n(0, 0), "$0")
        from automations.box_order_log import png as bpng
        self.assertEqual(bpng._fmt_val("$1,664 (8)", True), "$1,664 (8)")
        self.assertEqual(bpng._fmt_val(1664, True), "$1,664")              # numbers as before

    def test_oldest_first_still_open_only_this_week(self):
        weeks = TA.four_weeks(self.now, self.back)
        self.assertEqual([w["title"] for w in weeks], list(TA.WEEK_TITLES))
        self.assertEqual([w["label"][:8] for w in weeks], ["WE 11.29", "WE 12.6:", "WE 12.13", "WE 12.20"])
        self.assertEqual(weeks[2]["reps"]["Ann One"]["posted"], [1664, 8])
        self.assertEqual(weeks[2]["reps"]["Ann One"]["pending"], [0, 0])   # Still Open: this week only
        self.assertEqual(weeks[3]["reps"]["Ann One"]["pending"], [2193, 11])
        self.assertEqual([w["open"] for w in weeks], [False, False, False, True])

    def test_team_board_four_weeks(self):
        import tempfile
        out = Path(tempfile.mkdtemp()) / "nds_team_activation_week_2026-12-14.png"
        drawn = []
        real = TA.grid_png
        with mock.patch.object(TA, "grid_png", side_effect=lambda tables, o, **kw: drawn.append((tables, kw))
                               or real(tables, o, **kw)):
            got = TA.build_week4(self.now, self.back, TODAY, out, roster=self.roster, log=lambda *_a: None)
        self.assertTrue(got.exists())
        tables, kw = drawn[0]
        last = tables[2]
        self.assertEqual([r["rep"] for r in last["rows"]], ["Red Team"])            # Dee Gone: total only
        self.assertEqual(last["rows"][0]["posted"], "$1,664 (8)")
        self.assertEqual(last["totals"]["posted"], "$2,164 (10)")                  # everyone
        self.assertEqual(kw["footer"], ["Dee Gone"])
        self.assertEqual(tables[3]["rows"][0]["pending"], "$2,193 (11)")

    def test_team_pages_four_weeks(self):
        import tempfile
        out_dir = Path(tempfile.mkdtemp())
        pages = TA.build_team_pages4(self.now, self.back, TODAY, out_dir, roster=self.roster, log=lambda *_a: None)
        self.assertEqual([p.name for p in pages], ["nds_team_rep_activation_2026-12-14_1.png"])   # two small teams
        from PIL import Image
        self.assertGreater(Image.open(pages[0]).height, 800)



class MorningFile(unittest.TestCase):
    """2026-12-14: the team boards replace the Activation Report + Revenue
    Overview in the thread AND the morning file; each team page is a page."""

    def test_parts_and_routes(self):
        from automations.b2b_dispositions import config as B
        from automations.text_bundles import config as C
        parts = C.BUNDLES["morning"]["parts"]
        ids = [p[0] for p in parts]
        days = dict((p[0], p[2]) for p in parts)
        self.assertEqual(ids[ids.index("activation_combined") + 1:ids.index("activation_combined") + 4],
                         ["team_activation_week", "activation_by_team", "team_rep_activation"])
        self.assertEqual(days["activation_combined"], [])                 # never waited for
        self.assertEqual(days["team_activation_week"], C.ALL_DAYS)
        self.assertIn(("morning", "team_rep_activation"), C.PAGE_PER_IMAGE)
        for sid in ("team_activation_week", "team_rep_activation"):
            self.assertEqual(B.TEXT_ROUTES[("NDS METRICS", "nds_" + sid)], ["BUNDLE:morning:" + sid])
        morning = [s[0] for s in R.thread_sections()]
        self.assertNotIn("activation_combined", morning)
        self.assertEqual(morning[morning.index("teams_board") + 1:morning.index("teams_board") + 3],
                         ["team_activation_week", "team_rep_activation"])

    def test_a_heading_per_team_page(self):
        pics = TA.Pages([Path("/x/1.png"), Path("/x/2.png")])
        pics.headings = ["NDS Activation Report + Revenue — Red", "NDS Activation Report + Revenue — Blue + Green"]
        sent = []
        with mock.patch.object(R, "_text_section", lambda sid, title, paths, today, log=print, headings=None:
                               sent.append((sid, paths, headings)) or True):
            R.text_sections({"team_rep_activation": pics}, TODAY, {})
        (sid, paths, heads), = sent
        self.assertEqual(paths, [Path("/x/1.png"), Path("/x/2.png")])
        self.assertEqual(heads, pics.headings)

    def test_spec_title_is_a_line_per_page(self):
        made = {}
        with mock.patch("automations.b2b_dispositions.text_post.spec_has_routes", return_value=True), \
                mock.patch("automations.b2b_dispositions.text_post.write_manifest",
                           side_effect=lambda spec, d, n: made.update(spec) or Path("/x/m.json")), \
                mock.patch("automations.day_orchestrator.text_outbox.drop", lambda *a, **k: None):
            R._text_section("team_rep_activation", "x", ["/x/1.png", "/x/2.png"], TODAY, log=lambda *_a: None,
                            headings=["H1", "H2"])
        self.assertEqual(made["title"].split("\n"), ["H1 — December 14", "H2 — December 14"])


if __name__ == "__main__":
    unittest.main()
