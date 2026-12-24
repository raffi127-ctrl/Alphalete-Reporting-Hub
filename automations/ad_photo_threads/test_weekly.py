"""python -m unittest automations.ad_photo_threads.test_weekly

Carlos's weekly layout (10/5). A fake Slack client only, passed in -- nothing
here touches the real Slack."""
import datetime as dt
import unittest
from unittest import mock

from automations.ad_photo_threads import collect, post, weekly
from automations.ad_photo_threads.titles import TitleBook

MON = dt.date(2026, 9, 28)


class ThreadSlack:
    """Keeps every reply per thread, so a refresh can be checked for what it
    took down and what it left."""

    def __init__(self):
        self.msgs, self._n = [], 0       # {"ts","thread_ts","text","user","files"}

    def _new(self, thread_ts, text, files=None):
        self._n += 1
        ts = f"100.{self._n:03d}"
        self.msgs.append({"ts": ts, "thread_ts": thread_ts or ts, "text": text,
                          "user": "ULUCY", "files": files or []})
        return ts

    def auth_test(self):
        return {"user_id": "ULUCY"}

    def chat_postMessage(self, **kw):
        return {"ok": True, "ts": self._new(kw.get("thread_ts"), kw["text"])}

    def files_upload_v2(self, **kw):
        fid = f"F{self._n}"
        self._new(kw["thread_ts"], kw.get("initial_comment", ""), [{"id": fid}])
        return {"files": [{"id": fid}]}

    def conversations_replies(self, **kw):
        return {"messages": [m for m in self.msgs if m["thread_ts"] == kw["ts"]]}

    def chat_delete(self, **kw):
        self.msgs = [m for m in self.msgs if m["ts"] != kw["ts"]]

    def files_delete(self, **kw):
        pass

    def thread(self, ts):
        return [m["text"] for m in self.msgs if m["thread_ts"] == ts and m["ts"] != ts]


def cand(name, ok=True, stars="4", ad="frisco", q=None):
    return collect.Candidate(name=name, title_raw="x", interviewer="Camila",
                             qualify=q or ("Qualify" if ok else "Disqualify"),
                             stars=stars, source="Alphalete Marketing", ad=ad,
                             images=[{"id": f"F_{name}"}])


def day(d, cands):
    book = mock.Mock(spec=TitleBook)
    book.display.side_effect = lambda k: {"frisco": "ATT Sales Rep Frisco"}.get(k, k)
    return collect.DayReport(day=d, book=book, candidates=cands)


def fake_uploads(item, tmp, crop):
    return [{"file": "x.png", "filename": "x.png"} for _ in item["shots"]], []


@mock.patch.object(post, "_uploads", fake_uploads)
@mock.patch("automations.shared.slack_metrics_post.wait_for_share", lambda *a, **k: True)
class WeeklyTest(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(weekly.week_label(MON, MON), "Monday · WE 10.4")
        self.assertEqual(weekly.week_label(MON, MON + dt.timedelta(days=1)),
                         "Monday - Tuesday · WE 10.4")
        self.assertEqual(weekly.stats_header(MON, MON + dt.timedelta(days=4)),
                         "*Week total · WE 10.4*")

    def test_header_is_only_the_title(self):
        self.assertEqual(weekly.header_text("ATT Sales Rep Frisco"), "*ATT Sales Rep Frisco*")

    def test_stats(self):
        txt = weekly.stats_text([cand("A"), cand("B", ok=False, stars="2"),
                                 cand("C"), cand("D", ok=False, stars="")])
        self.assertIn("People seen: *4*", txt)
        self.assertIn("Invited back: *2* (50%)", txt)
        self.assertIn("Removed: *2* (50%)", txt)
        self.assertIn("Avg rating: *3.3*", txt)

    def test_removed_split_dq_and_declined(self):
        txt = weekly.stats_text([cand("A"), cand("B", ok=False),
                                 cand("C", q="Disqualify - Declined"),
                                 cand("D", q="Disqualify - Declined")])
        self.assertIn("Removed: *3* (75%)", txt)
        self.assertIn("DQ: *1*", txt)
        self.assertIn("Declined: *2*", txt)

    def test_totals_under_the_week_and_cleared_with_it(self):
        cl, threads = ThreadSlack(), {}
        hist = {"frisco": [(MON - dt.timedelta(days=14), cand("Old1", ok=False)),
                           (MON - dt.timedelta(days=7), cand("Old2")),
                           (MON, cand("Ana"))]}
        mon = day(MON, [cand("Ana")])
        weekly.publish_week([mon], "C1", cl=cl, threads=threads, crop=False, history=hist)
        weekly.publish_week([mon], "C1", cl=cl, threads=threads, crop=False, history=hist)
        texts = cl.thread(threads["frisco"])
        self.assertEqual(len(texts), 2)                   # refresh took the totals down too
        week, total = texts[1].split("\n\n")
        self.assertIn("People seen: *1*", week)
        self.assertTrue(total.startswith("*Total stats for this ad* _(since 9/14)_"))
        self.assertIn("People seen: *3*", total)
        self.assertIn("Invited back: *2* (67%)", total)

    def test_tuesday_replaces_monday_and_keeps_last_week(self):
        cl, threads = ThreadSlack(), {}
        last = MON - dt.timedelta(days=7)
        weekly.publish_week([day(last, [cand("Old")])], "C1", cl=cl,
                            threads=threads, crop=False, history={})
        mon = day(MON, [cand("Ana")])
        tue = day(MON + dt.timedelta(days=1), [cand("Bo", ok=False)])
        weekly.publish_week([mon], "C1", cl=cl, threads=threads, crop=False, history={})
        got = weekly.publish_week([mon, tue], "C1", cl=cl, threads=threads, crop=False, history={})
        self.assertEqual(got["threads_new"], 0)
        self.assertEqual(got["cleared"], 2)               # Monday's list + numbers
        texts = cl.thread(threads["frisco"])
        self.assertEqual(len(texts), 4)                   # last week 2 + this week 2
        self.assertIn("WE 9.27", texts[0])
        self.assertTrue(texts[2].startswith("*Monday - Tuesday · WE 10.4*"))
        self.assertIn("Ana", texts[2])
        self.assertIn("Bo", texts[2])
        self.assertIn("People seen: *2*", texts[3])
        self.assertTrue(texts[3].startswith("*Week so far · WE 10.4*"))

    def test_person_reply_never_deleted(self):
        cl, threads = ThreadSlack(), {}
        mon = day(MON, [cand("Ana")])
        weekly.publish_week([mon], "C1", cl=cl, threads=threads, crop=False, history={})
        cl.msgs.append({"ts": "999.1", "thread_ts": threads["frisco"],
                        "text": "WE 10.4 looks good", "user": "UCARLOS", "files": []})
        weekly.publish_week([mon], "C1", cl=cl, threads=threads, crop=False, history={})
        self.assertIn("WE 10.4 looks good", cl.thread(threads["frisco"]))

    def test_tag_is_not_a_prefix_match(self):
        self.assertTrue(weekly._tagged("*Monday · WE 11.1*", "WE 11.1"))
        self.assertFalse(weekly._tagged("*Monday · WE 11.15*", "WE 11.1"))


class LiveSlack(ThreadSlack):
    """+ header edits and pins, for the nightly / redo."""

    def __init__(self):
        super().__init__()
        self.pins, self.updates, self.updates_log = [], {}, []

    def chat_update(self, **kw):
        self.updates[kw["ts"]] = kw["text"]
        self.updates_log.append(kw["ts"])
        for m in self.msgs:
            if m["ts"] == kw["ts"]:
                m["text"] = kw["text"]

    def pins_add(self, **kw):
        self.pins.append(kw["timestamp"])


def week_of(by_day):
    """build() stand-in: {date: [cands]} -> a DayReport per asked day."""
    def build(d, cl=None, cache=None):
        return day(d, list(by_day.get(d, [])))
    return build


@mock.patch.object(post, "_uploads", fake_uploads)
@mock.patch.object(weekly, "ad_history", lambda *a, **k: {})
@mock.patch("automations.shared.slack_metrics_post.wait_for_share", lambda *a, **k: True)
class LivePathTest(unittest.TestCase):
    """Carlos 10/7: everyone in this layout, old threads redone."""

    def setUp(self):
        import tempfile
        from pathlib import Path
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = mock.patch.object(post, "STATE_PATH", Path(self.tmp.name) / "s.json")
        p.start()
        self.addCleanup(p.stop)

    def _old_daily_thread(self, cl):
        """An ad thread as the daily layout left it: header with numbers,
        two daily replies by Lucy, one comment by a person."""
        head = cl._new(None, "*ATT Sales Rep Frisco - 50% Removed / Avg 3⭐ WE 9.27*")
        cl._new(head, "*Mon 9/21*\nAna", [{"id": "F1"}])
        cl._new(head, "*Tue 9/22*\nBo", [{"id": "F2"}])
        cl.msgs.append({"ts": "500.1", "thread_ts": head, "text": "Bo was great",
                        "user": "URAF", "files": []})
        post._save_state({"C1": {"done_days": ["2026-09-21", "2026-09-22"], "weeks": {
            "forever": {"frisco": {"thread_ts": head, "days": ["2026-09-21", "2026-09-22"],
                                   "pinned": True, "title": "ATT Sales Rep Frisco"}}}}})
        return head

    def test_redo_rewrites_the_same_thread_week_by_week(self):
        cl = LiveSlack()
        head = self._old_daily_thread(cl)
        w1, w2 = MON - dt.timedelta(days=7), MON
        build = week_of({w1: [cand("Ana")], w1 + dt.timedelta(days=1): [cand("Bo", ok=False)],
                         w2: [cand("Cy")]})
        got = weekly.redo_channel("C1", w2 + dt.timedelta(days=2), cl=cl, build=build, crop=False)
        texts = cl.thread(head)
        self.assertEqual(got["threads_new"], 0)                 # same thread, same link
        self.assertEqual(got["weeks"], 2)
        self.assertNotIn("*Mon 9/21*\nAna", texts)              # daily replies out
        self.assertIn("Bo was great", texts)                    # the person's comment stays
        self.assertEqual(cl.updates[head], "*ATT Sales Rep Frisco*")
        blocks = [t for t in texts if t.startswith("*Monday")]
        self.assertEqual(len(blocks), 2)
        self.assertTrue(blocks[0].startswith("*Monday - Friday · WE 9.27*"))   # a past week = whole week
        self.assertTrue(blocks[1].startswith("*Monday - Wednesday · WE 10.4*"))  # week 1 NOT cleared by week 2
        st = post._load_state()["C1"]
        self.assertTrue(st["weekly"])
        self.assertNotIn("redo", st)
        self.assertEqual(st["since"], "2026-09-21")
        self.assertTrue(weekly.is_weekly("C1"))

    def test_redo_never_clears_a_thread_it_opened(self):
        cl = LiveSlack()
        post._save_state({"C1": {"done_days": ["2026-09-21"]}})
        w1, w2 = MON - dt.timedelta(days=7), MON
        weekly.redo_channel("C1", w2, cl=cl, crop=False,
                            build=week_of({w1: [cand("Ana")], w2: [cand("Cy")]}))
        ts = post._load_state()["C1"]["weeks"]["forever"]["frisco"]["thread_ts"]
        blocks = [t for t in cl.thread(ts) if t.startswith("*Monday")]
        self.assertEqual(len(blocks), 2)
        self.assertIn(ts, cl.pins)                              # a new ad's thread is pinned

    def _posted_week(self, cl):
        head = cl._new(None, "*ATT Sales Rep Frisco*")
        post._save_state({"C1": {"weekly": True, "since": "2026-09-21", "weeks": {
            "forever": {"frisco": {"thread_ts": head, "days": [], "pinned": True,
                                   "title": "ATT Sales Rep Frisco"}}}}})
        weekly.publish_week([day(MON, [cand("Ana")])], "C1", cl=cl, threads={"frisco": head},
                            crop=False, history={})
        return head

    def test_add_to_week_lists_only_without_apply(self):
        cl = LiveSlack()
        head = self._posted_week(cl)
        n = len(cl.msgs)
        got = weekly.add_to_week(["Bo"], MON, "C1", cl=cl, crop=False,
                                 build=week_of({MON: [cand("Ana"), cand("Bo")]}))
        self.assertIn("would go in", got["Bo"])
        self.assertEqual(len(cl.msgs), n)
        self.assertIn("Ana", " ".join(cl.thread(head)))

    def test_add_to_week_replaces_the_block_in_the_same_thread(self):
        cl = LiveSlack()
        head = self._posted_week(cl)
        keep = cl._new(head, "*Monday - Friday · WE 9.27*\nOlder week stays")
        got = weekly.add_to_week(["Bo"], MON, "C1", apply=True, cl=cl, crop=False,
                                 build=week_of({MON: [cand("Ana"), cand("Bo")]}))
        self.assertIn("added to", got["Bo"])
        blocks = [t for t in cl.thread(head) if "WE 10.4" in t and t.startswith("*Monday")]
        self.assertEqual(len(blocks), 1)
        self.assertIn("Ana", blocks[0])
        self.assertIn("Bo", blocks[0])
        self.assertTrue(any(m["ts"] == keep for m in cl.msgs))  # another week stays
        self.assertEqual(cl.updates, {})                        # the header's mark stays
        self.assertEqual(cl.pins, [])
        self.assertEqual(sum(1 for m in cl.msgs if m["ts"] == m["thread_ts"]), 1)

    def test_add_to_week_never_opens_a_thread(self):
        cl = LiveSlack()
        self._posted_week(cl)
        n = len(cl.msgs)
        got = weekly.add_to_week(["Bo"], MON, "C1", apply=True, cl=cl, crop=False,
                                 build=week_of({MON: [cand("Bo", ad="dallas")]}))
        self.assertIn("none opened", got["Bo"])
        self.assertEqual(len(cl.msgs), n)

    def test_add_to_week_dead_thread_is_left_out(self):
        cl = LiveSlack()
        head = self._posted_week(cl)
        cl.msgs = [m for m in cl.msgs if m["thread_ts"] != head]
        got = weekly.add_to_week(["Bo"], MON, "C1", apply=True, cl=cl, crop=False,
                                 build=week_of({MON: [cand("Bo")]}))
        self.assertIn("none opened", got["Bo"])
        self.assertEqual(cl.msgs, [])

    def test_refresh_week_touches_only_that_week(self):
        cl = LiveSlack()
        head = self._posted_week(cl)
        keep = cl._new(head, "*Monday - Friday · WE 9.27*\nOlder week stays")
        later = cl._new(head, "*Monday - Friday · WE 10.11*\nNewer week stays")
        build = week_of({MON: [cand("Ana"), cand("Bo")],
                         MON + dt.timedelta(days=1): [cand("Cy", ad="dallas")]})
        got = weekly.refresh_week(MON, "C1", cl=cl, build=build, crop=False)
        self.assertEqual((got["people"], got["blocks"], got["threads_new"], got["failed"]),
                         (3, 2, 1, []))
        mine = [t for t in cl.thread(head) if t.startswith("*Monday") and "WE 10.4" in t]
        self.assertEqual(len(mine), 1)
        self.assertIn("Bo", mine[0])
        left = {m["ts"] for m in cl.msgs}
        self.assertTrue({keep, later} <= left)
        self.assertEqual(cl.updates, {})                        # title marks stay
        n = len(cl.msgs)                                        # again = nothing to do
        self.assertEqual(weekly.refresh_week(MON, "C1", cl=cl, build=build, crop=False)["blocks"], 0)
        self.assertEqual(len(cl.msgs), n)

    def test_nightly_refreshes_only_what_changed(self):
        cl = LiveSlack()
        self._old_daily_thread(cl)
        tue = MON + dt.timedelta(days=1)
        by_day = {MON: [cand("Ana")]}
        weekly.redo_channel("C1", MON, since=MON, cl=cl, build=week_of(by_day), crop=False)
        n = len(cl.msgs)
        got = weekly.publish_nightly(tue, "C1", cl=cl, build=week_of(by_day), crop=False)
        self.assertEqual(got["blocks"], 0)                      # nobody new: no Slack calls
        self.assertEqual(len(cl.msgs), n)
        by_day[tue] = [cand("Bo", ok=False)]
        got = weekly.publish_nightly(tue, "C1", cl=cl, build=week_of(by_day), crop=False)
        self.assertEqual((got["blocks"], got["cleared"]), (1, 2))
        ad = post._load_state()["C1"]["weeks"]["forever"]["frisco"]
        self.assertIn(tue.isoformat(), ad["days"])              # reconcile_pins reads days
        self.assertEqual(ad["stats"][tue.isoformat()]["removed"], 1)

    def test_one_ad_failing_does_not_stop_the_rest(self):
        """Carlos 10/29: one ad's error ended the pass, and the ads after it
        (three new ones) never got a thread. Now the bad ad is skipped and
        named, the rest post, and a retry reuses the thread it had opened."""
        cl = LiveSlack()
        boom = {"on": True}
        real = cl.files_upload_v2

        def upload(**kw):
            if boom["on"] and "Ana" in kw.get("initial_comment", ""):
                raise RuntimeError("read timed out")
            return real(**kw)
        cl.files_upload_v2 = upload
        by_day = {MON: [cand("Ana", ad="frisco"), cand("Ana2", ad="frisco"),
                        cand("Bo", ad="dallas")]}
        got = weekly.publish_nightly(MON, "C1", cl=cl, build=week_of(by_day), crop=False)
        self.assertEqual([t for t, _ in got["failed"]], ["ATT Sales Rep Frisco"])
        self.assertIn("read timed out", got["failed"][0][1])
        wk = post._load_state()["C1"]["weeks"]["forever"]
        self.assertIn("2026-09-28", wk["dallas"]["days"])           # the next ad still posted
        frisco_ts = wk["frisco"]["thread_ts"]                         # opened thread kept
        self.assertTrue(frisco_ts)
        self.assertEqual(got["no_thread"], [])
        boom["on"] = False
        got = weekly.publish_nightly(MON, "C1", cl=cl, build=week_of(by_day), crop=False)
        self.assertEqual(got["failed"], [])
        self.assertEqual(got["threads_new"], 0)                      # no second header
        self.assertEqual(post._load_state()["C1"]["weeks"]["forever"]["frisco"]["thread_ts"],
                         frisco_ts)

    def test_ad_with_interviews_but_no_thread_is_named(self):
        cl = LiveSlack()
        cl.chat_postMessage = mock.Mock(side_effect=RuntimeError("channel_not_found"))
        by_day = {MON: [cand("Ana", ad="midlothian")]}
        got = weekly.publish_nightly(MON, "C1", cl=cl, build=week_of(by_day), crop=False)
        self.assertEqual(got["no_thread"], ["midlothian"])
        self.assertEqual(len(got["failed"]), 1)

    def test_live_closed_mark_on_the_title(self):
        """Maddie + Carlos 10/20: ✅ while the ad had a 1st round in the last
        7 days, ❌ after a week without one, ✅ again when it comes back."""
        cl = LiveSlack()
        by_day = {MON: [cand("Ana")]}
        weekly.redo_channel("C1", MON, since=MON, cl=cl, build=week_of(by_day), crop=False)
        ts = post._load_state()["C1"]["weeks"]["forever"]["frisco"]["thread_ts"]
        weekly.publish_nightly(MON + dt.timedelta(days=1), "C1", cl=cl,
                               build=week_of(by_day), crop=False, mark=True)
        self.assertEqual(cl.updates[ts], "✅ *ATT Sales Rep Frisco*")
        nxt = MON + dt.timedelta(days=7)
        dry = weekly.mark_status("C1", nxt, cl=cl, dry_run=True)
        self.assertEqual(dry["closed"], ["ATT Sales Rep Frisco"])
        self.assertEqual(cl.updates[ts], "✅ *ATT Sales Rep Frisco*")     # dry run edits nothing
        weekly.publish_nightly(nxt, "C1", cl=cl, build=week_of(by_day), crop=False, mark=True)
        self.assertEqual(cl.updates[ts], "❌ *ATT Sales Rep Frisco*")
        n = len(cl.updates_log)
        weekly.mark_status("C1", nxt, cl=cl)
        self.assertEqual(len(cl.updates_log), n)                          # unchanged: no Slack call
        by_day[nxt + dt.timedelta(days=1)] = [cand("Bo")]
        weekly.publish_nightly(nxt + dt.timedelta(days=1), "C1", cl=cl,
                               build=week_of(by_day), crop=False, mark=True)
        self.assertEqual(cl.updates[ts], "✅ *ATT Sales Rep Frisco*")

    def test_only_live_threads_stay_pinned(self):
        """Eve 10/20: the pins ARE the live ads -- a ❌ thread loses its pin
        the night it closes (not 21 days later); a leftover "Live ads"
        message from 0137a391 comes down."""
        cl = LiveSlack()
        cl.pins_remove = lambda **kw: cl.pins.remove(kw["timestamp"])
        by_day = {MON: [cand("Ana")]}
        weekly.redo_channel("C1", MON, since=MON, cl=cl, build=week_of(by_day), crop=False)
        ts = post._load_state()["C1"]["weeks"]["forever"]["frisco"]["thread_ts"]
        self.assertIn(ts, cl.pins)
        st = post._load_state()
        st["C1"]["live_board"] = {"ts": "9.9", "text": "x", "pinned": True}
        post._save_state(st)
        cl.pins.append("9.9")
        post.reconcile_pins(["C1"], today=MON + dt.timedelta(days=6), cl=cl, dry_run=False)
        self.assertIn(ts, cl.pins)                                        # still ✅
        post.reconcile_pins(["C1"], today=MON + dt.timedelta(days=7), cl=cl, dry_run=False)
        self.assertNotIn(ts, cl.pins)                                     # ❌ = unpinned
        self.assertTrue(weekly.drop_live_board("C1", cl=cl))
        self.assertNotIn("9.9", cl.pins)
        self.assertNotIn("live_board", post._load_state()["C1"])

    def test_redo_since_keeps_earlier_daily_replies(self):
        """Drew 10/8: the old source channel is gone, so --since 9/28 keeps
        the 9/14-9/25 daily replies (and their photo batches) as they are."""
        since = dt.date(2026, 9, 28)
        msgs = [{"ts": "1.0", "text": "*Thu 9/24*\nAna", "files": [{"id": "a"}]},
                {"ts": "1.1", "text": "", "files": [{"id": "b"}]},
                {"ts": "1.2", "text": "*Mon 9/28*\nBo", "files": [{"id": "c"}]},
                {"ts": "1.3", "text": "", "files": [{"id": "d"}]},
                {"ts": "1.4", "text": "*Monday · WE 10.4*", "files": []}]
        self.assertEqual([m["ts"] for m in weekly._to_clear(msgs, since)], ["1.2", "1.3", "1.4"])


class TotalsTest(unittest.TestCase):
    """Kash 12/12: the ad's total said 35 under a week of 47."""

    def test_the_reports_days_come_from_the_reports(self):
        old = (MON - dt.timedelta(days=7), cand("Old"))
        got = weekly.with_reports({"frisco": [old, (MON, cand("Ana"))]},
                                  [day(MON, [cand("Ana"), cand("Marcus"), cand("X", ad=None)])])
        self.assertEqual([c.name for _, c in got["frisco"]], ["Old", "Ana", "Marcus"])
        self.assertEqual(list(got), ["frisco"])

    def test_history_counts_people_placed_by_an_answer_or_appstream(self):
        from automations.ad_photo_threads import config
        book = mock.Mock()
        book.resolve.side_effect = lambda t: "frisco" if t == "Frisco" else None
        row = lambda n, t="": {config.COL_DATE: "9/28/2026", config.COL_NAME: n, config.COL_TITLE: t}
        tabs = {"T": [row("Typed", "Frisco"), row("Answered"), row("Found"),
                      row("Twin"), row("Nobody")]}
        with mock.patch.object(config, "SOURCES", [{"tab": "T", "label": "T"}]), \
                mock.patch.object(config, "LIVE_CHANNEL_ID", "C1"), \
                mock.patch.object(config, "NO_AD_ANSWERS", {"2026-09-28|answered": "Frisco"}), \
                mock.patch.object(config, "NO_AD_SAME_PERSON", {"2026-09-28|twin": "Typed"}), \
                mock.patch.object(post, "_load_state", lambda: {"C1": {"appstream_ads": {
                    "2026-09-28|found": "Frisco", "2026-09-28|twin": "Frisco"}}}), \
                mock.patch.object(collect, "read_tabs", lambda sh, cache: tabs):
            got = weekly.ad_history(book, MON, MON, cache={"_tabs": tabs})
        self.assertEqual([c.name for _, c in got["frisco"]], ["Typed", "Answered", "Found"])

    def test_someone_the_sheet_has_no_ad_for_stays_in_later_totals(self):
        # Eve 12/24, Salik: placed by the Call List or the Slack line, they
        # were in their own week's total and gone from the next one.
        from automations.ad_photo_threads import config
        book = mock.Mock()
        book.resolve.side_effect = lambda t: "frisco" if t == "Frisco" else None
        book.display.side_effect = lambda k: "Frisco"
        lost, typed, extra = cand("Lost"), cand("Typed"), cand("Extra")
        for c, title in ((lost, "Ad pen"), (typed, "Frisco"), (extra, "")):
            c.ad, c.title_raw = "frisco", title
        extra.unlisted = True
        rep = day(MON, [lost, typed, extra])
        rep.book = book
        row = lambda n, t="": {config.COL_DATE: "9/28/2026", config.COL_NAME: n, config.COL_TITLE: t}
        rows = [row("Typed", "Frisco"), row("Lost", "Ad pen")]
        state = {}
        with mock.patch.object(config, "SOURCES", [{"tab": "T", "label": "T"}]), \
                mock.patch.object(config, "LIVE_CHANNEL_ID", "C1"), \
                mock.patch.object(post, "_load_state", lambda: state), \
                mock.patch.object(post, "_save_state", state.update), \
                mock.patch.object(collect, "read_tabs", lambda sh, cache: {"T": rows}):
            names = lambda: sorted(c.name for _, c in weekly.ad_history(
                book, MON, MON, cache={"_tabs": 1}).get("frisco", []))
            self.assertEqual(names(), ["Typed"])
            self.assertEqual(weekly.remember_ads([rep], "C1"), 2)
            self.assertEqual(names(), ["Extra", "Lost", "Typed"])
            rows.append(row("Extra", "Frisco"))          # typed later: counted once
            self.assertEqual(names(), ["Extra", "Lost", "Typed"])
            rep.candidates = [typed]                     # the day read again, fixed
            weekly.remember_ads([rep], "C1")
            self.assertEqual(state["C1"]["placed_ads"], {})

    def test_posting_days_crosses_weeks(self):
        got = weekly.posting_days(MON, MON + dt.timedelta(days=20))
        self.assertEqual(got[0], MON)
        self.assertGreaterEqual(len(got), 15)
        self.assertNotIn(6, {d.weekday() for d in got})

    def test_fix_totals_edits_only_the_total(self):
        cl = ThreadSlack()
        head = cl._new(None, "*ATT Sales Rep Frisco*")
        edits = []
        cl.chat_update = lambda **kw: (edits.append(kw), [m.update(text=kw["text"])
                                       for m in cl.msgs if m["ts"] == kw["ts"]])
        week = "*Week so far · WE 10.4*\n:busts_in_silhouette: People seen: *2*"
        cl._new(head, week + "\n\n" + weekly.totals_text([(MON, cand("Ana"))]))
        cl._new(head, "*Week total · WE 9.27*\nold\n\n*Total stats for this ad* x *1*")
        rep = day(MON, [cand("Ana"), cand("Marcus")])
        state = {"C1": {"since": "2026-09-28", "weeks": {"all": {"frisco": {"thread_ts": head}}}}}
        run = lambda **kw: weekly.fix_totals(MON, "C1", cl=cl, build=lambda d, **k: rep,
                                             threads={"frisco": head}, **kw)
        with mock.patch.object(post, "_load_state", lambda: state), \
                mock.patch.object(weekly, "load_seconds", lambda: None), \
                mock.patch.object(weekly, "ad_history", lambda *a, **k: {"frisco": [(MON, cand("Ana"))]}):
            self.assertEqual(run(), {"ATT Sales Rep Frisco": "1 -> 2"})
            self.assertEqual(edits, [])
            run(apply=True)
            self.assertEqual(len(edits), 1)
            self.assertTrue(edits[0]["text"].startswith(week + "\n\n*Total stats"))
            self.assertIn("People seen: *2*", edits[0]["text"].split("\n\n")[1])
            self.assertEqual(run(), {})                   # already right: nothing to do


class RedoAllTest(unittest.TestCase):
    def test_skips_weekly_offices_and_keeps_going_after_a_failure(self):
        from automations.ad_photo_threads import config, run
        offices = [{"key": k, "owner": k, "live": True, "live_channel": "C" + k}
                   for k in ("a", "b", "c")]
        done = []

        def redo(ch, through, crop=True):
            if ch == "Cb":
                raise RuntimeError("boom")
            done.append(ch)
            return {"weeks": 1, "blocks": 1, "threads_new": 0, "untouched": []}
        with mock.patch.object(config, "OFFICES", offices),                 mock.patch.object(config, "use", lambda o: setattr(config, "LIVE_CHANNEL_ID", o["live_channel"])),                 mock.patch.object(weekly, "is_weekly", lambda ch: ch == "Ca"),                 mock.patch.object(weekly, "redo_channel", redo):
            rc = run.redo_all(MON)
        self.assertEqual(rc, 1)
        self.assertEqual(done, ["Cc"])


if __name__ == "__main__":
    unittest.main()
