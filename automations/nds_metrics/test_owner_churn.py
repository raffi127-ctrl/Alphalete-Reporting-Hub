"""owner_churn: wireless churn ICD totals per owner in Tableau's buckets
(Carlos 2026-11-23: "do the same table for wireless churn ... What tableau
churn reports look at"). Since 2026-12-06 two tables, no Air: "lets make a
table for non byod and make one with non byod and byod together. if tableau
doesnt count air lets just not look at its churn"."""
import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics import owner_churn as OC

TODAY = dt.date(2026, 11, 23)
HDR = ["Owner & Office", "Rep", "Customer Name", "sp.Order Date (copy)",
       "Product Type (Broken Out)", "DTR Status", "spe.dtr Posted Date", "spe.Name",
       "spe.TN Type", "Device Description", "Wireless Installment Plan", "Measure Names"]
KHALIL = "KHALIL MANSOUR\r [alphalete management group, inc. dba hab]"


def ln(spe, posted_days_ago, status="Posted", prod="WIRELESS", tn="port",
       device="iPhone 17 - 256GB - Black", plan="Next36", owner=KHALIL):
    posted = TODAY - dt.timedelta(days=posted_days_ago)
    od = posted - dt.timedelta(days=3)
    row = [owner, "Rep A", "Cust " + spe, od.strftime("%m/%d/%Y"), prod, status,
           posted.strftime("%m/%d/%Y"), spe, tn, device, plan]
    return [row + [m] for m in ("Sales (All) (1)", "Unit Count")]


def export():
    rows = [HDR]
    rows += ln("S1", 5)                                    # 0-30 phone, active
    rows += ln("S2", 10, status="Disconnected")            # 0-30 phone, churned
    rows += ln("S3", 12, device="XT2215-1", plan="BYOD")   # 0-30 BYOD
    rows += ln("S4", 20, prod="AIR", tn="", device="", plan="")    # 0-30 Air
    rows += ln("S5", 15, prod="NEW INTERNET", tn="", device="", plan="")  # fiber: out
    rows += ln("S6", 8, tn="upgrade")                      # upgrade: out
    rows += ln("S7", 9, device="iPad Air 11 - 128GB - Blue")       # tablet: out
    rows += ln("S8", 45, status="Disconnected", device="SM-S921U BYO", plan="BYOD")  # 30 Day
    rows += ln("S9", 75)                                   # 60 Day
    rows += ln("S10", 100, status="Disconnected", prod="AIR", tn="", device="", plan="")  # 90 Day
    rows += ln("S11", 130)                                 # past 120: out
    rows += ln("S12", 5, status="Shipped")                 # not activated: out
    return rows


class Counting(unittest.TestCase):
    def setUp(self):
        from automations.nds_metrics import owner_weeks as OW
        cols, data, i_owner = OW.load_export(export(), log=lambda m: None)
        rows, _hit = OW.office_rows(cols, data, i_owner, "Khalil Mansour")
        self.total, self.per_cls = OC.office_churn(cols.header, rows, TODAY)

    def test_buckets_and_what_counts(self):
        t = self.total
        self.assertEqual((t["0-30 Day"]["disc"], t["0-30 Day"]["act"]), (1, 4))  # S1 S2 S3 S4
        self.assertEqual((t["30 Day"]["disc"], t["30 Day"]["act"]), (1, 1))      # S8
        self.assertEqual((t["60 Day"]["disc"], t["60 Day"]["act"]), (0, 1))      # S9
        self.assertEqual((t["90 Day"]["disc"], t["90 Day"]["act"]), (1, 1))      # S10 (Air)

    def test_airs_and_byods_are_in(self):
        self.assertEqual(self.per_cls["byod"]["0-30 Day"]["act"], 1)
        self.assertEqual(self.per_cls["air"]["0-30 Day"]["act"], 1)
        self.assertEqual(self.per_cls["wireless"]["0-30 Day"]["act"], 2)


def buckets(acts, discs):
    return {b: {"act": a, "disc": d}
            for b, a, d in zip(("0-30 Day", "30 Day", "60 Day", "90 Day"), acts, discs)}


def render_spy(got):
    return lambda title, sub, columns, rows, out, side_html="": got.update(
        title=title, sub=sub, columns=columns, rows=rows, out=out, side=side_html) or out


class Picture(unittest.TestCase):
    def test_one_row_per_owner_tableau_bucket_columns(self):
        o1 = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        o1.views["phones"] = {"0-30 Day": {"act": 50, "disc": 2}, "30 Day": {"act": 0, "disc": 0}}
        o2 = OC.OfficeChurn("Rafael Hidalgo", "D2D", {}, {}, 9)
        o2.views["phones"] = {"0-30 Day": {"act": 40, "disc": 4}}
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", render_spy(got)):
            OC.summary_png([o1, o2], TODAY, "phones", out_dir=mock.MagicMock())
        self.assertEqual(got["title"], "WIRELESS CHURN — OWNERS (NON-BYOD + BYOD)")
        self.assertEqual(got["columns"], ["0-30 Day", "30 Day", "60 Day", "90 Day"])
        self.assertEqual([r[0] for r in got["rows"]], ["Carlos Hidalgo", "Rafael Hidalgo"])
        c = got["rows"][0][3]["0-30 Day"]
        self.assertEqual((c["disc"], c["act"], c["rate"], c["color"]), ("2", "50", "4.0%", "Yellow"))
        self.assertEqual(got["rows"][0][3]["30 Day"], {})      # nothing activated: blank
        self.assertIn("Rafael: his office's D2D wireless churn view", got["sub"])
        self.assertIn("Airs not counted", got["sub"])

    def test_non_byod_table_and_its_n_a(self):
        o1 = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        o1.views["nonbyod"] = buckets((239, 6, 0, 0), (33, 0, 0, 0))
        o2 = OC.OfficeChurn("Atef Choudhury", "D2D", {}, {"wireless": buckets((9, 9, 9, 9), (1, 1, 1, 1))}, 9)
        got, out_dir = {}, mock.MagicMock()
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", render_spy(got)):
            OC.summary_png([o1, o2], TODAY, "nonbyod", out_dir=out_dir)
        self.assertEqual(got["title"], "WIRELESS CHURN — OWNERS (NON-BYOD)")
        self.assertEqual(got["rows"][0][3]["0-30 Day"]["rate"], "13.8%")
        # never our own BYOD split: no Tableau Non-BYOD number = n/a
        self.assertEqual(got["rows"][1][3]["0-30 Day"], {"rate": "n/a", "color": ""})
        self.assertIn("n/a = Atef: no Non-BYOD number on Tableau", got["sub"])
        self.assertIn("filtered to Non-BYOD", got["sub"])
        self.assertEqual(out_dir.__truediv__.call_args[0][0], "owner_churn_nonbyod.png")

    def test_a_short_pull_only_blanks_order_log_numbers(self):
        o1 = OC.OfficeChurn("Rafael Hidalgo", "D2D", {}, {"wireless": buckets((9, 9, 9, 9), (1, 1, 1, 1))}, 9,
                            covered=60)
        o1.views["phones"] = buckets((40, 30, 20, 10), (4, 3, 2, 1))     # his D2D view: complete
        o2 = OC.OfficeChurn("Atef Choudhury", "D2D", {}, {"wireless": buckets((9, 9, 9, 9), (1, 1, 1, 1))}, 9,
                            covered=60)
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", render_spy(got)):
            OC.summary_png([o1, o2], TODAY, "phones", out_dir=mock.MagicMock())
        self.assertEqual(got["rows"][0][3]["90 Day"]["rate"], "10.0%")
        self.assertEqual(got["rows"][1][3]["90 Day"], {"rate": "n/a", "color": ""})

    def test_order_log_fallback_has_no_air(self):
        o = OC.OfficeChurn("Someone Else", "D2D", {}, {
            "wireless": buckets((10, 0, 0, 0), (1, 0, 0, 0)),
            "byod": buckets((5, 0, 0, 0), (1, 0, 0, 0)),
            "air": buckets((100, 0, 0, 0), (50, 0, 0, 0))}, 9)
        counts, basis = o.counts("phones")
        self.assertEqual((counts["0-30 Day"], basis), ({"act": 15, "disc": 2}, "order log"))
        self.assertEqual(o.counts("nonbyod"), (None, None))
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", render_spy(got)):
            OC.summary_png([o], TODAY, "phones", out_dir=mock.MagicMock())
        self.assertIn("Someone: counted off the order log", got["sub"])


class Coverage(unittest.TestCase):
    """The 150-day D2D crosstab times out; a shorter pull blanks the buckets it
    cannot reach instead of undercounting them."""

    def test_short_window_blanks_the_old_buckets(self):
        total = {b: {"act": 10, "disc": 1} for b, _lo, _hi in OC.BUCKETS}
        got = OC.cells(total, covered=105)
        self.assertEqual(got["0-30 Day"]["rate"], "10.0%")
        self.assertEqual(got["60 Day"]["rate"], "10.0%")         # 90 + 15 <= 105
        self.assertEqual(got["90 Day"], {"rate": "n/a", "color": ""})
        got = OC.cells(total, covered=60)
        self.assertEqual(got["30 Day"], {"rate": "n/a", "color": ""})
        self.assertEqual(OC.cells(total)["90 Day"]["rate"], "10.0%")   # 150 days: all

    def test_chunks_walk_back_contiguously(self):
        self.assertEqual(OC.D2D_CHUNKS[0][1], 61)                # right after the 60-day pull
        self.assertEqual(OC.D2D_CHUNKS[1][1], OC.D2D_CHUNKS[0][0] + 1)
        self.assertEqual(OC.D2D_CHUNKS[-1][0], OC.LOOKBACK_DAYS)

    def test_merge_lines_up_columns_by_name(self):
        import tempfile
        from pathlib import Path
        a = [["Owner Name", "Rep", "DTR Status"], ["Rafael Hidalgo", "A", "Posted"]]
        b = [["Rep", "Owner Name", "DTR Status"], ["B", "Rafael Hidalgo", "Disconnected"]]
        with tempfile.TemporaryDirectory() as td:
            pa, pb = Path(td, "a.csv"), Path(td, "b.csv")
            pa.write_text("x")
            pb.write_text("x")
            with mock.patch("automations.commission_sheet.sources.read_crosstab",
                            side_effect=lambda p: a if Path(p).name == "a.csv" else b):
                cols, data, i_owner = OC.load_merged([pa, pb], log=lambda m: None)
        self.assertEqual(cols.header, ["Owner Name", "Rep", "DTR Status"])
        self.assertEqual(data, [["Rafael Hidalgo", "A", "Posted"],
                                ["Rafael Hidalgo", "B", "Disconnected"]])


class TableauViews(unittest.TestCase):
    """Both tables come off Tableau's own churn view: unfiltered for Non-BYOD +
    BYOD, the "Non-BYOD or BYOD" filter set in the link for Non-BYOD."""

    def test_filtered_link(self):
        from automations.office_metrics import nds_churn as NC
        url = OC.filtered_url(NC.CHURN_VIEW_URL)
        self.assertTrue(url.startswith(NC.CHURN_VIEW_URL.split("?")[0] + "?"))
        self.assertTrue(url.endswith("?Non-BYOD%20or%20BYOD=Non-BYOD&:iid=1"))
        self.assertEqual(url.count("?"), 1)

    def test_each_table_gets_its_own_view(self):
        from automations.office_metrics import nds_churn as NC
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)
        pulled = []
        view = {"0-30": {"num": 69.0, "denom": 1382.0}, "30": {"num": 83.0, "denom": 1503.0},
                "60": {"num": 151.0, "denom": 1483.0}, "90": {"num": 199.0, "denom": 1265.0}}
        non = {"0-30": {"num": 60.0, "denom": 1200.0}, "30": {"num": 70.0, "denom": 1300.0},
               "60": {"num": 140.0, "denom": 1300.0}, "90": {"num": 180.0, "denom": 1100.0}}
        with mock.patch.object(OC, "_fresh", return_value=False), \
             mock.patch.object(OC, "_download", side_effect=lambda url, sheet, out: pulled.append((url, out.name))), \
             mock.patch.object(NC, "_parse", side_effect=lambda path: {
                 "office_total": non if "nonbyod" in path.name else view}):
            views = OC.tableau_views([o], TODAY, log=lambda m: None)
        self.assertEqual(pulled[0], (NC.CHURN_VIEW_URL, "nds_churn_view_all_2026-11-23.csv"))
        self.assertEqual(pulled[1], (OC.filtered_url(NC.CHURN_VIEW_URL),
                                     "nds_churn_view_all_nonbyod_2026-11-23.csv"))
        self.assertEqual(views["phones"]["Jairo Ruiz"]["0-30 Day"], {"act": 1382, "disc": 69})
        self.assertEqual(views["nonbyod"]["Jairo Ruiz"]["90 Day"], {"act": 1100, "disc": 180})

    def test_a_failed_non_byod_pull_leaves_the_other_table(self):
        from automations.office_metrics import nds_churn as NC
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)

        def dl(url, sheet, out):
            if "nonbyod" in out.name:
                raise RuntimeError("No sheets to select")
        with mock.patch.object(OC, "_fresh", return_value=False), \
             mock.patch.object(OC, "_download", side_effect=dl), \
             mock.patch.object(NC, "_parse", return_value={"office_total": {"0-30": {"num": 1.0, "denom": 10.0}}}):
            views = OC.tableau_views([o], TODAY, log=lambda m: None)
        self.assertIn("Jairo Ruiz", views["phones"])
        self.assertEqual(views["nonbyod"], {})

    def test_view_numbers_no_air(self):
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {"air": buckets((48, 0, 0, 31), (5, 0, 0, 9))}, 9)
        phones = buckets((1382, 1503, 1483, 1265), (69, 83, 151, 199))
        non = buckets((1200, 1300, 1300, 1100), (60, 70, 140, 180))
        OC.apply_views([o], {"phones": {"Jairo Ruiz": phones}, "nonbyod": {"Jairo Ruiz": non}},
                       log=lambda m: None)
        self.assertEqual(o.counts("phones"), (phones, "tableau"))      # no Air on top any more
        self.assertEqual(o.counts("nonbyod"), (non, "tableau"))

    def test_a_filter_that_did_not_take_is_not_shown_as_non_byod(self):
        phones = buckets((1382, 1503, 1483, 1265), (69, 83, 151, 199))
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)
        logs = []
        OC.apply_views([o], {"phones": {"Jairo Ruiz": phones},
                             "nonbyod": {"Jairo Ruiz": {b: dict(v) for b, v in phones.items()}}},
                       log=logs.append)
        self.assertEqual(o.counts("nonbyod"), (None, None))
        self.assertTrue(any("filter did not take" in m for m in logs))
        self.assertFalse(OC._filter_took(phones, buckets((1400, 1503, 1483, 1265), (69, 83, 151, 199))))
        self.assertTrue(OC._filter_took(phones, buckets((1200, 1503, 1483, 1265), (60, 83, 151, 199))))


class Thread(unittest.TestCase):
    def test_both_tables_go_in_the_thread_non_byod_first(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": []}   # not in the thread yet
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "summary_png", side_effect=lambda offs, today, kind, **k: "/tmp/%s.png" % kind), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client), \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file") as dm:
            OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, thread_ts="9.9")
        dm.assert_not_called()
        calls = [c[1] for c in client.files_upload_v2.call_args_list]
        self.assertEqual([c["thread_ts"] for c in calls], ["9.9", "9.9"])
        self.assertEqual([c["file_uploads"][0]["file"] for c in calls], ["/tmp/nonbyod.png", "/tmp/phones.png"])
        self.assertIn("*Owners — Wireless Churn (Non-BYOD)*", calls[0]["initial_comment"])
        self.assertIn("*Owners — Wireless Churn (Non-BYOD + BYOD)*", calls[1]["initial_comment"])

    def test_a_rerun_does_not_post_either_again(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": [
            {"ts": "1", "text": "\U0001F43A *Owners — Wireless Churn (Non-BYOD + BYOD)*"},
            {"ts": "2", "text": "\U0001F43A *Owners — Wireless Churn (Non-BYOD)*"}]}
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "summary_png", side_effect=lambda offs, today, kind, **k: "/tmp/%s.png" % kind), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client):
            OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, thread_ts="9.9")
        client.files_upload_v2.assert_not_called()

    def test_only_the_new_table_counts_as_posted(self):
        # the old single table's title must not block the Non-BYOD + BYOD one
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": [
            {"ts": "1", "text": "\U0001F43A *Owners — Wireless Churn (Airs + BYODs)*"}]}
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "summary_png", side_effect=lambda offs, today, kind, **k: "/tmp/%s.png" % kind), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client):
            OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, thread_ts="9.9")
        self.assertEqual(client.files_upload_v2.call_count, 2)


class ThreadOwners(unittest.TestCase):
    """Carlos 2026-12-01: "post on the nds metrics thread as well moving
    forward. also post the churn for me khlail colten jiaro as well" -- the
    thread's copy has those four, the DM keeps every owner."""

    def _offices(self):
        return [OC.OfficeChurn(n, "D2D" if n.startswith("Rafael") else "NDS",
                               {"0-30 Day": {"act": 10, "disc": 1}}, {}, 9)
                for n in ("Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz",
                          "Rafael Hidalgo")]

    def _run(self, thread_owners):
        offices = self._offices()
        built, events = [], []

        def png(offs, today, kind, out_dir=None, file_name=None):
            name = file_name or "owner_churn_%s.png" % kind
            built.append(([o.label for o in offs], name))
            return "/tmp/" + name
        with mock.patch.object(OC, "read_offices", return_value=(offices, [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "summary_png", side_effect=png), \
             mock.patch.object(OC, "dm_table",
                               side_effect=lambda paths, *a, **k: events.append(("dm", paths))), \
             mock.patch.object(OC.OW, "post_to_todays_thread",
                               side_effect=lambda path, cap, ts, today, **k: events.append(
                                   ("thread", path, ts, k["title"]))):
            OC.run([o.label for o in offices], dm="U046G04P5LG", log=lambda m: None, today=TODAY,
                   thread_ts="today", thread_owners=thread_owners)
        return built, events

    def test_four_in_the_thread_everyone_in_the_dm(self):
        built, events = self._run(["Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz"])
        four = ["Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz"]
        self.assertEqual(built[0][0][-1], "Rafael Hidalgo")                 # the DM's tables
        self.assertEqual(built[2:], [(four, "owner_churn_nonbyod_thread.png"),
                                     (four, "owner_churn_phones_thread.png")])
        self.assertEqual(events, [
            ("dm", {"nonbyod": "/tmp/owner_churn_nonbyod.png", "phones": "/tmp/owner_churn_phones.png"}),
            ("thread", "/tmp/owner_churn_nonbyod_thread.png", "today", OC.THREAD_TITLES["nonbyod"]),
            ("thread", "/tmp/owner_churn_phones_thread.png", "today", OC.THREAD_TITLES["phones"])])

    def test_no_thread_owners_posts_the_dm_tables(self):
        built, events = self._run(None)
        self.assertEqual(len(built), 2)
        self.assertEqual([e[1] for e in events[1:]], ["/tmp/owner_churn_nonbyod.png",
                                                      "/tmp/owner_churn_phones.png"])

    def test_flags(self):
        with mock.patch.object(OC, "run", return_value=0) as run:
            OC.entry(["--owner-churn", "Carlos Hidalgo;Rafael Hidalgo", "--dm", "U1", "--thread-ts",
                      "today", "--thread-owners", "Carlos Hidalgo;Khalil", "Mansour", "--force"])
        kw = run.call_args[1]
        self.assertEqual(run.call_args[0][0], ["Carlos Hidalgo", "Rafael Hidalgo"])
        self.assertEqual((kw["thread_ts"], kw["thread_owners"], kw["force"]),
                         ("today", ["Carlos Hidalgo", "Khalil Mansour"], True))


class Entry(unittest.TestCase):
    def test_names_and_dm(self):
        with mock.patch.object(OC, "run", return_value=0) as run:
            OC.entry(["--owner-churn", "Carlos Hidalgo;Khalil", "Mansour", "--dm", "U1"])
        self.assertEqual(run.call_args[0][0], ["Carlos Hidalgo", "Khalil Mansour"])
        self.assertEqual(run.call_args[1]["dm"], "U1")

    def test_dm_only_to_the_id_given_and_from_the_metrics_token_without_a_bot(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        sent = []
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "summary_png", side_effect=lambda offs, today, kind, **k: "/tmp/%s.png" % kind), \
             mock.patch("automations.shared.slack_metrics_post.BOT_TOKEN_PATH") as tok, \
             mock.patch.dict("os.environ", {}, clear=False), \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file",
                        side_effect=lambda *a, **k: sent.append((a, k))):
            import os
            os.environ.pop("SLACK_BOT_TOKEN", None)
            tok.exists.return_value = False
            OC.run(["Carlos Hidalgo"], dm="U046G04P5LG", log=lambda m: None, today=TODAY)
        self.assertEqual([k["user"] for _a, k in sent], ["U046G04P5LG", "U046G04P5LG"])
        self.assertEqual([a[0] for a, _k in sent], ["/tmp/nonbyod.png", "/tmp/phones.png"])
        self.assertIn("Wireless Churn (Non-BYOD) — Carlos", sent[0][1]["comment"])
        self.assertIn("Wireless Churn (Non-BYOD + BYOD) — Carlos", sent[1][1]["comment"])
        self.assertFalse(sent[0][1]["as_bot"])



class TierChart(unittest.TestCase):
    """Carlos 2026-12-06: the tier breakdown to the right of each table, the
    Non-BYOD targets beside Non-BYOD, the BYOD targets beside the combined one."""

    def _side(self, kind):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", render_spy(got)):
            OC.summary_png([o], TODAY, kind, out_dir=mock.MagicMock())
        return got["side"]

    def test_non_byod_table_gets_the_non_byod_targets(self):
        from automations.nds_churn import comp
        side = self._side("nonbyod")
        self.assertIn("Churn Tiers — Port Non-BYOD", side)
        self.assertIn("paid at 90-day Tier %d" % comp.notice_90(False), side)
        for t in (4, 3, 2, 1):
            self.assertIn(comp.NONBYOD_0_30_LABEL[t], side)
        oof, infp = comp.payout("4-%d" % comp.notice_90(False), False)
        self.assertIn("$%d / $%d" % (oof, infp), side)
        self.assertNotIn(comp.BYOD_0_30_LABEL[4], side)

    def test_combined_table_gets_the_byod_targets(self):
        from automations.nds_churn import comp
        side = self._side("phones")
        self.assertIn("Churn Tiers — Port BYOD", side)
        for t in (4, 3, 2, 1):
            self.assertIn(comp.BYOD_0_30_LABEL[t], side)
        oof, infp = comp.payout("1-%d" % comp.notice_90(True), True)
        self.assertIn("$%d / $%d" % (oof, infp), side)

    def test_tiers_best_first_in_the_tab_colours(self):
        from automations.vantura_churn import fill as VF
        side = OC.tier_chart_html(False)
        self.assertLess(side.index("Tier 4"), side.index("Tier 1"))
        for colour in (VF.GREEN, VF.GREEN_PALE, VF.AMBER, VF.ROSE):
            self.assertIn(colour, side)


class RendererSidePanel(unittest.TestCase):
    def test_no_side_panel_is_the_old_page(self):
        from automations.b2b_metrics import rep_boards as RB
        pages = []
        with mock.patch.object(RB, "_capture_board", side_effect=lambda html, out: pages.append(html) or out):
            RB.render_table_png("T", "S", ["A"], [("x", "", False, {"A": {"rate": "1%"}})], mock.MagicMock())
        self.assertNotIn("display:flex", pages[0])
        self.assertIn("<div class=\"sub\">S</div><table>", pages[0])

    def test_side_panel_sits_right_of_the_table(self):
        from automations.b2b_metrics import rep_boards as RB
        pages = []
        with mock.patch.object(RB, "_capture_board", side_effect=lambda html, out: pages.append(html) or out):
            RB.render_table_png("T", "S", ["A"], [("x", "", False, {"A": {"rate": "1%"}})], mock.MagicMock(),
                                side_html="<table id='side'></table>")
        html = pages[0]
        self.assertIn("display:flex", html)
        self.assertLess(html.index("<tr><th"), html.index("id='side'"))


if __name__ == "__main__":
    unittest.main()
