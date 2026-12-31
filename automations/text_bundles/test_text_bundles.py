"""Text bundles (Carlos 2026-11-27): reports drop into a bundle, the bundle
goes out as one PDF per chat. No Messages, no Sheets."""
import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image

from automations.b2b_dispositions import config as B
from automations.b2b_dispositions import text_post as tp
from automations.text_bundles import config as C
from automations.text_bundles import run as R
from automations.text_bundles import store as ST


def _png(path: Path, color=(200, 0, 0), size=(300, 120)) -> Path:
    Image.new("RGB", size, color).save(path)
    return path


class _Tmp(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        p = mock.patch.object(C, "ROOT", self.tmp / "bundles")
        p.start()
        self.addCleanup(p.stop)
        self.day = dt.date(2026, 11, 30)          # a Monday
        self.now = dt.datetime(2026, 11, 30, 7, 5)

    def day_at(self, h, m):
        return dt.datetime.combine(self.day, dt.time(h, m))


class Store(_Tmp):
    def test_bad_tokens_fail(self):
        with self.assertRaises(ValueError):
            ST.parse_token("BUNDLE:nope:tracker")
        with self.assertRaises(ValueError):
            ST.parse_token("BUNDLE:morning:nope")

    def test_drop_then_read_and_a_rerun_replaces(self):
        a = _png(self.tmp / "a.png")
        ST.drop("BUNDLE:morning:tracker", "NDS — Nov 30", [a], now=self.now)
        ST.drop("BUNDLE:morning:tracker", "NDS — Nov 30 (2)", [a, a], now=self.now)
        got = ST.parts("morning", self.day)
        self.assertEqual(list(got), ["tracker"])
        self.assertEqual(got["tracker"]["text"], "NDS — Nov 30 (2)")
        self.assertEqual(len(got["tracker"]["images"]), 2)

    def test_after_sent_a_part_is_texted_alone(self):
        ST.mark_sent("morning", self.day)
        with mock.patch.object(ST, "late_send", return_value={"late": True}) as late:
            ST.drop("BUNDLE:morning:tracker", "NDS", [_png(self.tmp / "a.png")], now=self.now)
        late.assert_called_once()
        self.assertEqual(ST.parts("morning", self.day), {})

    def test_reopened_a_late_part_is_kept_not_texted(self):
        ST.mark_sent("morning", self.day, "4 pages")
        self.assertIn("reopened", ST.reopen("morning", self.day))
        self.assertFalse(ST.is_sent("morning", self.day))
        with mock.patch.object(ST, "late_send") as late:
            ST.drop("BUNDLE:morning:customer_churn", "NDS Customer Churn", [_png(self.tmp / "c.png")], now=self.now)
        late.assert_not_called()
        self.assertEqual(list(ST.parts("morning", self.day)), ["customer_churn"])
        self.assertTrue(list(ST.bundle_dir("morning", self.day).glob("SENT.reopened-*")))

    def test_reopen_before_any_send_changes_nothing(self):
        self.assertIn("nothing to reopen", ST.reopen("morning", self.day))
        self.assertFalse(ST.is_sent("morning", self.day))


class Swap(_Tmp):
    """2026-12-17: the tracker page came without its highlights while the PDF
    was still waiting -- the right picture goes in, and nobody is texted."""

    def setUp(self):
        super().setUp()
        self.good = _png(self.tmp / "good.png", color=(255, 236, 64)).read_bytes()

    def _run(self, *argv):
        out = io.StringIO()
        with mock.patch.object(R, "dt", wraps=dt) as d, contextlib.redirect_stdout(out), \
                mock.patch("automations.shared.preview_tab.read", return_value=("good.png", self.good)) as read, \
                mock.patch.object(ST, "late_send") as late:
            d.datetime.now.return_value = self.now
            rc = R.main(["--bundle", "morning"] + list(argv))
        late.assert_not_called()
        return rc, out.getvalue(), read

    def test_the_page_gets_the_new_picture_and_keeps_its_words(self):
        ST.drop("BUNDLE:morning:tracker", "NDS — Nov 30", [_png(self.tmp / "a.png")], now=self.now)
        rc, said, read = self._run("--swap", "tracker")
        self.assertEqual(rc, 0, said)
        got = ST.parts("morning", self.day)["tracker"]
        self.assertEqual(Path(got["images"][0]).read_bytes(), self.good)
        self.assertEqual((got["text"], len(got["images"])), ("NDS — Nov 30", 1))
        self.assertIn("machine", read.call_args.kwargs)        # its own workbook, not another Lucy's

    def test_once_the_pdf_went_nothing_changes_and_nobody_is_texted(self):
        ST.drop("BUNDLE:morning:tracker", "NDS", [_png(self.tmp / "a.png")], now=self.now)
        was = Path(ST.parts("morning", self.day)["tracker"]["images"][0]).read_bytes()
        ST.mark_sent("morning", self.day)
        rc, said, read = self._run("--swap", "tracker")
        self.assertEqual(rc, 1)
        read.assert_not_called()                               # the picture stays in the tab
        self.assertIn("already sent", ST.swap_picture("morning", "tracker", self.day, self.good))
        self.assertEqual(Path(ST.parts("morning", self.day)["tracker"]["images"][0]).read_bytes(), was)

    def test_a_page_that_has_not_arrived_or_a_torn_file_is_left(self):
        self.assertIn("nothing swapped", ST.swap_picture("morning", "tracker", self.day, self.good))
        ST.drop("BUNDLE:morning:tracker", "NDS", [_png(self.tmp / "a.png")], now=self.now)
        self.assertIn("not a picture", ST.swap_picture("morning", "tracker", self.day, b"<html>"))

    def test_swap_never_rides_with_a_send(self):
        for extra in (["--send"], ["--final", "--send"], ["--reopen"], ["--dm", "U1"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                R.main(["--bundle", "morning", "--swap", "tracker"] + extra)


class Due(unittest.TestCase):
    def test_ticks(self):
        # Carlos 2026-11-29: from 6:30 every 15 min; 7:30 (the old first tick) is final.
        mon = dt.datetime(2026, 11, 30, 6, 31)
        self.assertEqual(R.due(mon), [("morning", False)])
        for h, m in ((6, 45), (7, 0), (7, 15)):
            self.assertEqual(R.due(mon.replace(hour=h, minute=m)), [("morning", False)])
        self.assertEqual(R.due(mon.replace(hour=7, minute=31)), [("morning", True)])
        self.assertEqual(R.due(mon.replace(hour=8, minute=30)), [])
        self.assertEqual(R.due(mon.replace(hour=6, minute=15)), [])
        self.assertEqual(R.due(mon.replace(hour=11, minute=35)), [("weeks", False)])
        self.assertEqual(R.due(mon.replace(hour=12, minute=1)), [("weeks", True)])
        self.assertEqual(R.due(mon.replace(hour=10, minute=0)), [])
        sat = dt.datetime(2026, 12, 5, 11, 35)
        self.assertEqual(R.due(sat), [])                  # weeks: Mon-Fri only


class Send(_Tmp):
    def _fill_morning(self, skip=(), with_ads=False, extra=()):
        # A Players-only pages (GROUP_ONLY) only when asked: ad_ranking by
        # with_ads, the others (new_hires, 2026-12-31) by `extra`.
        only = {pid for (bn, pid) in C.GROUP_ONLY if bn == "morning"}
        for pid, label, _d in C.BUNDLES["morning"]["parts"]:
            if pid in skip or (pid == "ad_ranking" and not with_ads) or \
                    (pid in only and pid != "ad_ranking" and pid not in extra):
                continue
            text = ("Good Morning Team\n1st rounds: 3" if pid == "schedule" else label)
            ST.drop("BUNDLE:morning:" + pid, text, [_png(self.tmp / (pid + ".png"))], now=self.now)

    def test_waits_for_missing_parts_until_the_final_tick(self):
        self._fill_morning(skip=("second_rounds",))
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop:
            R.send_bundle("morning", self.day, final=False, send=True)
            drop.assert_not_called()
            self.assertFalse(ST.is_sent("morning", self.day))
            R.send_bundle("morning", self.day, final=True, send=True)
            drop.assert_called_once()
        self.assertTrue(ST.is_sent("morning", self.day))

    def test_complete_bundle_goes_as_one_pdf_to_both_chains(self):
        self._fill_morning()
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=False, send=True)
        mp = Path(drop.call_args[0][0])
        man = json.loads(mp.read_text())
        self.assertEqual(man["kind"], "bundle_morning")
        (pdf,) = man["by_campaign"][C.TEXT_CAMPAIGN]
        self.assertTrue(pdf.endswith(".pdf") and Path(pdf).exists())
        self.assertEqual(B.TEXT_ROUTES[(C.TEXT_CAMPAIGN, "bundle_morning")],
                         [B.TEXT_GROUP_ALL, B.TEXT_GROUP_ATT])
        # once a day
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as again:
            R.send_bundle("morning", self.day, final=True, send=True)
        again.assert_not_called()

    def test_the_ad_ranking_page_goes_to_a_players_only(self):
        # Carlos 2026-12-18: "add to the morning files in the Aplayers text chain"
        self._fill_morning(with_ads=True)
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"), \
             mock.patch.object(R, "board_pages", return_value={}):
            R.send_bundle("morning", self.day, final=False, send=True)
        mans = [json.loads(Path(c[0][0]).read_text()) for c in drop.call_args_list]
        self.assertEqual(sorted(m["kind"] for m in mans), ["bundle_morning_ap", "bundle_morning_att"])
        self.assertEqual(B.TEXT_ROUTES[(C.TEXT_CAMPAIGN, "bundle_morning_ap")], [B.TEXT_GROUP_ALL])
        self.assertEqual(B.TEXT_ROUTES[(C.TEXT_CAMPAIGN, "bundle_morning_att")], [B.TEXT_GROUP_ATT])
        pdfs = {m["kind"]: m["by_campaign"][C.TEXT_CAMPAIGN][0] for m in mans}
        self.assertNotEqual(pdfs["bundle_morning_ap"], pdfs["bundle_morning_att"])
        self.assertEqual(Path(pdfs["bundle_morning_ap"]).name, Path(pdfs["bundle_morning_att"]).name)
        import re
        n = {k: len(re.findall(rb"/Type\s*/Page[^s]", Path(v).read_bytes())) for k, v in pdfs.items()}
        self.assertEqual(n["bundle_morning_ap"], n["bundle_morning_att"] + 1)
        self.assertTrue(ST.is_sent("morning", self.day))

    def test_the_new_hires_page_goes_to_a_players_only(self):
        # Carlos 2026-12-31: Val's Daily Update post "in the morning daily file"
        self._fill_morning(extra=("new_hires",))
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"), \
             mock.patch.object(R, "board_pages", return_value={}):
            R.send_bundle("morning", self.day, final=False, send=True)
        mans = [json.loads(Path(c[0][0]).read_text()) for c in drop.call_args_list]
        self.assertEqual(sorted(m["kind"] for m in mans), ["bundle_morning_ap", "bundle_morning_att"])
        import re
        pdfs = {m["kind"]: m["by_campaign"][C.TEXT_CAMPAIGN][0] for m in mans}
        n = {k: len(re.findall(rb"/Type\s*/Page[^s]", Path(v).read_bytes())) for k, v in pdfs.items()}
        self.assertEqual(n["bundle_morning_ap"], n["bundle_morning_att"] + 1)

    def test_without_the_ad_page_it_is_one_pdf_as_before(self):
        self._fill_morning()
        pp, _got = R._assemble("morning", self.day)
        self.assertEqual(len(R.variants("morning", pp)), 1)
        self.assertEqual(R.variants("morning", pp)[0][0], C.BUNDLES["morning"]["groups"])

    def test_a_late_ad_page_is_texted_to_a_players_only(self):
        ST.mark_sent("morning", self.day)
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            r = ST.drop("BUNDLE:morning:ad_ranking", "Indeed Ads", [_png(self.tmp / "ads.png")], now=self.now)
        self.assertEqual(r["kinds"], ["bundle_late_morning_ap"])
        drop.assert_called_once()
        self.assertEqual(B.TEXT_ROUTES[(C.TEXT_CAMPAIGN, "bundle_late_morning_ap")], [B.TEXT_GROUP_ALL])

    def test_reopen_then_one_full_resend_with_the_late_pages(self):
        self._fill_morning(skip=("customer_churn", "revenue_board"))
        with mock.patch("automations.day_orchestrator.text_outbox.drop"), \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=True, send=True)
        self.assertEqual(R.main(["--bundle", "morning", "--reopen", "--date", self.day.isoformat()]), 0)
        for pid in ("customer_churn", "revenue_board"):
            ST.drop("BUNDLE:morning:" + pid, pid, [_png(self.tmp / (pid + "2.png"))], now=self.now)
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"), \
             mock.patch.object(R, "board_pages", return_value={}):
            R.send_bundle("morning", self.day, final=True, send=True)
        drop.assert_called_once()
        self.assertTrue(ST.is_sent("morning", self.day))
        self.assertIn("customer_churn", ST.parts("morning", self.day))
        self.assertIn("revenue_board", ST.parts("morning", self.day))

    def test_reopen_refuses_to_send_in_the_same_run(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            R.main(["--bundle", "morning", "--reopen", "--send"])

    def test_a_missing_tracker_is_taken_from_slack_from_the_first_tick(self):
        # 11/28: the 7:00 capture lost the Tableau browser; the 8:30 PDF went without page 1.
        # 11/29: the PDF moved up, so the thread copy is used from the first tick (6:30).
        self._fill_morning(skip=("tracker",))
        slack_png = _png(self.tmp / "slack.png", color=(0, 0, 200))
        marker_dir = self.tmp / "tracker_texts"
        with mock.patch("automations.nds_metrics.tracker_copy.fetch", return_value=slack_png) as fetch, \
             mock.patch("automations.tracker_texts.config.OUTPUT_DIR", marker_dir), \
             mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=False, send=True, now=self.day_at(6, 20))
            fetch.assert_not_called()                       # never before FETCH_FROM
            drop.assert_not_called()
            R.send_bundle("morning", self.day, final=False, send=True, now=self.day_at(6, 30))
            fetch.assert_called_once()
            drop.assert_called_once()                       # complete now: out at 6:30
        self.assertIn("tracker", ST.parts("morning", self.day))
        # a capture that has not started yet skips at its .sent check...
        self.assertTrue((marker_dir / self.day.isoformat() / "nds.sent").exists())
        # ...and one already in flight lands after SENT: never texted alone a second time
        with mock.patch.object(ST, "late_send") as late:
            r = ST.drop("BUNDLE:morning:tracker", "NDS Tracker", [_png(self.tmp / "cap.png")],
                        now=self.day_at(6, 33))
        late.assert_not_called()
        self.assertIn("skipped", r)

    def test_a_late_part_the_pdf_never_had_is_still_texted_alone(self):
        # The PDF went at the final tick without the tracker (Tableau late, 11/27):
        # when it lands it is texted by itself, as before.
        self._fill_morning(skip=("tracker",))
        with mock.patch("automations.nds_metrics.tracker_copy.fetch", side_effect=RuntimeError("not yet")), \
             mock.patch("automations.tracker_texts.config.OUTPUT_DIR", self.tmp / "tt"), \
             mock.patch("automations.day_orchestrator.text_outbox.drop"), \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=True, send=True, now=self.day_at(7, 30))
        self.assertTrue(ST.is_sent("morning", self.day))
        with mock.patch.object(ST, "late_send", return_value={"late": True, "queued": True}) as late:
            ST.drop("BUNDLE:morning:tracker", "NDS Tracker", [_png(self.tmp / "cap.png")],
                    now=self.day_at(10, 25))
        late.assert_called_once()

    def test_tracker_not_in_slack_yet_waits_as_before(self):
        self._fill_morning(skip=("tracker",))
        with mock.patch("automations.nds_metrics.tracker_copy.fetch", side_effect=RuntimeError("not yet")), \
             mock.patch("automations.tracker_texts.config.OUTPUT_DIR", self.tmp / "tt"), \
             mock.patch("automations.day_orchestrator.text_outbox.drop") as drop:
            R.send_bundle("morning", self.day, final=False, send=True, now=self.day_at(6, 45))
        drop.assert_not_called()
        self.assertFalse(ST.is_sent("morning", self.day))
        self.assertFalse((self.tmp / "tt" / self.day.isoformat() / "nds.sent").exists())

    def test_a_part_with_nothing_today_is_not_waited_for(self):
        # 2026-12-05: no interviews, so no schedule page -- the PDF held to
        # its last tick (7:30) for it.
        self._fill_morning(skip=("schedule",))
        ST.mark_none("morning", "schedule", self.day, "empty calendar")
        got = ST.parts("morning", self.day)
        self.assertEqual(R.missing("morning", got, self.day), [])
        self.assertEqual(R.nothing_today("morning", got, self.day), ["schedule"])
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
             mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=False, send=True)
        drop.assert_called_once()
        self.assertTrue(ST.is_sent("morning", self.day))

    def test_nothing_today_only_excuses_that_part(self):
        self._fill_morning(skip=("schedule", "second_rounds"))
        ST.mark_none("morning", "schedule", self.day)
        self.assertEqual(R.missing("morning", ST.parts("morning", self.day), self.day),
                         ["2nd rounds & new starts by leader"])
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop:
            R.send_bundle("morning", self.day, final=False, send=True)
        drop.assert_not_called()
        self.assertFalse(ST.is_none("morning", "schedule", self.day + dt.timedelta(days=7)))

    def test_a_sunday_waits_for_the_2nd_rounds_page_but_not_the_schedule(self):
        # Carlos 2026-12-19, the by-leader page: "Let's do it this way every morning".
        sunday = dt.date(2026, 12, 20)
        self.assertEqual(sunday.weekday(), 6)
        gap = R.missing("morning", {}, sunday)
        self.assertIn("2nd rounds & new starts by leader", gap)
        self.assertNotIn("Today's 1st/2nd-round schedule", gap)
        import plistlib
        plist = Path(R.__file__).resolve().parents[2] / "deploy" / "com.alphalete.second-round-leaders-daily.plist"
        at = {(t["Weekday"], t["Hour"], t["Minute"]) for t in plistlib.loads(plist.read_bytes())["StartCalendarInterval"]}
        self.assertEqual(at, {(d, 6, m) for d in range(7) for m in (0, 10)})

    def test_a_part_that_comes_anyway_is_still_a_page(self):
        ST.mark_none("morning", "schedule", self.day)
        self._fill_morning(with_ads=True, extra=("new_hires",))
        pages, got = R.assemble("morning", self.day)
        self.assertIn("schedule", got)
        self.assertEqual(len(pages), len(C.BUNDLES["morning"]["parts"]))
        self.assertEqual(R.nothing_today("morning", got, self.day), [])

    def test_the_owners_pages_are_together(self):
        # Carlos 2026-12-10, the owners' activation board: "Let's include it in the morning reports file."
        self._fill_morning()
        heads = [p[0] for p in R.assemble("morning", self.day)[0]]
        i = heads.index("Owners — Wireless Churn")
        self.assertEqual(heads[i + 1:i + 3], ["Owners — Activation Rate by Week Ending", "NDS Revenue Board"])

    def test_the_activation_report_follows_the_revenue_board(self):
        # Carlos 2026-12-10: "let's add that into the morning thread ... in that file that you send";
        # 2026-12-14 the four-week team boards replaced it ("starting tomorrow").
        self._fill_morning()
        heads = [p[0] for p in R.assemble("morning", self.day)[0]]
        i = heads.index("NDS Revenue Board")
        self.assertEqual(heads[i + 1], "NDS Activation Report + Revenue Overview")      # if dropped by hand
        self.assertEqual(heads[i + 2], "NDS Activation Report + Revenue — by Team")
        self._fill_morning(skip=("revenue_board",))
        got = {k: v for k, v in ST.parts("morning", self.day).items()
               if k not in ("activation_combined", "team_activation_week")}
        self.assertEqual(R.missing("morning", got, self.day),
                         ["NDS Activation Report + Revenue — by Team"])   # the team board is waited for; the old one not

    def test_the_activation_by_week_table_follows_the_activation_reports(self):
        # Carlos 2026-12-22: "Let's add this screenshot to the morning file right
        # under one of the activation reports" (the NDS Activation by WE tab).
        self._fill_morning(skip=("activation_by_we",))
        self.assertEqual(R.missing("morning", ST.parts("morning", self.day), self.day),
                         ["NDS Activation by Week Ending"])                  # waited for, every day
        ST.mark_none("morning", "activation_by_we", self.day, "shot failed")   # a failed shot never holds the file
        self.assertEqual(R.missing("morning", ST.parts("morning", self.day), self.day), [])
        self._fill_morning()
        heads = [p[0] for p in R.assemble("morning", self.day)[0]]
        i = heads.index("NDS Activation Report + Revenue — Each Team")
        self.assertEqual(heads[i + 1:i + 3], ["NDS Activation by Week Ending", "2nd rounds & new starts by leader"])

    def test_with_is_a_preview_and_never_a_text(self):
        # a page being added: its picture on that page, DM'd or dry-run, whatever arrived and even after the PDF went
        self._fill_morning(skip=("activation_combined",))
        ST.mark_sent("morning", self.day, "6 pages")
        pic = _png(self.tmp / "new.png")
        sent = []
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
                mock.patch("automations.shared.slack_metrics_post.dm_user_with_file", lambda p, **k: sent.append((Path(p).name, k["user"]))):
            self.assertEqual(R.send_bundle("morning", self.day, final=False, send=False, dm="U1", extra={"activation_combined": pic}), 0)
            self.assertEqual(R.send_bundle("morning", self.day, final=False, send=False, extra={"activation_combined": pic}), 0)
            with self.assertRaises(ValueError):
                R.send_bundle("morning", self.day, final=True, send=True, force=True, extra={"activation_combined": pic})
            for argv in (["--due", "--with", "activation_combined=%s" % pic],
                         ["--bundle", "morning", "--send", "--with", "activation_combined=%s" % pic],
                         ["--bundle", "morning", "--with", "nope=%s" % pic]):
                with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                    R.main(argv)
        drop.assert_not_called()
        self.assertEqual([u for _n, u in sent], ["U1"])
        self.assertTrue(sent[0][0].endswith(" preview.pdf"))                # the day's real PDF is left alone
        self.assertNotIn("activation_combined", ST.parts("morning", self.day))

    # --- the NDS Sales Board pages (Carlos 2026-12-11: the Teams board, % on
    # the board, week to date and yesterday, "add those to the morning file")
    BOARDS = ["day_board", "week_board", "pct_on_board", "teams_board"]

    def _boards(self, day, have=(), **shoot):
        """board_pages(day) with the pictures `have` already built by the NDS
        run, the board itself faked: {part: what its shot returns}."""
        out = self.tmp / "nds"
        out.mkdir(exist_ok=True)
        for pid in have:
            _png(out / ("nds_%s_%s.png" % (pid, day.isoformat())))
        calls = []

        def days(_day, d):
            calls.append("days")
            return {"day_board": shoot.get("day_board", d / "d.png"), "week_board": shoot.get("week_board", d / "w.png")}

        def one(pid):
            def shot(d, _day=None):
                calls.append(pid)
                if shoot.get(pid) == "boom":
                    raise RuntimeError("no such box")
                return d / (pid + ".png")
            return shot
        with mock.patch("automations.nds_metrics.run.OUT_DIR", out), mock.patch.object(R, "_today", return_value=day), \
                mock.patch.object(R, "_shoot_days", days), mock.patch.object(R, "_shoot_pct", one("pct_on_board")), \
                mock.patch.object(R, "_shoot_teams", one("teams_board")):
            return R.board_pages(day), calls

    def test_board_pages_are_the_threads_own_pictures(self):
        tue = dt.date(2026, 12, 15)
        got, calls = self._boards(tue, have=self.BOARDS)
        self.assertEqual(list(got), self.BOARDS)
        self.assertTrue(all(str(p).startswith(str(self.tmp / "nds")) for p in got.values()))
        self.assertEqual(calls, [])                                           # nothing shot twice

    def test_a_board_the_nds_run_has_not_built_is_shot_and_a_failed_one_left_out(self):
        tue = dt.date(2026, 12, 15)
        got, calls = self._boards(tue, have=["pct_on_board"], teams_board="boom", day_board=None)
        self.assertEqual(sorted(got), ["pct_on_board", "week_board"])         # no day board after a day off
        self.assertIn("teams_board", calls)
        self.assertNotIn("pct_on_board", calls)
        with mock.patch.object(R, "_today", return_value=dt.date(2026, 12, 20)), \
                mock.patch("automations.nds_metrics.run.OUT_DIR", self.tmp / "none"), \
                mock.patch.object(R, "_shoot_teams", side_effect=AssertionError("another day's board")):
            self.assertEqual(R.board_pages(tue), {})                          # another day: only what is there

    def test_monday_has_the_board_pages_too_last_weeks_final(self):
        # Carlos 2026-12-14: "Yes I want last weeks final numbers on Monday" (until then: none on a Monday)
        mon = dt.date(2026, 12, 14)
        got, calls = self._boards(mon, have=[])
        self.assertEqual(sorted(got), sorted(self.BOARDS))                  # shot here when the NDS run has none
        self.assertEqual(sorted(set(calls)), ["days", "pct_on_board", "teams_board"])   # days: one real shot (memo)
        got, calls = self._boards(mon, have=self.BOARDS)
        self.assertEqual((list(got), calls), (self.BOARDS, []))             # the thread's own pictures

    def test_a_preview_can_shoot_the_boards_fresh(self):
        mon = dt.date(2026, 12, 14)
        out = self.tmp / "nds"
        out.mkdir(exist_ok=True)
        for pid in self.BOARDS:
            _png(out / ("nds_%s_%s.png" % (pid, mon.isoformat())))       # this morning's (wrong-week) pictures
        shot = []
        with mock.patch("automations.nds_metrics.run.OUT_DIR", out), mock.patch.object(R, "_today", return_value=mon), \
                mock.patch.object(R, "_shoot_days", lambda day, d: shot.append("days") or {"day_board": d / "d.png", "week_board": d / "w.png"}), \
                mock.patch.object(R, "_shoot_pct", lambda d, day: shot.append("pct") or d / "p.png"), \
                mock.patch.object(R, "_shoot_teams", lambda d, day: shot.append("teams") or d / "t.png"):
            got = R.board_pages(mon, reshoot=True)
        self.assertEqual(sorted(got), sorted(self.BOARDS))
        self.assertFalse(any(str(p).startswith(str(out)) for p in got.values()))
        self.assertEqual(sorted(set(shot)), ["days", "pct", "teams"])
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            R.main(["--bundle", "morning", "--send", "--reshoot-boards"])

    def test_mondays_board_pages_say_last_week(self):
        mon = dt.date(2026, 12, 14)
        self.day = mon
        self._fill_morning(skip=self.BOARDS)
        pics = {pid: _png(self.tmp / (pid + "_m.png")) for pid in self.BOARDS}
        seen = {}
        real = R.PDF.build
        with mock.patch.object(R, "board_pages", return_value=pics), \
                mock.patch.object(R.PDF, "build", side_effect=lambda pages, out: seen.update(p=[x[0] for x in pages]) or real(pages, out)), \
                mock.patch("automations.day_orchestrator.text_outbox.drop"), \
                mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", mon, final=True, send=True)
        for pid in self.BOARDS:
            self.assertIn(R.MONDAY_TITLES[pid], seen["p"])
        self.assertNotIn("NDS Sales Board — Yesterday", seen["p"])

    def test_preview_tab_builds_the_pdf_and_texts_nobody(self):
        self._fill_morning(skip=("second_rounds",))
        ST.mark_sent("morning", self.day, "earlier")
        up = []
        with mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
                mock.patch("automations.shared.preview_tab.upload", lambda p, **k: up.append(Path(p).name)), \
                mock.patch.object(R, "board_pages", return_value={}):
            self.assertEqual(R.main(["--bundle", "morning", "--preview-tab", "--date", self.day.isoformat()]), 0)
        drop.assert_not_called()
        self.assertEqual(len(up), 1)
        self.assertTrue(up[0].endswith(" preview.pdf"))                     # the day's real PDF is left alone
        for argv in (["--bundle", "morning", "--preview-tab", "--send"], ["--due", "--preview-tab"]):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                R.main(argv)

    def test_board_pages_are_in_the_pdf_after_the_schedule_and_never_waited_for(self):
        self._fill_morning(skip=self.BOARDS)
        self.assertEqual(R.missing("morning", ST.parts("morning", self.day), self.day), [])
        pics = {pid: _png(self.tmp / (pid + "_b.png")) for pid in self.BOARDS}
        seen = {}
        real = R.PDF.build
        with mock.patch.object(R, "board_pages", return_value=pics) as bp, \
                mock.patch.object(R.PDF, "build", side_effect=lambda pages, out: seen.update(p=[x[0] for x in pages]) or real(pages, out)), \
                mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
                mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=False, send=True)
        bp.assert_called_once()
        drop.assert_called_once()                                             # one file, no text per board
        i = seen["p"].index("Today's 1st/2nd-round schedule")
        # the Team Leaderboard (Carlos 2026-12-14) closes the sales pages, before the churn.
        # self.day (11/30) is a Monday: the board pages are last week's final, titled so.
        self.assertEqual(seen["p"][i + 1:i + 8], [R.MONDAY_TITLES[pid] for pid in self.BOARDS]
                         + ["NDS Team Leaderboard", "Owners — Team Leaderboards", "NDS Customer Churn"])

    def test_boards_are_not_shot_while_the_pdf_waits_and_never_sink_it(self):
        self._fill_morning(skip=self.BOARDS + ["second_rounds"])
        with mock.patch.object(R, "board_pages", side_effect=RuntimeError("sheet down")) as bp, \
                mock.patch("automations.day_orchestrator.text_outbox.drop") as drop, \
                mock.patch("automations.b2b_dispositions.run.OUTPUT_DIR", self.tmp / "out"):
            R.send_bundle("morning", self.day, final=False, send=True)
            bp.assert_not_called()
            R.send_bundle("morning", self.day, final=True, send=True)
            bp.assert_called_once()
        drop.assert_called_once()

    def test_page_order_follows_config(self):
        self._fill_morning()
        pages, _ = R.assemble("morning", self.day)
        self.assertEqual([p[0] for p in pages][0], "NDS Tracker")
        self.assertEqual(pages[1][0], "Today's 1st/2nd-round schedule")   # multi-line text keeps its body
        self.assertIn("1st rounds", pages[1][1])

    def test_weeks_get_the_teams_box_after_the_week_ones(self):
        for pid in ("nds_week1", "vz_week1", "nds_weeks", "vz_weeks"):
            ST.drop("BUNDLE:weeks:" + pid, pid, [_png(self.tmp / (pid + ".png"))], now=self.now)
        teams = {"text": "", "images": [str(_png(self.tmp / "teams.png"))]}
        with mock.patch.object(R, "_teams_part", return_value=teams):
            pages, _ = R.assemble("weeks", self.day)
        self.assertEqual([p[0] for p in pages],
                         ["nds_week1", "vz_week1", "AT&T teams, week so far", "nds_weeks", "vz_weeks"])


class Routes(_Tmp):
    def test_text_post_drops_instead_of_texting(self):
        a = _png(self.tmp / "a.png")
        with mock.patch.object(tp, "resolve_group") as resolve, \
             mock.patch.object(tp, "_osascript") as osa, \
             mock.patch.object(ST, "drop", return_value={"late": False}) as drop:
            r = tp.send_to_group("BUNDLE:morning:tracker", "NDS", [a], dry_run=False)
            tp.send_text_to_group("BUNDLE:morning:schedule", "Good morning", dry_run=False)
        self.assertTrue(r["ok"] and r["bundle"])
        self.assertEqual(drop.call_count, 2)
        resolve.assert_not_called()
        osa.assert_not_called()

    def test_dry_run_drops_nothing(self):
        with mock.patch.object(ST, "drop") as drop:
            tp.send_to_group("BUNDLE:morning:tracker", "NDS", [], dry_run=True)
        drop.assert_not_called()

    def test_every_bundle_token_in_the_routes_is_valid(self):
        from automations.tracker_texts import config as TT
        toks = [g for gs in list(B.TEXT_ROUTES.values()) + list(TT.ROUTES.values())
                for g in gs if g.startswith(C.PREFIX)]
        self.assertGreaterEqual(len(toks), 8)
        for t in toks:
            ST.parse_token(t)

    def test_carlos_asked_for(self):
        r = B.TEXT_ROUTES
        self.assertEqual(r[("NDS METRICS", "nds_churn_by_rep")], [])
        self.assertNotIn(("NDS METRICS", "nds_churn_rates"), {k for k, v in r.items() if v})
        self.assertEqual(r[("2ND ROUNDS", "second_rounds_leaders_att")], [])
        from automations.recruiting_day_texts import run as RD
        self.assertEqual(RD.sender_for("carlos", "morning"), "Lucy 2")
        self.assertEqual(RD.sender_for("carlos", "showed"), "Lucy 1")
        self.assertEqual(RD.sender_for("raf", "morning"), "Lucy 1")


class Headings(unittest.TestCase):
    def test_a_long_heading_takes_a_second_line(self):
        from automations.text_bundles import pdf
        short = pdf.text_block("", 1200, heading="NDS Revenue Board")
        long = pdf.text_block("", 1200, heading="NDS Activation Report + Revenue — Direct Hit + Andrew + Generational "
                                                "— December 15 (SaraPlus)")
        self.assertGreater(long.height, short.height)
        # nothing is drawn against the right edge
        edge = long.crop((long.width - 8, 0, long.width, long.height)).convert("L")
        self.assertEqual(edge.getextrema(), (255, 255))


if __name__ == "__main__":
    unittest.main()
