"""owner_weeks: the crew's week-ending activation board for another owner's
whole office (Carlos 2026-11-23: "Make me an activation rate by week ending
for Khalil Colten Jairo and Rafael and send to me only on slack")."""
import collections
import datetime as dt
import unittest
from unittest import mock

from automations.nds_metrics import activation_by_week as AW
from automations.nds_metrics import owner_weeks as OW
from automations.nds_metrics.run import Cols

TODAY = dt.date(2026, 11, 23)          # a Monday
HDR = ["Owner & Office", "Rep", "sp.Order Date (copy)", "DTR Status",
       "Product Type (Broken Out)", "sp.SPM Number", "spe.Name", "Measure Names",
       "Measure Values"]
KHALIL = "KHALIL MANSOUR\r [alphalete management group, inc. dba hab]"
JAIRO = "JAIRO RUIZ\r [profits management, inc.]"
OTHER = "DAIGHN DUNN\r [veritas management, inc.]"


def line(owner, rep, od, st, prod="WIRELESS", spm="SPM1", spe="SPE-1"):
    return [[owner, rep, od, st, prod, spm, spe, m, "1"]
            for m in ("Sales (All) (1)", "Unit Count")]


def export():
    rows = [["junk title"], HDR]
    rows += line(KHALIL, "Amet Shemo", "11/17/2026", "Posted", spm="A", spe="SPE-1")
    rows += line(KHALIL, "Amet Shemo", "11/17/2026", "Shipped", spm="A", spe="SPE-2")
    rows += line(KHALIL, "Yazn Allahham", "11/10/2026", "Canceled", spm="B", spe="SPE-3")
    rows += line(KHALIL, "Yazn Allahham", "11/10/2026", "Disconnected", spm="B", spe="SPE-4")
    rows += line(KHALIL, "Old Rep", "10/01/2026", "Posted", spm="C", spe="SPE-5")
    rows += line(KHALIL, "Amet Shemo", "11/18/2026", "Posted", prod="AIR", spm="D", spe="SPE-6")
    rows += line(JAIRO, "Some Rep", "11/18/2026", "Posted", spm="E", spe="SPE-7")
    rows += line(OTHER, "Abdul Rafay Sheikh", "11/18/2026", "Posted", spm="F", spe="SPE-8")
    return rows


class Matching(unittest.TestCase):
    LABELS = [KHALIL, JAIRO, OTHER, "CARLOS HIDALGO TX\r [alphalete specialized marketing inc(tx]"]

    def test_full_and_first_names(self):
        self.assertEqual(OW.match_owner("Jairo Ruiz", self.LABELS), [JAIRO])
        self.assertEqual(OW.match_owner("khalil", self.LABELS), [KHALIL])
        self.assertEqual(OW.match_owner("Carlos Hidalgo", self.LABELS), [self.LABELS[3]])

    def test_owner_name_only_not_the_business_or_a_rep(self):
        # 'alphalete' is in Khalil's business name, 'Rafay' a rep -- neither is an owner
        self.assertEqual(OW.match_owner("Alphalete", self.LABELS), [])
        self.assertEqual(OW.match_owner("Rafael Hidalgo", self.LABELS), [])
        self.assertEqual(OW.owner_name(KHALIL), "KHALIL MANSOUR")


class Counting(unittest.TestCase):
    def setUp(self):
        self.cols, self.data, self.i_owner = OW.load_export(export(), log=lambda m: None)

    def test_measure_rows_collapse_to_one_per_line(self):
        self.assertEqual(len(self.data), 8)

    def test_whole_office_wireless_by_week(self):
        rows, hit = OW.office_rows(self.cols, self.data, self.i_owner, "Khalil Mansour")
        self.assertEqual(hit, [KHALIL])
        weeks, data = AW.aggregate_tableau(self.cols, rows, TODAY,
                                           since=TODAY - dt.timedelta(days=60))
        self.assertEqual(weeks, [dt.date(2026, 10, 4), dt.date(2026, 11, 15),
                                 dt.date(2026, 11, 22)])
        wk = data[AW.TOTAL][dt.date(2026, 11, 22)]
        self.assertEqual((wk["lines"], wk["activated"], wk["pending"]), (2, 1, 1))   # AIR left out
        wk = data[AW.TOTAL][dt.date(2026, 11, 15)]
        self.assertEqual((wk["activated"], wk["cancelled"], wk["churned"]), (1, 1, 1))
        self.assertNotIn("Some Rep", data)                      # Jairo's rep stays on Jairo's

    def test_crews_nds_floor_is_still_the_default(self):
        rows, _ = OW.office_rows(self.cols, self.data, self.i_owner, "Khalil")
        weeks, _ = AW.aggregate_tableau(self.cols, rows, TODAY)
        self.assertNotIn(dt.date(2026, 10, 4), weeks)           # before NDS_SINCE 10/19

    def test_fiber_log_counts_every_product(self):
        rows, _ = OW.office_rows(self.cols, self.data, self.i_owner, "Khalil")
        _w, data = AW.aggregate_tableau(self.cols, rows, TODAY, wireless_only=False)
        self.assertEqual(data[AW.TOTAL][dt.date(2026, 11, 22)]["lines"], 3)    # + the AIR line


class ActiveNotPosted(unittest.TestCase):
    """AT&T's posting stopped after the morning of 12/4/2026 for every office.
    Carlos 2026-12-09: "remake ... all the stuff that uses the order log" -- a
    line SaraPlus shows Active counts as activated, posted or not."""

    DAY = dt.date(2026, 12, 10)
    HDR = ["Owner & Office", "Rep", "sp.Order Date (copy)", "DTR Status", "spe.Status",
           "Product Type (Broken Out)", "sp.SPM Number", "spe.Name", "cl.DD Date"]
    ROWS = [   # rep, ordered, DTR Status, spe.Status, product, deposit
        ("A", "12/2/2026", "Confirmed", "Active", "WIRELESS", "12/6/2026"),
        ("A", "12/3/2026", "", "Active", "WIRELESS", "12/6/2026"),
        ("A", "12/4/2026", "Shipped", "Active", "WIRELESS", ""),
        ("A", "12/1/2026", "Posted", "Active", "WIRELESS", "12/6/2026"),
        ("B", "12/4/2026", "", "Disconnected", "WIRELESS", ""),
        ("B", "12/4/2026", "Shipped", "Shipped", "WIRELESS", ""),
        ("B", "12/4/2026", "Canceled", "Active", "WIRELESS", ""),
        ("B", "11/24/2026", "Confirmed", "Active", "WIRELESS", "12/6/2026"),
        ("B", "12/4/2026", "", "Active", "AIR", ""),
    ]

    def _export(self, owner=KHALIL, hdr=None):
        hdr = hdr or self.HDR
        out = [hdr]
        for i, (rep, od, dtr, spe, prod, dd) in enumerate(self.ROWS):
            full = dict(zip(self.HDR, [owner, rep, od, dtr, spe, prod, "SPM%d" % i, "S%d" % i, dd]))
            out.append([full[h] for h in hdr])
        return out

    def _office(self, owner, query, export, d2d=None):
        import tempfile
        from pathlib import Path
        logs = []
        with tempfile.TemporaryDirectory() as td:
            n, d = Path(td, "nds.csv"), Path(td, "d2d.csv")
            n.write_text("x")
            d.write_text("x")
            with mock.patch("automations.office_metrics.nds_orderlog._read_csv", return_value=export), \
                 mock.patch("automations.commission_sheet.sources.read_crosstab", return_value=d2d):
                offices, missing = OW.read_offices([query], self.DAY, log=logs.append, nds_path=n, d2d_path=d)
        self.assertEqual(missing, [])
        return offices[0], logs

    def test_lines_saraplus_shows_active_count(self):
        o, logs = self._office(KHALIL, "Khalil Mansour", self._export())
        wk = o.data[AW.TOTAL][dt.date(2026, 12, 6)]
        # 1 posted + 3 Active not posted + 1 that went active and fell; the AIR line is not a phone
        self.assertEqual((wk["lines"], wk["activated"], wk["churned"], wk["pending"], wk["cancelled"]),
                         (7, 5, 1, 1, 1))
        self.assertEqual(o.data[AW.TOTAL][dt.date(2026, 11, 29)]["activated"], 1)
        said = [m for m in logs if "not posted, counted as activated" in m]
        self.assertEqual(len(said), 1, logs)
        self.assertIn("4 line(s)", said[0])
        self.assertIn("(+1 Disconnected)", said[0])
        self.assertIn("3 of them already paid", said[0])
        self.assertIn("11/29=1, 12/06=4", said[0])

    def test_what_att_settled_is_left_alone(self):
        cols = Cols(self.HDR)
        rows = self._export()[1:]
        before = [list(r) for r in rows]
        out, n = OW.live_lines(cols, rows, log=lambda m: None)
        self.assertEqual([r[3] for r in out], ["Posted", "Posted", "Posted", "Posted", "Disconnected",
                                               "Shipped", "Canceled", "Posted", ""])
        self.assertEqual((n["active"], n["disconnected"], n["paid"]), (4, 1, 3))
        self.assertEqual(rows, before)                          # the export's own rows never change
        again, n2 = OW.live_lines(cols, out, log=lambda m: None)
        self.assertEqual((again, sum(n2.values())), (out, 0))   # AT&T caught up = nothing to move

    def test_no_saraplus_status_on_the_export(self):
        hdr = [h for h in self.HDR if h != "spe.Status"]
        o, logs = self._office(KHALIL, "Khalil Mansour", self._export(hdr=hdr))
        self.assertEqual(o.data[AW.TOTAL][dt.date(2026, 12, 6)]["activated"], 1)    # AT&T's posting only
        self.assertTrue(any("AT&T's posting only" in m for m in logs), logs)

    def test_a_short_row(self):
        hdr = ["spe.Status", "Rep", "sp.Order Date (copy)", "Product Type (Broken Out)", "DTR Status"]
        out, n = OW.live_lines(Cols(hdr), [["Active", "A", "12/4/2026", "WIRELESS"]], log=lambda m: None)
        self.assertEqual((out[0][4], n["active"]), ("Posted", 1))

    def test_rafaels_d2d_phones_too(self):
        hdr = ["Owner Name"] + self.HDR[1:]
        d2d = [hdr] + self._export(owner="Rafael Hidalgo")[1:]
        o, _ = self._office("Rafael Hidalgo", "Rafael Hidalgo", export(), d2d=d2d)
        self.assertEqual(o.campaign, "D2D")
        self.assertEqual(o.data[AW.TOTAL][dt.date(2026, 12, 6)]["activated"], 5)

    def test_both_pictures_say_what_counts(self):
        o, _ = self._office(KHALIL, "Khalil Mansour", self._export())
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png",
                        lambda title, sub, columns, rows, out: got.update(sub=sub, rows=rows) or out):
            OW.summary_png([o], self.DAY, out_dir=mock.MagicMock())
        self.assertIn(OW.ACTIVATED_IS, got["sub"])
        self.assertEqual(got["rows"][0][3]["WE 12/6"]["rate"], "71.4%")
        self.assertIn(OW.ACTIVATED_IS, OW._sub(o, self.DAY))


class Board(unittest.TestCase):
    def _rows(self, **kw):
        cols, data, i_owner = OW.load_export(export(), log=lambda m: None)
        rows, _ = OW.office_rows(cols, data, i_owner, "Khalil")
        weeks, agg = AW.aggregate_tableau(cols, rows, TODAY,
                                          since=TODAY - dt.timedelta(days=60))
        weeks = weeks[-2:]                                      # 'Old Rep' sold before these
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png",
                        lambda title, sub, columns, rows, out: got.update(
                            title=title, rows=rows, columns=columns) or out):
            AW.render(weeks, agg, mock.Mock(), today=TODAY, **kw)
        return got

    def test_office_total_label_and_quiet_reps_dropped(self):
        got = self._rows(total_label="Office Total", active_reps_only=True)
        labels = [r[0] for r in got["rows"]]
        self.assertTrue(labels[0].startswith("Office Total (all reps)"), labels)
        self.assertNotIn("Old Rep", labels)
        self.assertIn("Amet Shemo", labels)

    def test_crew_board_unchanged_by_default(self):
        got = self._rows()
        labels = [r[0] for r in got["rows"]]
        self.assertTrue(labels[0].startswith("Crew Total (all reps)"), labels)
        self.assertIn("Old Rep", labels)                        # the crew board keeps every rep row

    def test_summary_is_one_row_per_owner(self):
        o1 = OW.Office("Khalil", "Khalil Mansour", "NDS",
                       [dt.date(2026, 11, 15), dt.date(2026, 11, 22)],
                       {AW.TOTAL: {dt.date(2026, 11, 22): {"lines": 4, "activated": 3}}})
        o2 = OW.Office("Rafael", "Rafael Hidalgo", "D2D", [dt.date(2026, 11, 22)],
                       {AW.TOTAL: {dt.date(2026, 11, 22): {"lines": 2, "activated": 1}}})
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png",
                        lambda title, sub, columns, rows, out: got.update(
                            rows=rows, columns=columns) or out):
            OW.summary_png([o1, o2], TODAY, out_dir=mock.MagicMock())
        self.assertEqual(got["columns"], ["WE 11/22", "WE 11/15"])        # newest on the left
        self.assertEqual([r[0] for r in got["rows"]], ["Khalil Mansour", "Rafael Hidalgo"])
        self.assertEqual(got["rows"][0][3]["WE 11/22"]["rate"], "75.0%")


class D2DFallback(unittest.TestCase):
    """Rafael has no NDS code: his PHONES come off the D2D order log (Carlos
    2026-11-23: "Rafael sells wireless phones so you should be able to see
    phones on his order log as well") -- wireless lines only, like NDS."""

    def test_rafael_wireless_lines_off_the_d2d_log(self):
        import tempfile
        from pathlib import Path
        d2d = [["Owner Name", "Rep", "sp.Order Date (copy)", "DTR Status",
                "Product Type (Broken Out)", "sp.SPM Number", "spe.Name"],
               ["Rafael Hidalgo", "Jorge Gramajo", "11/17/2026", "Posted", "WIRELESS", "R1", "S1"],
               ["Rafael Hidalgo", "Jorge Gramajo", "11/17/2026", "Shipped", "WIRELESS", "R1", "S2"],
               ["Rafael Hidalgo", "Jorge Gramajo", "11/17/2026", "Posted", "NEW INTERNET", "R1", "S3"],
               ["Rafael Hidalgo", "Jon Smith", "11/18/2026", "Confirmed", "VIDEO", "R2", "S4"]]
        with tempfile.TemporaryDirectory() as td:
            n, d = Path(td, "nds.csv"), Path(td, "d2d.csv")
            n.write_text("x")
            d.write_text("x")
            with mock.patch("automations.office_metrics.nds_orderlog._read_csv",
                            return_value=export()), \
                 mock.patch("automations.commission_sheet.sources.read_crosstab",
                            return_value=d2d):
                offices, missing = OW.read_offices(["Khalil Mansour", "Rafael Hidalgo"], TODAY,
                                                   log=lambda m: None, nds_path=n, d2d_path=d)
        self.assertEqual(missing, [])
        raf = offices[1]
        self.assertEqual((raf.label, raf.campaign), ("Rafael Hidalgo", "D2D"))
        wk = raf.data[AW.TOTAL][dt.date(2026, 11, 22)]
        self.assertEqual((wk["lines"], wk["activated"], wk["pending"]), (2, 1, 1))  # phones only
        self.assertNotIn("Jon Smith", raf.data)                 # a video-only rep has no row
        self.assertEqual(OW.board_name(raf), "Wireless Activation Rate by Week Ending")
        self.assertEqual(OW.board_name(offices[0]), "NDS Activation Rate by Week Ending")


class Dm(unittest.TestCase):
    def _send(self, bot_token: bool):
        import collections
        o = OW.Office("Khalil", "Khalil Mansour", "NDS", [dt.date(2026, 11, 22)],
                      {AW.TOTAL: {dt.date(2026, 11, 22): collections.Counter(lines=4, activated=3)}})
        sent = []
        with mock.patch.object(OW, "read_offices", return_value=([o], [])), \
             mock.patch.object(OW, "summary_png", return_value="/tmp/s.png"), \
             mock.patch.object(OW, "owner_png", return_value="/tmp/k.png"), \
             mock.patch("automations.shared.slack_metrics_post.BOT_TOKEN_PATH") as tok, \
             mock.patch.dict("os.environ", {}, clear=False), \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file",
                        side_effect=lambda *a, **k: sent.append(k)):
            import os
            os.environ.pop("SLACK_BOT_TOKEN", None)
            tok.exists.return_value = bot_token
            OW.run(["Khalil"], dm="U046G04P5LG", log=lambda m: None, today=TODAY)
        return sent

    def test_only_carlos_gets_it_from_lucy(self):
        sent = self._send(bot_token=True)
        self.assertEqual([k["user"] for k in sent], ["U046G04P5LG", "U046G04P5LG"])
        self.assertTrue(all(k["as_bot"] for k in sent))

    def test_no_bot_token_falls_back_to_the_metrics_token(self):
        sent = self._send(bot_token=False)
        self.assertEqual(len(sent), 2)
        self.assertFalse(any(k["as_bot"] for k in sent))


class AddCarlos(unittest.TestCase):
    """Carlos 2026-11-23 on the owners summary: "I like this one. Add me to it"."""

    def test_label_is_the_name_asked(self):
        tx = "CARLOS HIDALGO TX\r [alphalete specialized marketing inc(tx]"
        self.assertEqual(OW._label("Carlos Hidalgo", tx), "Carlos Hidalgo")
        self.assertEqual(OW._label("khalil", KHALIL), "Khalil Mansour")

    def test_summary_only_sends_just_the_summary(self):
        import collections
        o = OW.Office("Carlos Hidalgo", "Carlos Hidalgo", "NDS", [dt.date(2026, 11, 22)],
                      {AW.TOTAL: {dt.date(2026, 11, 22): collections.Counter(lines=4, activated=3)}})
        sent = []
        with mock.patch.object(OW, "read_offices", return_value=([o], [])), \
             mock.patch.object(OW, "summary_png", return_value="/tmp/s.png"), \
             mock.patch.object(OW, "owner_png") as board, \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file",
                        side_effect=lambda *a, **k: sent.append(k)):
            OW.run(["Carlos Hidalgo"], dm="U046G04P5LG", log=lambda m: None, today=TODAY,
                   summary_only=True)
        board.assert_not_called()
        self.assertEqual(len(sent), 1)
        self.assertIn("Carlos", sent[0]["comment"])

    def test_flag(self):
        with mock.patch.object(OW, "run", return_value=0) as run:
            OW.entry(["--owner-weeks", "Carlos Hidalgo;Khalil Mansour", "--summary-only",
                      "--dm", "U1"])
        self.assertEqual(run.call_args[0][0], ["Carlos Hidalgo", "Khalil Mansour"])
        self.assertTrue(run.call_args[1]["summary_only"])


class Thread(unittest.TestCase):
    """Carlos 2026-11-23: "Send the churn and activation of totals on the nDS
    metrics thread" -- the summary as a reply in that thread, nothing else."""

    def test_summary_goes_in_the_thread_only(self):
        import collections
        o = OW.Office("Carlos Hidalgo", "Carlos Hidalgo", "NDS", [dt.date(2026, 11, 22)],
                      {AW.TOTAL: {dt.date(2026, 11, 22): collections.Counter(lines=4, activated=3)}})
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": []}   # not in the thread yet
        with mock.patch.object(OW, "read_offices", return_value=([o], [])), \
             mock.patch.object(OW, "summary_png", return_value="/tmp/s.png"), \
             mock.patch.object(OW, "owner_png") as board, \
             mock.patch("automations.shared.slack_metrics_post._client", return_value=client), \
             mock.patch("automations.shared.slack_metrics_post.dm_user_with_file") as dm:
            OW.run(["Carlos Hidalgo"], log=lambda m: None, today=TODAY, summary_only=True,
                   thread_ts="1795440292.801759")
        board.assert_not_called()
        dm.assert_not_called()
        kw = client.files_upload_v2.call_args[1]
        self.assertEqual((kw["channel"], kw["thread_ts"]), ("C07J46MQNUX", "1795440292.801759"))
        self.assertIn("Activation Rate by Week Ending", kw["initial_comment"])

    def test_flag(self):
        with mock.patch.object(OW, "run", return_value=0) as run:
            OW.entry(["--owner-weeks", "Carlos Hidalgo", "--summary-only", "--thread-ts", "1.2"])
        self.assertEqual(run.call_args[1]["thread_ts"], "1.2")
        self.assertIsNone(run.call_args[1]["dm"])


class SixWeeksNewestLeft(unittest.TestCase):
    """Carlos 2026-12-01: "the activation report by WE can you make it the last
    6 weeks of activations instead. make the most recent week on the far left"."""

    WEEKS = [dt.date(2026, 10, 11) + dt.timedelta(days=7 * i) for i in range(8)]   # 10/11 .. 11/29

    def _office(self, label, weeks):
        import collections
        return OW.Office(label, label, "NDS", list(weeks),
                         {AW.TOTAL: {we: collections.Counter(lines=4, activated=2) for we in weeks}})

    def test_six_weeks_newest_first(self):
        got = OW.summary_weeks([self._office("A", self.WEEKS[:7]), self._office("B", self.WEEKS[3:])])
        self.assertEqual(got, sorted(self.WEEKS, reverse=True)[:6])
        self.assertEqual(got[0], dt.date(2026, 11, 29))
        self.assertEqual(len(got), OW.SUMMARY_WEEKS)

    def test_summary_columns_newest_on_the_left(self):
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png",
                        lambda title, sub, columns, rows, out: got.update(
                            columns=columns, sub=sub) or out):
            OW.summary_png([self._office("Khalil Mansour", self.WEEKS)], dt.date(2026, 12, 1),
                           out_dir=mock.MagicMock())
        self.assertEqual(got["columns"], ["WE 11/29", "WE 11/22", "WE 11/15", "WE 11/8",
                                          "WE 11/1", "WE 10/25"])
        self.assertIn("last 6 weeks, newest on the left", got["sub"])

    def test_in_progress_week_is_the_far_left_column(self):
        weeks = self.WEEKS[2:] + [dt.date(2026, 12, 6)]
        got = {}
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png",
                        lambda title, sub, columns, rows, out: got.update(columns=columns) or out):
            OW.summary_png([self._office("Jairo Ruiz", weeks)], dt.date(2026, 12, 1),
                           out_dir=mock.MagicMock())
        self.assertEqual(got["columns"][0], "WE 12/6*")
        self.assertEqual(len(got["columns"]), 6)

    def test_each_office_is_read_six_weeks_deep(self):
        import tempfile
        from pathlib import Path
        seen = []
        real = AW.aggregate_tableau

        def spy(*a, **k):
            seen.append(k.get("weeks"))
            return real(*a, **k)
        with tempfile.TemporaryDirectory() as td:
            n = Path(td, "nds.csv")
            n.write_text("x")
            with mock.patch("automations.office_metrics.nds_orderlog._read_csv",
                            return_value=export()), \
                 mock.patch.object(AW, "aggregate_tableau", side_effect=spy):
                OW.read_offices(["Khalil Mansour"], TODAY, log=lambda m: None, nds_path=n)
        self.assertEqual(seen, [6])

    def test_owner_board_newest_first_too(self):
        o = self._office("Colten Wright", self.WEEKS)
        with mock.patch.object(AW, "render", return_value="x") as render:
            OW.owner_png(o, dt.date(2026, 12, 1), out_dir=mock.MagicMock())
        self.assertEqual(render.call_args[0][0][0], dt.date(2026, 11, 29))

    def test_crews_own_boards_match_the_owners(self):
        # Carlos 2026-12-06: the crew's two boards went to the owners' shape
        self.assertEqual(AW.WEEKS, OW.SUMMARY_WEEKS)
        self.assertEqual(AW.WEEKS, 6)
        weeks = [dt.date(2026, 11, 22), dt.date(2026, 12, 6), dt.date(2026, 11, 29)]
        self.assertEqual(AW.newest_first(weeks), OW.newest_first(weeks))


class TodaysThread(unittest.TestCase):
    """Carlos 2026-12-01: "post on the nds metrics thread as well moving
    forward" -- the 9:00 job on Lucy 1 finds that day's thread itself."""

    DAY = dt.date(2026, 12, 1)
    HEADER = "NDS Metrics — December 01, 2026"

    def _client(self, pages):
        c = mock.Mock()
        c.conversations_history.side_effect = [{"messages": p} for p in pages]
        return c

    def test_header_matches_the_thread_nds_metrics_opens(self):
        from automations.nds_metrics import run as R
        self.assertEqual(R.thread_header(self.DAY), self.HEADER)

    def test_finds_the_parent_in_the_channel(self):
        c = self._client([[{"ts": "9.1", "text": "Week Tables"},
                           {"ts": "7.5", "text": self.HEADER, "thread_ts": "7.5"},
                           {"ts": "8.2", "text": self.HEADER, "thread_ts": "7.5"}]])  # a reply sent to the channel
        ts = OW.todays_thread_ts(self.DAY, client=c, wait_s=0, log=lambda m: None)
        self.assertEqual(ts, "7.5")
        self.assertEqual(c.conversations_history.call_args[1]["channel"], "C07J46MQNUX")

    def test_waits_for_a_late_thread(self):
        c = self._client([[], [{"ts": "7.5", "text": self.HEADER}]])
        naps = []
        ts = OW.todays_thread_ts(self.DAY, client=c, wait_s=1800, poll_s=300,
                                 log=lambda m: None, sleep=naps.append)
        self.assertEqual((ts, naps), ("7.5", [300]))

    def test_no_thread_gives_up(self):
        c = mock.Mock()
        c.conversations_history.return_value = {"messages": []}
        with mock.patch("time.time", side_effect=[0, 0, 300, 600]):
            ts = OW.todays_thread_ts(self.DAY, client=c, wait_s=600, poll_s=300,
                                     log=lambda m: None, sleep=lambda s: None)
        self.assertIsNone(ts)

    def test_a_literal_ts_is_used_as_is(self):
        with mock.patch.object(OW, "todays_thread_ts") as find:
            self.assertEqual(OW.resolve_thread_ts("1795440292.801759", self.DAY), "1795440292.801759")
        find.assert_not_called()

    def _post(self, replies, force=False):
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": [{"ts": "7.5"}] + replies}
        with mock.patch("automations.shared.slack_metrics_post._client", return_value=client):
            posted = OW.post_to_thread("/x/owner_weeks_summary.png", "cap", "7.5",
                                       log=lambda m: None, title=OW.THREAD_TITLE, force=force)
        return posted, client

    def test_posts_once(self):
        posted, client = self._post([{"ts": "7.6", "text": ":spiral_calendar_pad: *Owners — Activation "
                                                          "Rate by Week Ending*\nSource: Tableau"}])
        self.assertFalse(posted)
        client.files_upload_v2.assert_not_called()
        posted, client = self._post([{"ts": "7.6", "text": "", "files": [{"name": "owner_weeks_summary.png"}]}])
        self.assertFalse(posted)
        posted, client = self._post([{"ts": "7.6", "text": "*NDS Activation Rate by Week Ending (Tableau)*"}])
        self.assertTrue(posted)
        posted, client = self._post([{"ts": "7.6", "files": [{"name": "owner_weeks_summary.png"}]}], force=True)
        self.assertTrue(posted)

    def test_dm_first_then_the_thread(self):
        import collections
        o = OW.Office("Carlos Hidalgo", "Carlos Hidalgo", "NDS", [dt.date(2026, 11, 29)],
                      {AW.TOTAL: {dt.date(2026, 11, 29): collections.Counter(lines=4, activated=3)}})
        order = []
        with mock.patch.object(OW, "read_offices", return_value=([o], [])), \
             mock.patch.object(OW, "summary_png", return_value="/tmp/s.png"), \
             mock.patch.object(OW, "dm_shots", side_effect=lambda *a, **k: order.append("dm")), \
             mock.patch.object(OW, "post_to_todays_thread",
                               side_effect=lambda *a, **k: order.append(("thread", a[2], k["title"]))):
            OW.run(["Carlos Hidalgo"], dm="U046G04P5LG", log=lambda m: None, today=self.DAY,
                   summary_only=True, thread_ts="today")
        self.assertEqual(order, ["dm", ("thread", "today", OW.THREAD_TITLE)])

    def test_no_thread_still_dms_and_exits_clean(self):
        import collections
        o = OW.Office("Carlos Hidalgo", "Carlos Hidalgo", "NDS", [dt.date(2026, 11, 29)],
                      {AW.TOTAL: {dt.date(2026, 11, 29): collections.Counter(lines=4, activated=3)}})
        with mock.patch.object(OW, "read_offices", return_value=([o], [])), \
             mock.patch.object(OW, "summary_png", return_value="/tmp/s.png"), \
             mock.patch.object(OW, "dm_shots") as dm, \
             mock.patch.object(OW, "todays_thread_ts", return_value=None), \
             mock.patch.object(OW, "post_to_thread") as post:
            rc = OW.run(["Carlos Hidalgo"], dm="U1", log=lambda m: None, today=self.DAY,
                        summary_only=True, thread_ts="today")
        self.assertEqual(rc, 0)
        dm.assert_called_once()
        post.assert_not_called()

    def test_flags(self):
        with mock.patch.object(OW, "run", return_value=0) as run:
            OW.entry(["--owner-weeks", "Carlos Hidalgo", "--summary-only", "--dm", "U1",
                      "--thread-ts", "today", "--force"])
        self.assertEqual(run.call_args[1]["thread_ts"], "today")
        self.assertTrue(run.call_args[1]["force"])
        self.assertIsNone(run.call_args[1]["thread_owners"])

    def test_thread_owners_flag(self):
        with mock.patch.object(OW, "run", return_value=0) as run:
            OW.entry(["--owner-weeks", "Carlos Hidalgo;Atef Choudhury", "--summary-only", "--dm", "U1",
                      "--thread-ts", "today", "--thread-owners", "Carlos", "Hidalgo;Khalil Mansour"])
        self.assertEqual(run.call_args[0][0], ["Carlos Hidalgo", "Atef Choudhury"])
        self.assertEqual(run.call_args[1]["thread_owners"], ["Carlos Hidalgo", "Khalil Mansour"])

    def _two(self):
        import collections

        def office(name):
            return OW.Office(name, name, "NDS", [dt.date(2026, 11, 29)],
                             {AW.TOTAL: {dt.date(2026, 11, 29): collections.Counter(lines=4, activated=3)}})
        return [office("Carlos Hidalgo"), office("Atef Choudhury")]

    def _run_two(self, thread_owners):
        """-> (the pictures built, what was DM'd, what went in the thread)."""
        built = []

        def png(offices, today, out_dir=None, file_name="owner_weeks_summary.png"):
            built.append(([o.label for o in offices], file_name))
            return "/tmp/" + file_name
        with mock.patch.object(OW, "read_offices", return_value=(self._two(), [])), \
             mock.patch.object(OW, "summary_png", side_effect=png), \
             mock.patch.object(OW, "dm_shots") as dm, \
             mock.patch.object(OW, "post_to_todays_thread") as post:
            rc = OW.run(["Carlos Hidalgo", "Atef Choudhury"], dm="U1", log=lambda m: None,
                        today=self.DAY, summary_only=True, thread_ts="today",
                        thread_owners=thread_owners)
        self.assertEqual(rc, 0)
        return built, dm.call_args[0][0], (post.call_args[0][0] if post.called else None)

    def test_thread_copy_leaves_out_an_owner_the_dm_keeps(self):
        """Carlos 2026-12-03 added Atef to the report he is sent; the thread's
        table keeps the owners it had."""
        built, dmd, threaded = self._run_two(["Carlos Hidalgo"])
        self.assertEqual(built, [(["Carlos Hidalgo", "Atef Choudhury"], "owner_weeks_summary.png"),
                                 (["Carlos Hidalgo"], "owner_weeks_thread.png")])
        self.assertEqual(dmd, [("summary", "/tmp/owner_weeks_summary.png")])
        self.assertEqual(threaded, "/tmp/owner_weeks_thread.png")

    def test_no_thread_owners_posts_the_dm_table(self):
        built, _dmd, threaded = self._run_two(None)
        self.assertEqual(len(built), 1)
        self.assertEqual(threaded, "/tmp/owner_weeks_summary.png")

    def test_thread_owners_matching_nobody_posts_nothing(self):
        _built, dmd, threaded = self._run_two(["Somebody Else"])
        self.assertEqual(dmd, [("summary", "/tmp/owner_weeks_summary.png")])
        self.assertIsNone(threaded)

    def test_the_morning_job_sends_atef_to_carlos_only(self):
        from pathlib import Path
        sh = (Path(__file__).resolve().parents[2] / "deploy" / "owner_tables_dm.sh").read_text()
        var = dict(m.groups() for m in __import__("re").finditer(r'(?m)^([A-Z_]+)="([^"]*)"', sh))
        self.assertIn("Atef Choudhury", var["OWNERS"].split(";"))
        self.assertNotIn("Atef", var["THREAD_WEEKS"] + var["THREAD_CHURN"])
        self.assertEqual(var["DM"], "U046G04P5LG")
        self.assertIn('--owner-weeks "$OWNERS" --summary-only --dm "$DM" \\\n    --thread-ts today '
                      '--thread-owners "$THREAD_WEEKS"', sh)
        self.assertIn('--thread-owners "$THREAD_CHURN"', sh)

    def test_names_after_and_pick(self):
        args = ["--owner-churn", "X", "--thread-owners", "Carlos", "Hidalgo;Khalil", "Mansour;jairo", "--dm", "U1"]
        self.assertEqual(OW.names_after(args, "--thread-owners"),
                         ["Carlos Hidalgo", "Khalil Mansour", "jairo"])
        offs = [mock.Mock(label=n) for n in ("Carlos Hidalgo", "Khalil Mansour", "Colten Wright",
                                             "Jairo Ruiz", "Rafael Hidalgo")]
        self.assertEqual([o.label for o in OW.pick(offs, OW.names_after(args, "--thread-owners"))],
                         ["Carlos Hidalgo", "Khalil Mansour", "Jairo Ruiz"])


class MorningPdfPage(unittest.TestCase):
    """Carlos 2026-12-10, the board with him, Jairo, Khalil, Atef and Raf: "Let's include it in the morning reports
    file." Lucy 1 hands over the numbers, Lucy 2 draws the page; a failure never holds the PDF."""
    D = dt.date(2026, 12, 11)

    def offices(self):
        wes = [dt.date(2026, 12, 6), dt.date(2026, 12, 13)]
        n = lambda x: collections.Counter(lines=x[1], activated=x[0], pending=x[1] - x[0])
        mk = lambda name, camp, a, b: OW.Office(name, name, camp, wes, {AW.TOTAL: {wes[0]: n(a), wes[1]: n(b)}})
        return [mk("Carlos Hidalgo", "NDS", (67, 119), (5, 87)), mk("Rafael Hidalgo", "D2D", (67, 154), (0, 0))]

    def handed(self, **patches):
        queued = []
        with mock.patch("automations.nds_metrics.owner_churn._this_machine", return_value="Lucy 1"), \
                mock.patch("automations.day_orchestrator.mini_control.enqueue",
                           side_effect=lambda action, args, **k: queued.append((action, args, k["machine"]))), \
                mock.patch.object(OW, "summary_png") as png, mock.patch.object(OW, "dm_shots") as dm:
            try:
                rc = OW.run(["Carlos Hidalgo", "Rafael Hidalgo"], today=self.D, summary_only=True, bundle="morning",
                            log=lambda m: None, **patches)
            except RuntimeError:
                rc = "raised"
        png.assert_not_called()                                   # Lucy 1 draws nothing...
        dm.assert_not_called()                                    # ...and sends nothing
        (action, args, machine), = queued
        self.assertEqual((action, machine, args.split(" ")[:2]), ("rerun", "Lucy 2", ["nds_metrics_probe", "--owner-weeks-deliver"]))
        from automations.nds_metrics import owner_churn as OC
        return rc, OC.decode(args.split(" ")[2])

    def test_lucy_1_hands_over_numbers_and_lucy_2_draws_the_same_table(self):
        with mock.patch.object(OW, "read_offices", return_value=(self.offices(), ["Atef Choudhury"])) as rd:
            rc, p = self.handed()
        self.assertTrue(rd.call_args[1]["lenient"])
        self.assertEqual((rc, p["day"], p["bundle"], p["dry"]), (0, "2026-12-11", "morning", False))
        back, missing, day = OW.from_payload(p)
        self.assertEqual((day, missing), (self.D, ["Atef Choudhury"]))
        seen = []
        with mock.patch("automations.b2b_metrics.rep_boards.render_table_png", lambda *a: seen.append(a) or a[4]):
            OW.summary_png(self.offices(), self.D, missing=["Atef Choudhury"])
            OW.summary_png(back, self.D, missing=missing)
        self.assertEqual(seen[0], seen[1])                        # title, subtitle, columns, every cell
        self.assertIn("not available today: Atef Choudhury", seen[0][1])

    def test_deliver_drops_the_page(self):
        p = dict(OW.to_payload(self.offices(), self.D), bundle="morning", dry=False)
        with mock.patch.object(OW, "summary_png", return_value="/tmp/x.png") as png, \
                mock.patch("automations.text_bundles.store.drop") as drop, mock.patch("automations.text_bundles.store.mark_none") as none:
            self.assertEqual(OW.deliver(p, log=lambda m: None), 0)
            drop.assert_called_once_with("BUNDLE:morning:owner_weeks", "Owners — Activation Rate by Week Ending", ["/tmp/x.png"])
            drop.reset_mock()
            self.assertEqual(OW.deliver(dict(p, dry=True), log=lambda m: None), 0)     # a dry one is only drawn
            drop.assert_not_called()
        self.assertEqual(png.call_count, 2)
        none.assert_not_called()

    def test_a_failure_says_there_is_no_page(self):
        with mock.patch.object(OW, "read_offices", side_effect=RuntimeError("tableau down")):
            rc, p = self.handed()
        self.assertEqual((rc, p["none"]), ("raised", "RuntimeError: tableau down"))
        with mock.patch.object(OW, "read_offices", return_value=([], ["Carlos Hidalgo"])):
            rc, p2 = self.handed()
        self.assertEqual((rc, p2["none"]), (1, "nobody on either order log"))
        with mock.patch("automations.text_bundles.store.drop") as drop, mock.patch("automations.text_bundles.store.mark_none") as none:
            self.assertEqual(OW.deliver(p, log=lambda m: None), 0)
            none.assert_called_once_with("morning", "owner_weeks", self.D, "RuntimeError: tableau down")
            none.reset_mock()
            good = dict(OW.to_payload(self.offices(), self.D), bundle="morning")
            with mock.patch.object(OW, "summary_png", side_effect=RuntimeError("no browser")):
                with self.assertRaises(RuntimeError):
                    OW.deliver(good, log=lambda m: None)
            none.assert_called_once()
        drop.assert_not_called()

    def test_a_dead_d2d_log_costs_rafael_not_the_page(self):
        cols, data, i_owner = OW.load_export(export(), log=lambda m: None)
        quiet = dict(log=lambda m: None)
        with mock.patch.object(OW, "load_export", return_value=(cols, data, i_owner)), \
                mock.patch("automations.office_metrics.nds_orderlog._read_csv", return_value=[]), \
                mock.patch("automations.fiber_metrics.run.pull", side_effect=RuntimeError("crosstab never rendered")), \
                mock.patch("pathlib.Path.stat", return_value=mock.Mock(st_mtime=0)):
            offices, missing = OW.read_offices(["Khalil Mansour", "Rafael Hidalgo"], TODAY, nds_path="x.csv", lenient=True, **quiet)
            self.assertEqual(([o.label for o in offices], missing), (["Khalil Mansour"], ["Rafael Hidalgo"]))
            with self.assertRaises(RuntimeError):                 # the 9:00 DM still fails loudly
                OW.read_offices(["Khalil Mansour", "Rafael Hidalgo"], TODAY, nds_path="x.csv", **quiet)

    def test_probe_and_flags(self):
        from automations.nds_metrics import probe
        with mock.patch.object(OW, "deliver_entry", return_value=0) as de, mock.patch.object(OW, "entry") as en:
            self.assertEqual(probe._entry(["--owner-weeks-deliver", "b64:x"]), 0)
        de.assert_called_once_with(["--owner-weeks-deliver", "b64:x"])
        en.assert_not_called()
        with mock.patch.object(OW, "run", return_value=0) as run:
            OW.entry(["--owner-weeks", "Jairo Ruiz", "--summary-only", "--bundle", "morning", "--bundle-dry"])
        self.assertEqual((run.call_args[1]["bundle"], run.call_args[1]["bundle_dry"]), ("morning", True))

    def test_scheduled_on_lucy_1_right_after_the_churn_page_with_all_six(self):
        import json
        from pathlib import Path
        reports = json.loads((Path(OW.__file__).resolve().parents[1] / "day_orchestrator" / "schedule_config.json").read_text())["reports"]
        r, churn = reports["owner_weeks_pdf"], reports["owner_churn_pdf"]
        self.assertEqual((r["machine"], r["on_scheduler"], r["data_sources"]), ("Lucy 1", True, ["tableau:tracker_nds"]))
        self.assertEqual((r["cadence"]["not_before"], r["cadence"]["start_on_time"], len(r["cadence"]["weekdays"])), ("05:45", True, 7))
        self.assertGreater(r["order"], churn["order"])
        args = r["base_args"]
        self.assertEqual(args[args.index("--owner-weeks") + 1].split(";"),
                         ["Carlos Hidalgo", "Khalil Mansour", "Colten Wright", "Jairo Ruiz", "Rafael Hidalgo", "Atef Choudhury"])
        self.assertEqual(args[args.index("--bundle") + 1], "morning")
        self.assertNotIn("--bundle-dry", args)


class Entry(unittest.TestCase):
    def test_quoted_and_unquoted_names(self):
        for args in (["--owner-weeks", "Khalil Mansour;Colten Wright", "--dm", "U1"],
                     ["--owner-weeks", "Khalil", "Mansour;Colten", "Wright", "--dm", "U1"]):
            with mock.patch.object(OW, "run", return_value=0) as run:
                OW.entry(args)
            self.assertEqual(run.call_args[0][0], ["Khalil Mansour", "Colten Wright"])
            self.assertEqual(run.call_args[1]["dm"], "U1")

    def test_no_dm_means_nothing_sent(self):
        with mock.patch.object(OW, "run", return_value=0) as run:
            OW.entry(["--owner-weeks", "Jairo Ruiz"])
        self.assertIsNone(run.call_args[1]["dm"])


if __name__ == "__main__":
    unittest.main()
