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


class Picture(unittest.TestCase):
    """Carlos 2026-12-06: one picture -- Non-BYOD | BYOD | Non-BYOD + BYOD
    column groups, the tier charts on the right, no gray wording, our office
    marked on the charts."""

    def _offices(self):
        c = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        c.views = {"nonbyod": buckets((212, 62, 0, 0), (20, 13, 0, 0)),
                   "byod": buckets((143, 36, 0, 0), (11, 3, 0, 0)),
                   "phones": buckets((355, 98, 0, 0), (31, 16, 0, 0))}
        r = OC.OfficeChurn("Rafael Hidalgo", "D2D", {}, {}, 9)
        r.views = {"phones": buckets((585, 624, 460, 254), (21, 22, 21, 26))}
        return [c, r]

    def test_three_groups_in_order_and_no_subtitle(self):
        page = OC.picture_html(self._offices(), dt.date(2026, 12, 6))
        i_n, i_b, i_c = (page.index(">NON-BYOD<"), page.index(">BYOD<"), page.index(">NON-BYOD + BYOD<"))
        self.assertTrue(i_n < i_b < i_c)
        self.assertIn("WIRELESS CHURN — OWNERS — DECEMBER 6, 2026", page)
        self.assertNotIn('class="sub"', page)
        self.assertNotIn("ICD totals", page)

    def test_cells_and_n_a(self):
        page = OC.picture_html(self._offices(), dt.date(2026, 12, 6))
        self.assertIn("(20/212)", page)        # Carlos Non-BYOD 0-30
        self.assertIn("(11/143)", page)        # Carlos BYOD 0-30
        self.assertIn("(31/355)", page)        # Carlos combined 0-30
        rafael = page[page.index("Rafael Hidalgo"):]
        self.assertEqual(rafael[:rafael.index("</tr>")].count("n/a"), 8)   # no Non-BYOD / BYOD split
        self.assertIn("(21/585)", rafael)

    def test_tier_charts_on_the_right_non_byod_first(self):
        page = OC.picture_html(self._offices(), dt.date(2026, 12, 6))
        table_end = page.index("</table>")
        i_non, i_byod = page.index("Churn Tiers — Port Non-BYOD"), page.index("Churn Tiers — Port BYOD")
        self.assertTrue(table_end < i_non < i_byod)

    def test_our_office_is_marked_on_both_charts(self):
        from automations.nds_churn import comp
        offs = self._offices()
        self.assertEqual(OC.our_tier(offs, "nonbyod"), comp.tier_for(100 * 20 / 212, comp.NONBYOD_0_30))
        self.assertEqual(OC.our_tier(offs, "byod"), comp.tier_for(100 * 11 / 143, comp.BYOD_0_30))
        page = OC.picture_html(offs, dt.date(2026, 12, 6))
        self.assertEqual(page.count("&#9664; now"), 2)
        non = page[page.index("Port Non-BYOD"):page.index("Port BYOD")]
        self.assertIn("Tier %d &#9664; now" % OC.our_tier(offs, "nonbyod"), non)

    def test_no_marker_without_our_office(self):
        page = OC.picture_html(self._offices()[1:], dt.date(2026, 12, 6))
        self.assertNotIn("&#9664; now", page)

    def test_a_short_pull_only_blanks_order_log_numbers(self):
        r = OC.OfficeChurn("Rafael Hidalgo", "D2D", {}, {"wireless": buckets((9, 9, 9, 9), (1, 1, 1, 1))}, 9,
                           covered=60)
        r.views["phones"] = buckets((40, 30, 20, 10), (4, 3, 2, 1))     # his D2D view: complete
        a = OC.OfficeChurn("Atef Choudhury", "D2D", {}, {"wireless": buckets((9, 9, 9, 9), (1, 1, 1, 1))}, 9,
                           covered=60)
        page = OC.table_html([r, a])
        rafael = page[page.index("Rafael Hidalgo"):page.index("Atef Choudhury")]
        self.assertIn("(1/10)", rafael)                                 # 90 Day off Tableau: shown
        atef = page[page.index("Atef Choudhury"):]
        self.assertGreaterEqual(atef.count("n/a"), 8 + 3)              # no split + order-log buckets past 60 days

    def test_order_log_fallback_has_no_air(self):
        o = OC.OfficeChurn("Someone Else", "D2D", {}, {
            "wireless": buckets((10, 0, 0, 0), (1, 0, 0, 0)),
            "byod": buckets((5, 0, 0, 0), (1, 0, 0, 0)),
            "air": buckets((100, 0, 0, 0), (50, 0, 0, 0))}, 9)
        counts, basis = o.counts("phones")
        self.assertEqual((counts["0-30 Day"], basis), ({"act": 15, "disc": 2}, "order log"))
        self.assertEqual(o.counts("nonbyod"), (None, None))
        self.assertEqual(o.counts("byod"), (None, None))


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

    def test_nds_chunks_cover_the_window_with_no_gap_or_overlap(self):
        self.assertEqual((OC.NDS_CHUNKS[0][1], OC.NDS_CHUNKS[-1][0]), (0, OC.LOOKBACK_DAYS))
        for newer, older in zip(OC.NDS_CHUNKS, OC.NDS_CHUNKS[1:]):
            self.assertEqual(older[1], newer[0] + 1)

    def test_nds_long_pull_merges_every_chunk(self):
        from automations.nds_metrics import run as NM
        from automations.office_metrics import nds_orderlog as NO
        today, asked = dt.date(2026, 12, 31), []

        def fake(_today, log=print, days=60, out=None, end=None):
            asked.append(((today - end).days, days))
            return out
        rows = lambda p: [["Owner Name", "Rep", "DTR Status"], ["Jairo Ruiz", p.name.split("_")[2], "Posted"]]
        with mock.patch.object(NM, "pull", side_effect=fake), mock.patch.object(NO, "_read_csv", side_effect=rows):
            _cols, data, _i = OC.pull_nds_long(today, log=lambda m: None)
        self.assertEqual([(b, a) for a, b in asked], list(OC.NDS_CHUNKS))
        self.assertEqual(len({r[1] for r in data}), 5)

    def _pull(self, answers, out):
        """run.pull against a stand-in Tableau; an Exception answer is raised."""
        import contextlib
        from automations.nds_metrics import run as NM
        said, left = [], list(answers)

        def get(_url, timeout=0):
            a = left.pop(0)
            if isinstance(a, Exception):
                raise a
            return mock.Mock(status=200, body=lambda: a)

        @contextlib.contextmanager
        def session(verbose=False):
            page = mock.Mock()
            page.context.request.get = get
            yield page
        with mock.patch("automations.shared.tableau_patchright.tableau_session", session), \
             mock.patch("automations.shared.order_log_columns.translate_bytes", side_effect=lambda b: (b, None)):
            try:
                return NM.pull(dt.date(2026, 12, 31), log=said.append, days=30, out=out), said
            except RuntimeError as e:
                return e, said

    def test_a_dropped_connection_is_tried_again_and_never_logs_the_login(self):
        import tempfile
        from pathlib import Path
        drop = Exception("APIRequestContext.get: socket hang up\nCall log:\n  - cookie: workgroup_session_id=SECRET")
        good = b"Owner Name,Rep,A,B,C,D,E\n" + b"x,y,1,2,3,4,5\n" * 60
        with tempfile.TemporaryDirectory() as td:
            got, said = self._pull([drop, good], Path(td, "o.csv"))
            self.assertEqual(got, Path(td, "o.csv"))
            self.assertIn("socket hang up", " ".join(said))
            err, said2 = self._pull([drop] * 3, Path(td, "p.csv"))
        self.assertIsInstance(err, RuntimeError)
        self.assertNotIn("SECRET", " ".join(said + said2) + str(err))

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

    def test_each_group_gets_its_own_view(self):
        from automations.office_metrics import nds_churn as NC
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)
        pulled = []
        view = {"0-30": {"num": 69.0, "denom": 1382.0}, "30": {"num": 83.0, "denom": 1503.0},
                "60": {"num": 151.0, "denom": 1483.0}, "90": {"num": 199.0, "denom": 1265.0}}
        non = {"0-30": {"num": 60.0, "denom": 1200.0}, "30": {"num": 70.0, "denom": 1300.0},
               "60": {"num": 140.0, "denom": 1300.0}, "90": {"num": 180.0, "denom": 1100.0}}
        byod = {"0-30": {"num": 9.0, "denom": 182.0}}
        with mock.patch.object(OC, "_fresh", return_value=False), \
             mock.patch.object(OC, "_pulled_together", return_value=False), \
             mock.patch.object(OC, "_download", side_effect=lambda url, sheet, out: pulled.append((url, out.name))), \
             mock.patch.object(NC, "_parse", side_effect=lambda path: {
                 "office_total": non if "nonbyod" in path.name else byod if "byod" in path.name else view}):
            views = OC.tableau_views([o], TODAY, log=lambda m: None)
        self.assertEqual(pulled, [
            (NC.CHURN_VIEW_URL, "nds_churn_view_all_2026-11-23.csv"),
            (OC.filtered_url(NC.CHURN_VIEW_URL, value="Non-BYOD"), "nds_churn_view_all_nonbyod_2026-11-23.csv"),
            (OC.filtered_url(NC.CHURN_VIEW_URL, value="BYOD"), "nds_churn_view_all_byod_2026-11-23.csv")])
        self.assertTrue(pulled[2][0].endswith("?Non-BYOD%20or%20BYOD=BYOD&:iid=1"))
        self.assertEqual(views["phones"]["Jairo Ruiz"]["0-30 Day"], {"act": 1382, "disc": 69})
        self.assertEqual(views["nonbyod"]["Jairo Ruiz"]["90 Day"], {"act": 1100, "disc": 180})
        self.assertEqual(views["byod"]["Jairo Ruiz"]["0-30 Day"], {"act": 182, "disc": 9})

    def test_three_files_from_different_hours_are_pulled_again_together(self):
        import os
        import tempfile
        from pathlib import Path
        from automations.office_metrics import nds_churn as NC
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            names = ["nds_churn_view_%s_2026-11-23.csv" % s for s in ("all", "all_nonbyod", "all_byod")]
            for n in names:
                (td / n).write_text("x" * 300)
            os.utime(td / names[0], (1000, 1000))                  # the 9am one
            for n in names[1:]:
                os.utime(td / n, (1000 + 8 * 3600, 1000 + 8 * 3600))
            pulled = []
            with mock.patch.object(OC, "OUT_DIR", td), \
                 mock.patch.object(OC, "_download", side_effect=lambda url, sheet, out: pulled.append(out.name)), \
                 mock.patch.object(NC, "_parse", return_value={"office_total": {}}):
                OC.tableau_views([o], TODAY, log=lambda m: None)
            self.assertEqual(pulled, names)
            for n in names:                                        # now all from one moment
                os.utime(td / n, (5000, 5000))
            pulled.clear()
            with mock.patch.object(OC, "OUT_DIR", td), \
                 mock.patch.object(OC, "_download", side_effect=lambda url, sheet, out: pulled.append(out.name)), \
                 mock.patch.object(NC, "_parse", return_value={"office_total": {}}):
                OC.tableau_views([o], TODAY, log=lambda m: None)
            self.assertEqual(pulled, [])

    def test_rafael_d2d_view_is_pulled_unfiltered_only(self):
        o = OC.OfficeChurn("Rafael Hidalgo", "D2D", {}, {}, 9)
        from automations.wireless_churn import pull as WL
        with mock.patch.object(OC, "_fresh", return_value=False), \
             mock.patch.object(OC, "_download") as dl, \
             mock.patch.object(WL, "fetch_crosstab") as fetch, \
             mock.patch.object(WL, "parse", return_value={"office_total": {"0-30": {"num": 21.0, "denom": 585.0}}}):
            views = OC.tableau_views([o], TODAY, log=lambda m: None)
        dl.assert_not_called()
        self.assertEqual(fetch.call_count, 1)
        self.assertIn("Rafael Hidalgo", views["phones"])
        self.assertEqual((views["nonbyod"], views["byod"]), ({}, {}))

    def test_a_failed_non_byod_pull_leaves_the_other_table(self):
        from automations.office_metrics import nds_churn as NC
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)

        def dl(url, sheet, out):
            if "nonbyod" in out.name:
                raise RuntimeError("No sheets to select")
        with mock.patch.object(OC, "_fresh", return_value=False), \
             mock.patch.object(OC, "_pulled_together", return_value=False), \
             mock.patch.object(OC, "_download", side_effect=dl), \
             mock.patch.object(NC, "_parse", return_value={"office_total": {"0-30": {"num": 1.0, "denom": 10.0}}}):
            views = OC.tableau_views([o], TODAY, log=lambda m: None)
        self.assertIn("Jairo Ruiz", views["phones"])
        self.assertEqual(views["nonbyod"], {})

    def test_view_numbers_no_air(self):
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {"air": buckets((48, 0, 0, 31), (5, 0, 0, 9))}, 9)
        phones = buckets((1382, 1503, 1483, 1265), (69, 83, 151, 199))
        non = buckets((1200, 1300, 1300, 1100), (60, 70, 140, 180))
        byod = buckets((182, 203, 183, 165), (9, 13, 11, 19))
        OC.apply_views([o], {"phones": {"Jairo Ruiz": phones}, "nonbyod": {"Jairo Ruiz": non},
                             "byod": {"Jairo Ruiz": byod}}, log=lambda m: None)
        self.assertEqual(o.counts("phones"), (phones, "tableau"))      # no Air on top any more
        self.assertEqual(o.counts("nonbyod"), (non, "tableau"))
        self.assertEqual(o.counts("byod"), (byod, "tableau"))

    def test_a_filter_that_did_not_take_is_not_shown(self):
        phones = buckets((1382, 1503, 1483, 1265), (69, 83, 151, 199))
        o = OC.OfficeChurn("Jairo Ruiz", "NDS", {}, {}, 9)
        logs = []
        same = {b: dict(v) for b, v in phones.items()}
        OC.apply_views([o], {"phones": {"Jairo Ruiz": phones}, "nonbyod": {"Jairo Ruiz": same},
                             "byod": {"Jairo Ruiz": dict(same)}}, log=logs.append)
        self.assertEqual(o.counts("nonbyod"), (None, None))
        self.assertEqual(o.counts("byod"), (None, None))
        self.assertTrue(any("filter did not take" in m for m in logs))
        self.assertFalse(OC._filter_took(phones, buckets((1400, 1503, 1483, 1265), (69, 83, 151, 199))))
        self.assertTrue(OC._filter_took(phones, buckets((1200, 1503, 1483, 1265), (60, 83, 151, 199))))

    def test_no_byod_view_is_all_minus_non_byod(self):
        phones = buckets((355, 98, 0, 0), (31, 16, 0, 0))
        non = buckets((212, 62, 0, 0), (20, 13, 0, 0))
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        OC.apply_views([o], {"phones": {"Carlos Hidalgo": phones}, "nonbyod": {"Carlos Hidalgo": non}},
                       log=lambda m: None)
        self.assertEqual(o.counts("byod")[0]["0-30 Day"], {"act": 143, "disc": 11})

    def test_a_split_that_does_not_add_up_is_logged(self):
        phones = buckets((355, 98, 0, 0), (31, 16, 0, 0))
        logs = []
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        OC.apply_views([o], {"phones": {"Carlos Hidalgo": phones},
                             "nonbyod": {"Carlos Hidalgo": buckets((212, 62, 0, 0), (20, 13, 0, 0))},
                             "byod": {"Carlos Hidalgo": buckets((140, 36, 0, 0), (11, 3, 0, 0))}},
                       log=logs.append)
        self.assertTrue(any("!= all phones in 0-30 Day" in m for m in logs))


class Thread(unittest.TestCase):
    def test_one_picture_goes_in_the_thread(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": []}   # not in the thread yet
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "picture_png", return_value="/tmp/owner_churn.png"), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client), \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file") as dm:
            OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, thread_ts="9.9")
        dm.assert_not_called()
        self.assertEqual(client.files_upload_v2.call_count, 1)
        kw = client.files_upload_v2.call_args[1]
        self.assertEqual(kw["thread_ts"], "9.9")
        self.assertIn("*Owners — Wireless Churn*", kw["initial_comment"])

    def test_a_rerun_does_not_post_it_again(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": [
            {"ts": "1", "text": "\U0001F43A *Owners — Wireless Churn*\nSource: Tableau"}]}
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "picture_png", return_value="/tmp/owner_churn.png"), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client):
            OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, thread_ts="9.9")
        client.files_upload_v2.assert_not_called()

    def test_older_titles_do_not_block_it(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 9)
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": [
            {"ts": "1", "text": "\U0001F43A *Owners — Wireless Churn (Airs + BYODs)*"},
            {"ts": "2", "text": "\U0001F43A *Owners — Wireless Churn (Non-BYOD)*"}]}
        with mock.patch.object(OC, "read_offices", return_value=([o], [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "picture_png", return_value="/tmp/owner_churn.png"), \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client):
            OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, thread_ts="9.9")
        self.assertEqual(client.files_upload_v2.call_count, 1)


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

        def png(offs, today, out_dir=None, file_name="owner_churn.png"):
            built.append(([o.label for o in offs], file_name))
            return "/tmp/" + file_name
        with mock.patch.object(OC, "read_offices", return_value=(offices, [])), \
             mock.patch.object(OC, "tableau_views", return_value={}), \
             mock.patch.object(OC, "picture_png", side_effect=png), \
             mock.patch.object(OC, "dm_table",
                               side_effect=lambda path, *a, **k: events.append(("dm", path))), \
             mock.patch.object(OC.OW, "post_to_todays_thread",
                               side_effect=lambda path, cap, ts, today, **k: events.append(
                                   ("thread", path, ts, k["title"]))):
            OC.run([o.label for o in offices], dm="U046G04P5LG", log=lambda m: None, today=TODAY,
                   thread_ts="today", thread_owners=thread_owners)
        return built, events

    def test_four_in_the_thread_everyone_in_the_dm(self):
        built, events = self._run(["Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz"])
        four = ["Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz"]
        self.assertEqual(built[0][0][-1], "Rafael Hidalgo")                 # the DM's picture
        self.assertEqual(built[1], (four, "owner_churn_thread.png"))
        self.assertEqual(events, [("dm", "/tmp/owner_churn.png"),
                                  ("thread", "/tmp/owner_churn_thread.png", "today", OC.THREAD_TITLE)])

    def test_no_thread_owners_posts_the_dm_picture(self):
        built, events = self._run(None)
        self.assertEqual(len(built), 1)
        self.assertEqual(events[1][1], "/tmp/owner_churn.png")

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
             mock.patch.object(OC, "picture_png", return_value="/tmp/owner_churn.png"), \
             mock.patch("automations.shared.slack_metrics_post.BOT_TOKEN_PATH") as tok, \
             mock.patch.dict("os.environ", {}, clear=False), \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file",
                        side_effect=lambda *a, **k: sent.append((a, k))):
            import os
            os.environ.pop("SLACK_BOT_TOKEN", None)
            tok.exists.return_value = False
            OC.run(["Carlos Hidalgo"], dm="U046G04P5LG", log=lambda m: None, today=TODAY)
        self.assertEqual([k["user"] for _a, k in sent], ["U046G04P5LG"])
        self.assertEqual(sent[0][0][0], "/tmp/owner_churn.png")
        self.assertIn("Wireless Churn — Carlos", sent[0][1]["comment"])
        self.assertFalse(sent[0][1]["as_bot"])


class TierChart(unittest.TestCase):
    """The NDS CHURN tab's tier charts: Non-BYOD and BYOD targets."""

    def test_non_byod_targets(self):
        from automations.nds_churn import comp
        side = OC.tier_chart_html(False)
        self.assertIn("Churn Tiers — Port Non-BYOD", side)
        self.assertIn("paid at 90-day Tier %d" % comp.notice_90(False), side)
        for t in (4, 3, 2, 1):
            self.assertIn(comp.NONBYOD_0_30_LABEL[t], side)
        oof, infp = comp.payout("4-%d" % comp.notice_90(False), False)
        self.assertIn("$%d / $%d" % (oof, infp), side)

    def test_byod_targets(self):
        from automations.nds_churn import comp
        side = OC.tier_chart_html(True)
        self.assertIn("Churn Tiers — Port BYOD", side)
        for t in (4, 3, 2, 1):
            self.assertIn(comp.BYOD_0_30_LABEL[t], side)

    def test_tiers_best_first_in_the_tab_colours_and_the_marker(self):
        from automations.vantura_churn import fill as VF
        side = OC.tier_chart_html(False, now_tier=2)
        self.assertLess(side.index("Tier 4"), side.index("Tier 1"))
        for colour in (VF.GREEN, VF.GREEN_PALE, VF.AMBER, VF.ROSE):
            self.assertIn(colour, side)
        self.assertIn("Tier 2 &#9664; now", side)
        self.assertEqual(side.count("now"), 1)



class MorningPdfPage(unittest.TestCase):
    """Carlos 2026-12-06: "lets add to the morning report you send via text" --
    Lucy 2 builds the picture off the views alone (~6:20) and drops it into
    the Morning Reports bundle."""

    def test_offices_straight_off_the_views(self):
        views = {"phones": {"Carlos Hidalgo": buckets((355, 98, 0, 0), (31, 16, 0, 0)),
                            "Rafael Hidalgo": buckets((585, 624, 460, 254), (21, 22, 21, 26))},
                 "nonbyod": {"Carlos Hidalgo": buckets((212, 62, 0, 0), (20, 13, 0, 0))},
                 "byod": {"Carlos Hidalgo": buckets((143, 36, 0, 0), (11, 3, 0, 0))}}
        seen = []
        with mock.patch.object(OC, "tableau_views",
                               side_effect=lambda offs, today, log=None, fresh=False: seen.extend(offs) or views):
            found, missing = OC.offices_from_views(["Carlos Hidalgo", "Rafael Hidalgo", "Nobody Here"],
                                                   TODAY, log=lambda m: None)
        self.assertEqual([o.label for o in found], ["Carlos Hidalgo", "Rafael Hidalgo"])
        self.assertEqual(missing, ["Nobody Here"])
        self.assertEqual([o.source for o in seen], ["NDS", "D2D", "NDS"])
        self.assertEqual(found[0].counts("byod")[0]["0-30 Day"], {"act": 143, "disc": 11})

    def test_the_page_goes_into_the_morning_bundle(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 0)
        with mock.patch.object(OC, "offices_from_views", return_value=([o], [])), \
             mock.patch.object(OC, "_this_machine", return_value="Lucy 2"), \
             mock.patch.object(OC, "read_offices") as slow, \
             mock.patch.object(OC, "picture_png", return_value="/tmp/owner_churn.png"), \
             mock.patch("automations.text_bundles.store.drop", return_value={"late": False}) as drop:
            rc = OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, views_only=True,
                        bundle="morning")
        self.assertEqual(rc, 0)
        slow.assert_not_called()                                   # no order-log exports
        drop.assert_called_once_with("BUNDLE:morning:owner_churn", OC.THREAD_TITLE,
                                     ["/tmp/owner_churn.png"])

    def test_a_failed_build_never_holds_the_pdf(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 0)
        with mock.patch.object(OC, "offices_from_views", return_value=([o], [])), \
             mock.patch.object(OC, "_this_machine", return_value="Lucy 2"), \
             mock.patch.object(OC, "picture_png", side_effect=RuntimeError("no Chrome")), \
             mock.patch("automations.text_bundles.store.mark_none") as none:
            with self.assertRaises(RuntimeError):
                OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, views_only=True,
                       bundle="morning")
        none.assert_called_once()
        self.assertEqual(none.call_args[0][:3], ("morning", "owner_churn", TODAY))

    def test_nobody_on_the_views_marks_the_page_empty(self):
        with mock.patch.object(OC, "offices_from_views", return_value=([], ["Carlos Hidalgo"])), \
             mock.patch.object(OC, "_this_machine", return_value="Lucy 2"), \
             mock.patch("automations.text_bundles.store.mark_none") as none:
            rc = OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, views_only=True,
                        bundle="morning")
        self.assertEqual(rc, 1)
        none.assert_called_once()

    def test_flags(self):
        with mock.patch.object(OC, "run", return_value=0) as run:
            OC.entry(["--owner-churn", "Carlos Hidalgo;Khalil", "Mansour", "--views-only",
                      "--bundle", "morning"])
        self.assertEqual(run.call_args[0][0], ["Carlos Hidalgo", "Khalil Mansour"])
        self.assertTrue(run.call_args[1]["views_only"])
        self.assertEqual(run.call_args[1]["bundle"], "morning")

    def test_the_morning_bundle_has_the_page_after_customer_churn(self):
        from automations.text_bundles import config as BC
        parts = [p[0] for p in BC.BUNDLES["morning"]["parts"]]
        self.assertEqual(parts[parts.index("customer_churn") + 1], OC.BUNDLE_PART)



class HandOff(unittest.TestCase):
    """Only Lucy 1's Tableau login sees all four owners; the bundle lives on
    Lucy 2. Lucy 1 hands over the NUMBERS, Lucy 2 draws and drops the page."""

    def _carlos(self):
        o = OC.OfficeChurn("Carlos Hidalgo", "NDS", {}, {}, 0)
        o.views = {"nonbyod": buckets((212, 62, 0, 0), (20, 13, 0, 0)),
                   "byod": buckets((127, 52, 0, 0), (5, 9, 0, 0)),
                   "phones": buckets((339, 114, 0, 0), (25, 22, 0, 0))}
        return o

    def test_payload_round_trip(self):
        p = OC.to_payload([self._carlos()], dt.date(2026, 12, 7))
        s = OC.encode(dict(p, bundle="morning"))
        self.assertTrue(s.startswith("b64:"))
        self.assertNotIn(" ", s)
        offices, day = OC.from_payload(OC.decode(s))
        self.assertEqual(day, dt.date(2026, 12, 7))
        self.assertEqual(offices[0].counts("byod")[0]["0-30 Day"], {"act": 127, "disc": 5})
        self.assertEqual(offices[0].counts("phones")[1], "tableau")

    def test_lucy_1_hands_the_numbers_to_lucy_2(self):
        queued = []
        with mock.patch.object(OC, "offices_from_views", return_value=([self._carlos()], [])), \
             mock.patch.object(OC, "_this_machine", return_value="Lucy 1"), \
             mock.patch.object(OC, "picture_png") as png, \
             mock.patch("automations.day_orchestrator.mini_control.enqueue",
                        side_effect=lambda action, args, **k: queued.append((action, args, k))):
            rc = OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, views_only=True,
                        bundle="morning")
        self.assertEqual(rc, 0)
        png.assert_not_called()                                    # Lucy 2 draws it
        action, args, kw = queued[0]
        self.assertEqual((action, kw["machine"], kw["auto"]), ("rerun", "Lucy 2", True))
        report, flag, payload = args.split(" ")
        self.assertEqual((report, flag), ("nds_metrics_probe", "--owner-churn-deliver"))
        self.assertEqual(OC.decode(payload)["bundle"], "morning")

    def test_lucy_2_draws_and_drops_it(self):
        payload = dict(OC.to_payload([self._carlos()], TODAY), bundle="morning")
        with mock.patch.object(OC, "picture_png", return_value="/tmp/owner_churn.png") as png, \
             mock.patch("automations.text_bundles.store.drop", return_value={}) as drop:
            rc = OC.deliver_entry(["--owner-churn-deliver", OC.encode(payload)])
        self.assertEqual(rc, 0)
        self.assertEqual(png.call_args[0][1], TODAY)
        drop.assert_called_once_with("BUNDLE:morning:owner_churn", OC.THREAD_TITLE, ["/tmp/owner_churn.png"])

    def test_a_failure_on_lucy_1_tells_lucy_2_there_is_no_page(self):
        queued = []
        with mock.patch.object(OC, "offices_from_views", side_effect=RuntimeError("tableau down")), \
             mock.patch.object(OC, "_this_machine", return_value="Lucy 1"), \
             mock.patch("automations.day_orchestrator.mini_control.enqueue",
                        side_effect=lambda action, args, **k: queued.append(args)):
            with self.assertRaises(RuntimeError):
                OC.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, views_only=True,
                       bundle="morning")
        payload = OC.decode(queued[0].split(" ")[2])
        self.assertIn("tableau down", payload["none"])
        with mock.patch("automations.text_bundles.store.mark_none") as none:
            OC.deliver(payload, log=lambda m: None)
        self.assertEqual(none.call_args[0][:3], ("morning", "owner_churn", TODAY))

    def test_a_dry_hand_off_draws_but_never_drops(self):
        queued = []
        with mock.patch.object(OC, "offices_from_views", return_value=([self._carlos()], [])), \
             mock.patch.object(OC, "_this_machine", return_value="Lucy 1"), \
             mock.patch("automations.day_orchestrator.mini_control.enqueue",
                        side_effect=lambda action, args, **k: queued.append(args)):
            OC.entry(["--owner-churn", "Carlos", "Hidalgo", "--views-only", "--bundle", "morning",
                      "--bundle-dry"])
        payload = OC.decode(queued[0].split(" ")[2])
        self.assertTrue(payload["dry"])
        with mock.patch.object(OC, "picture_png", return_value="/tmp/x.png") as png, \
             mock.patch("automations.text_bundles.store.drop") as drop, \
             mock.patch("automations.text_bundles.store.mark_none") as none:
            self.assertEqual(OC.deliver(payload, log=lambda m: None), 0)
        png.assert_called_once()
        drop.assert_not_called()
        none.assert_not_called()

    def test_probe_routes_the_delivery(self):
        from automations.nds_metrics import probe
        with mock.patch.object(OC, "deliver_entry", return_value=0) as de, \
             mock.patch.object(probe, "main", side_effect=AssertionError("phase-0 probe must not run")):
            self.assertEqual(probe._entry(["--owner-churn-deliver", "b64:x"]), 0)
        de.assert_called_once_with(["--owner-churn-deliver", "b64:x"])

    def test_scheduled_on_lucy_1_before_6_with_the_nds_gate(self):
        import json
        from pathlib import Path
        cfg = json.loads((Path(OC.__file__).resolve().parents[1] / "day_orchestrator"
                          / "schedule_config.json").read_text())
        r = cfg["reports"]["owner_churn_pdf"]
        self.assertEqual(r["machine"], "Lucy 1")
        self.assertEqual(r["data_sources"], ["tableau:tracker_nds"])
        # 05:45 since 2026-12-10: the activation page runs behind it and both are in the 6:30 PDF
        self.assertEqual((r["cadence"]["not_before"], r["cadence"]["start_on_time"]), ("05:45", True))
        args = r["base_args"]
        self.assertIn("--views-only", args)
        self.assertEqual(args[args.index("--bundle") + 1], "morning")
        owners = args[args.index("--owner-churn") + 1].split(";")
        self.assertEqual(owners, ["Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz"])



class DayAhead(unittest.TestCase):
    """2026-12-10: Carlos asked for the morning report again at 7pm. Lucy 1's Tableau login was already on 12/11
    (Carlos 0-30 Day 22/360 there, 28/383 on his own login)."""

    def rows(self):
        out, byod = [HDR], dict(device="XT2215-1", plan="BYOD")
        for i, age in enumerate((0, 3, 29, 30, 30, 31, 59, 60, 61, 90, 90, 91, 119, 120, 120, 121)):
            out += ln("A%d" % i, age, status="Disconnected" if i % 3 == 0 else "Posted")
            out += ln("B%d" % i, age, status="Disconnected" if i % 2 else "Posted", **byod)
        return out + ln("TAB", 30, device="iPad Air 11 - 128GB - Blue") + ln("UP", 30, tn="upgrade")

    def on(self, day):
        """An office whose three views are what Tableau would show on `day`."""
        from automations.nds_metrics import owner_weeks as OW
        cols, data, i_owner = OW.load_export(self.rows(), log=lambda m: None)
        rows, _hit = OW.office_rows(cols, data, i_owner, "Khalil Mansour")
        _total, per = OC.office_churn(cols.header, rows, day)
        o = OC.OfficeChurn("Khalil Mansour", "NDS", {}, {}, 0)
        at = lambda cls, b, k: ((per.get(cls) or {}).get(b) or {}).get(k, 0)
        o.views = {"nonbyod": {b: {k: at("wireless", b, k) for k in ("act", "disc")} for b, _l, _h in OC.BUCKETS},
                   "byod": {b: {k: at("byod", b, k) for k in ("act", "disc")} for b, _l, _h in OC.BUCKETS}}
        o.views["phones"] = {b: {k: o.views["nonbyod"][b][k] + o.views["byod"][b][k] for k in ("act", "disc")} for b, _l, _h in OC.BUCKETS}
        return o

    def back(self, o):
        with mock.patch("automations.office_metrics.nds_orderlog._read_csv", return_value=self.rows()):
            return OC.day_back([o], TODAY, log=lambda m: None, path="x.csv")

    def test_tomorrows_buckets_become_todays(self):
        o, want = self.on(TODAY + dt.timedelta(days=1)), self.on(TODAY)
        self.assertNotEqual(o.views, want.views)
        self.assertTrue(self.back(o))
        self.assertEqual(o.views, want.views)                         # every bucket, all three groups

    def test_the_old_buckets_are_this_mornings(self):
        # the order log has old disconnects Tableau leaves out: 60 / 90 Day = the morning pull, if it was on today's date
        o, want = self.on(TODAY + dt.timedelta(days=1)), self.on(TODAY)
        am = {k: {"Khalil Mansour": {b: dict(c, disc=0) for b, c in v.items()}} for k, v in want.views.items()}
        with mock.patch.object(OC, "this_mornings", return_value=am):
            self.assertTrue(self.back(o))
        for kind in OC.KINDS:
            self.assertEqual([o.views[kind][b]["disc"] for b in OC.OLDER], [0, 0])
            for b in ("0-30 Day", "30 Day"):
                self.assertEqual(o.views[kind][b], want.views[kind][b])
        far = {k: {"Khalil Mansour": {b: {"act": c["act"] + 50, "disc": 0} for b, c in v.items()}} for k, v in want.views.items()}
        o = self.on(TODAY + dt.timedelta(days=1))
        with mock.patch.object(OC, "this_mornings", return_value=far):     # another day's file: not used
            self.back(o)
        self.assertEqual(o.views, want.views)

    def test_this_mornings_files_are_only_read(self):
        import tempfile
        from pathlib import Path
        tmp = Path(tempfile.mkdtemp())
        with mock.patch.object(OC, "OUT_DIR", tmp), mock.patch.object(OC, "_download", side_effect=AssertionError("pulled")):
            self.assertEqual(OC.this_mornings([self.on(TODAY)], TODAY), {})

    def test_a_login_on_todays_date_is_left_alone(self):
        o, want = self.on(TODAY), self.on(TODAY)
        self.assertFalse(self.back(o))
        self.assertEqual(o.views, want.views)

    def test_only_a_refresh_looks(self):
        with mock.patch.object(OC, "tableau_views", return_value={}) as tv, mock.patch.object(OC, "day_back") as back:
            OC.offices_from_views(["Khalil Mansour"], TODAY, log=lambda m: None)
            back.assert_not_called()                                  # the 5:45 page: the morning login is on the right day
            OC.offices_from_views(["Khalil Mansour"], TODAY, log=lambda m: None, fresh=True)
            back.assert_called_once()
        self.assertEqual([c[1]["fresh"] for c in tv.call_args_list], [False, True])
        with mock.patch.object(OC, "run", return_value=0) as run:
            OC.entry(["--owner-churn", "Khalil Mansour", "--views-only", "--refresh"])
            self.assertTrue(run.call_args[1]["refresh"])


class ChurnDiag(unittest.TestCase):
    def test_diag_is_routed_and_never_runs_the_report(self):
        with mock.patch.object(OC, "churn_diag", return_value=0) as diag, \
             mock.patch.object(OC, "run") as run:
            OC.entry(["--owner-churn", "Carlos Hidalgo", "--churn-diag"])
        diag.assert_called_once()
        self.assertEqual(diag.call_args[0][0], ["Carlos Hidalgo"])
        run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
