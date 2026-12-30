import unittest

from automations.lucy_screens import run
from automations.lucy_screens.run import _column, _needs_open, _seconds, open_alerts, page, running_now


def _m(ts, key, state="open 2026-11-01", marks=(), title="*Report X* — failed"):
    return {"ts": str(ts), "text": f"{title}\n\n_incident · {key} · {state}_",
            "reactions": [{"name": n} for n in marks]}


class DisplayStaysOn(unittest.TestCase):
    """Lucy 1's monitor went black 2026-11-23: the Mac never slept, the display did."""

    def test_each_tick_holds_the_display_awake_past_the_next_tick(self):
        from unittest import mock
        with mock.patch.object(run.sys, "platform", "darwin"), \
                mock.patch.object(run.subprocess, "Popen") as popen:
            run.keep_display_on()
        cmd = popen.call_args.args[0]
        self.assertEqual(cmd[:2], ["/usr/bin/caffeinate", "-d"])
        self.assertNotIn("-u", cmd)                        # would reset the idle clock
        self.assertGreater(int(cmd[cmd.index("-t") + 1]), 60)  # ticks are 60s apart
        self.assertTrue(popen.call_args.kwargs["start_new_session"])

    def test_not_a_mac_does_nothing(self):
        from unittest import mock
        with mock.patch.object(run.sys, "platform", "win32"), \
                mock.patch.object(run.subprocess, "Popen") as popen:
            run.keep_display_on()
        popen.assert_not_called()


class Alerts(unittest.TestCase):
    def setUp(self):
        # these pin the everyday page; their tiny timestamps land on Dec 31 1969,
        # which is New Year's (its own page is in test_new_year)
        from unittest import mock
        p = mock.patch.object(run.new_year, "is_new_year", return_value=False)
        p.start(), self.addCleanup(p.stop)

    def test_superseded_and_plain_posts_are_left_out(self):
        got = open_alerts([_m(1, "a", "superseded 2026-10-30"),
                           {"ts": "2", "text": ":large_green_circle: *Nothing to do*"}])
        self.assertEqual(got, [])

    def test_check_mark_and_resolved_are_left_out(self):
        got = open_alerts([_m(1, "a", marks=["white_check_mark"]),
                           _m(2, "b", title="✅ · *RESOLVED* x")])
        self.assertEqual(got, [])

    def test_one_row_per_key_newest_decides(self):
        self.assertEqual(open_alerts([_m(1, "a"), _m(2, "a", marks=["white_check_mark"])]), [])
        got = open_alerts([_m(1, "a"), _m(2, "a", marks=["pending"])])
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["working"])

    def test_newer_superseded_post_closes_an_older_open_one(self):
        self.assertEqual(open_alerts([_m(1, "a"), _m(2, "a", "superseded 2026-11-01")]), [])

    def test_failed_read_is_never_all_clear(self):
        self.assertNotIn("All green", page(None, 0))
        self.assertIn("All green", page([], 0))

    def test_headline_counts_everything_not_green_fixing_first(self):
        out = page([{"title": "a", "ts": 0, "working": False},
                    {"title": "b", "ts": 0, "working": True}], 60)
        self.assertIn("2 not green", out)
        self.assertIn("Nobody on it yet (1)", out)
        self.assertIn("Being worked on (1)", out)
        self.assertLess(out.index("Nobody on it yet (1)"), out.index("Being worked on (1)"))
        out = page([{"title": "b", "ts": 0, "working": True}], 60)
        self.assertIn("1 not green", out)
        self.assertIn('<h1 class="work">', out)       # nothing to fix: not red
        self.assertIn("Nobody on it yet (0)", out)

    def test_ran_clean_and_waiting_get_their_own_lists(self):
        out = page([{"title": "cancel", "ts": 0, "working": True, "who": "Megan",
                     "clean_at": 3600},
                    {"title": "tableau", "ts": 0, "working": False, "waiting": True}],
                   7200)
        self.assertIn("Ran clean since", out)
        self.assertIn("ran clean 1h ago", out)
        self.assertNotIn("Being worked on", out)       # ran clean outranks the mark
        self.assertIn("Waiting on a source or an approval (1)", out)
        self.assertIn("Nobody on it yet (0)", out)

    def test_who_from_reaction_and_shown_on_row(self):
        msgs = [{"ts": "1.0", "text": "_incident · k · open 2026-11-03_ boom",
                 "reactions": [{"name": "pending", "users": ["U088E2KJEV8", "U0BCG8F9B5Z"]}]}]
        got = open_alerts(msgs)
        self.assertEqual(got[0]["who"], "Eve")
        self.assertIn('class="who">Eve<', page(got, 60))

    def test_who_note_regex(self):
        self.assertEqual(run._NOTE.search("Working on it \u2014 Megan \u2014 sara").group(1), "Megan")
        self.assertEqual(run._NOTE.search("Working on it - Eve").group(1), "Eve")

    def test_titles_are_escaped(self):
        self.assertIn("&lt;b&gt;", page([{"title": "<b>", "ts": 0, "working": False}], 60))


class OpensOnce(unittest.TestCase):
    def test_new_restart_or_new_page_opens_same_one_does_not(self):
        self.assertTrue(_needs_open("alerts", "boot1", ""))
        self.assertTrue(_needs_open("alerts", "boot2", "boot1 alerts"))
        self.assertTrue(_needs_open("runs", "boot1", "boot1 alerts"))
        self.assertFalse(_needs_open("alerts", "boot1", "boot1 alerts"))

    def test_new_look_for_the_photo_opens_it_once_more(self):
        # Lucy 2 on 2026-11-25: the plain photo was open with no refresh of its
        # own, so the Christmas page only shows if a new look re-opens it.
        self.assertTrue(_needs_open("photo", "boot1", "boot1 photo", "abc123"))
        self.assertFalse(_needs_open("photo", "boot1", "boot1 photo abc123", "abc123"))
        self.assertTrue(_needs_open("photo", "boot1", "boot1 photo abc123", "def456"))


class Runs(unittest.TestCase):
    def test_elapsed_formats(self):
        self.assertEqual(_seconds("05:03"), 303)
        self.assertEqual(_seconds("01:00:00"), 3600)
        self.assertEqual(_seconds("1-00:00:10"), 86410)

    def test_running_names_and_skips_itself(self):
        ps = ("  10:00 Python -u -m automations.office_metrics.run --office joe\n"
              "  00:05 Python -m automations.lucy_screens.run\n"
              "  46:00 Python -m automations.day_orchestrator.run --x\n"
              "  00:05 Python -m automations.day_orchestrator.mini_control --loop\n")
        got = running_now(ps, {"automations.office_metrics.run":
                               [(["--office", "joe"], "Joe"), (["--office", "al"], "Al")]})
        self.assertEqual(got, [{"name": "Joe", "secs": 600}])

    def test_office_metrics_show_under_their_real_module_name(self):
        """Lucy 5 ran Kash's metrics while the screen said nothing was running
        (2026-12-30). Uses the real schedule, so a rename breaks this."""
        ps = ("  03:01 python3.9 -u -m automations.office_metrics.runner "
              "--office kash --live --only order_log --fresh\n"
              "  00:20 python3.9 -u -m automations.b2b_metrics.runner --all --post\n")
        got = running_now(ps, run._names())
        self.assertEqual(len(got), 2)
        self.assertIn("Kash", got[0]["name"])

    def test_silent_lucy_is_never_drawn_as_idle(self):
        html = _column("Lucy 1", {"at": 0, "reports": [], "running": []}, 1000)
        self.assertIn("No update", html)
        self.assertNotIn("Nothing running", html)

    def test_bar_counts_finished_not_only_done(self):
        html = _column("Lucy 1", {"at": 0, "running": [], "reports": [
            {"name": "a", "status": "DONE"}, {"name": "b", "status": "FAILED"},
            {"name": "c", "status": "PENDING"}, {"name": "d", "status": "PENDING"}]}, 1)
        self.assertIn("2 of 4", html)


if __name__ == "__main__":
    unittest.main()


class EverythingNotGreen(unittest.TestCase):
    """Megan 2026-12-12: "Lucy 4 should tell me everything not in green in the
    alerts channel for the last 7 days." """

    def test_plain_post_without_a_check_is_listed_and_pings_are_dropped(self):
        got = open_alerts([{"ts": "5", "text": "<@U04G5HJBGFN> <@U088E2KJEV8> :key: "
                            "*SaraPlus wants a new password* \u2014 stopped"}])
        self.assertEqual(len(got), 1)
        self.assertTrue(got[0]["title"].startswith("SaraPlus wants a new password"))

    def test_green_posts_are_left_out(self):
        self.assertEqual(open_alerts([
            {"ts": "1", "text": ":key: reset", "reactions": [{"name": "white_check_mark"}]},
            {"ts": "2", "text": ":white_check_mark: *Trang* is back"},
            {"ts": "3", "text": "x \u00b7 *RESOLVED* Sat Dec 12"},
        ]), [])

    def test_replies_and_joins_are_not_posts(self):
        self.assertEqual(open_alerts([
            {"ts": "2", "thread_ts": "1", "text": "a reply"},
            {"ts": "3", "subtype": "channel_join", "text": "joined"},
        ]), [])

    def test_arrows_show_as_arrows(self):
        got = open_alerts([_m(1, "a", title="*Rep Sales Fill* -&gt; Sales Board")])
        self.assertEqual(got[0]["title"], "Rep Sales Fill -> Sales Board")
        self.assertIn("Rep Sales Fill -&gt; Sales Board<", page(got, 60))   # escaped once

    def test_purple_is_waiting(self):
        got = open_alerts([_m(1, "a", marks=["large_purple_circle"])])
        self.assertTrue(got[0]["waiting"])
        self.assertFalse(got[0]["working"])

    def test_seven_days(self):
        self.assertEqual(run.HISTORY_DAYS, 7)


class RanCleanSince(unittest.TestCase):
    """Cancel Feedback sat under "Being worked on -- Megan" for 12 days after it
    was fixed: its thread said it ran clean, nothing read that."""

    def _r(self, ts, text, edited=None):
        m = {"ts": str(ts), "text": text}
        if edited:
            m["edited"] = {"ts": str(edited)}
        return m

    def test_the_sentence_is_the_one_incident_thread_writes(self):
        from automations.shared import incident_thread
        self.assertEqual(run.CLEAN_NOTE, incident_thread._UNVERIFIED_SENTENCE)

    def test_clean_note_after_the_failure_counts(self):
        replies = [self._r(10, "parent"), self._r(11, ":no_entry_sign: didn't run today"),
                   self._r(12, "Working on it \u2014 Megan"),
                   self._r(13, "*Cancel* ran clean, but nothing can confirm it DELIVERED, so this stays open.")]
        self.assertEqual(run.ran_clean_at(replies, 10), 13.0)

    def test_a_failure_after_the_clean_note_wins(self):
        replies = [self._r(13, "x ran clean, but nothing can confirm it delivered"),
                   self._r(14, ":x: Order Log failed")]
        self.assertIsNone(run.ran_clean_at(replies, 10))

    def test_a_status_line_edited_later_counts_as_later(self):
        replies = [self._r(12, "*Failed again today* \u2014 6 more runs", edited=20),
                   self._r(13, "x ran clean, but nothing can confirm it delivered")]
        self.assertIsNone(run.ran_clean_at(replies, 10))

    def test_triage_and_working_lines_are_not_run_results(self):
        replies = [self._r(13, "x ran clean, but nothing can confirm it delivered"),
                   self._r(14, "*Needs one of you.* It failed and there's no log for it"),
                   self._r(15, "*Lucy has this.* It failed")]
        self.assertEqual(run.ran_clean_at(replies, 10), 13.0)

    def test_no_note_no_clean(self):
        self.assertIsNone(run.ran_clean_at([self._r(11, ":x: failed")], 10))

    def test_thread_read_once_then_cached(self):
        from unittest import mock
        import tempfile, pathlib
        client = mock.Mock()
        client.conversations_replies.return_value = {"messages": [
            {"ts": "1.000000", "text": "parent"},
            {"ts": "2", "text": "Working on it \u2014 Megan"},
            {"ts": "3", "text": "x ran clean, but nothing can confirm it delivered"}]}
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(run, "THREADS", pathlib.Path(d) / "t.json"), \
                mock.patch("automations.shared.incident_thread._client", return_value=client), \
                mock.patch("automations.shared.slack_retry.read", side_effect=lambda f, **k: f(**k)):
            a = [{"title": "t", "ts": 1.0, "working": True, "who": "", "replies": "3"}]
            run.fill_threads(a, now=100)
            self.assertEqual((a[0]["who"], a[0]["clean_at"]), ("Megan", 3.0))
            b = [{"title": "t", "ts": 1.0, "working": True, "who": "", "replies": "3"}]
            run.fill_threads(b, now=160)
            self.assertEqual(client.conversations_replies.call_count, 1)
            self.assertEqual(b[0]["clean_at"], 3.0)
            run.fill_threads(b, now=100 + run.REREAD_AFTER)
            self.assertEqual(client.conversations_replies.call_count, 2)

    def test_a_failed_read_keeps_what_it_knew(self):
        from unittest import mock
        import tempfile, pathlib, json
        with tempfile.TemporaryDirectory() as d:
            t = pathlib.Path(d) / "t.json"
            t.write_text(json.dumps({"1.000000": {"seen": "2", "read_at": 0, "who": "Eve", "clean_at": 2.0}}))
            with mock.patch.object(run, "THREADS", t), \
                    mock.patch("automations.shared.incident_thread._client", side_effect=RuntimeError("down")):
                a = [{"title": "t", "ts": 1.0, "working": True, "who": "", "replies": "9"}]
                run.fill_threads(a, now=10_000)
            self.assertEqual((a[0]["who"], a[0]["clean_at"]), ("Eve", 2.0))


class WhoHoldsTheMark(unittest.TestCase):
    def test_lucys_own_retries_say_lucy_not_an_older_name(self):
        replies = [{"ts": "2", "text": "Working on it \u2014 Eve"},
                   {"ts": "3", "text": "*Lucy has this.* It failed. She re-runs it"}]
        self.assertEqual(run.who_in(replies), "Lucy")

    def test_a_person_after_lucy_wins(self):
        replies = [{"ts": "2", "text": "*Lucy has this.* It failed."},
                   {"ts": "3", "text": "Working on it \u2014 Megan"}]
        self.assertEqual(run.who_in(replies), "Megan")

    def test_working_on_it_inside_another_line_is_not_a_name(self):
        self.assertEqual(run.who_in([{"ts": "2", "text": "Eve said working on it - later"}]), "")
