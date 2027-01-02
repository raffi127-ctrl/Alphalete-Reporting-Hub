"""python -m unittest automations.ad_photo_threads.test_channel_audit"""
import datetime as dt
import unittest
from unittest import mock

from automations.ad_photo_threads import channel_audit as ca
from automations.ad_photo_threads import collect

MON = dt.date(2026, 12, 7)


def day(people=0, photos=0, found=False, replies=0, images=0, d=MON, tabs=(), threads=()):
    return {"day": d, "people": people, "with_photo": photos,
            "missing_tabs": list(tabs), "missing_threads": list(threads),
            "thread": {"found": found, "replies": replies, "images": images}}


def ts(d: dt.date, hour: int) -> float:
    return dt.datetime.combine(d, dt.time(hour), collect.CENTRAL).timestamp()


EVENING = ts(MON, 17)


class Judge(unittest.TestCase):
    def test_tre_thread_full_but_nobody_read(self):
        lvl, why = ca.judge(day(found=True, replies=23, images=23), None, ts(MON - dt.timedelta(days=7), 17))
        self.assertEqual(lvl, ca.RED)
        self.assertIn("0 candidates", why)

    def test_rashad_people_no_photos(self):
        lvl, why = ca.judge(day(people=28, photos=0, found=False, threads=["Elevate"]), None, EVENING)
        self.assertEqual(lvl, ca.RED)
        self.assertIn("no 1st rounds thread", why)
        lvl, why = ca.judge(day(people=28, photos=0, found=True, replies=28, images=28), None, EVENING)
        self.assertEqual(lvl, ca.RED)
        self.assertIn("0 of 28", why)
        self.assertIn("names not matching", why)

    def test_not_posted(self):
        lvl, why = ca.judge(day(people=10, photos=10, found=True, replies=10, images=10),
                            None, ts(MON, 9))
        self.assertEqual(lvl, ca.RED)
        self.assertIn("wasn't updated", why)

    def test_low_ratio_is_yellow(self):
        lvl, _ = ca.judge(day(people=10, photos=3, found=True, replies=10, images=3), None, EVENING)
        self.assertEqual(lvl, ca.YELLOW)

    def test_four_missing_is_said_even_over_half(self):
        d = day(people=26, photos=21, found=True, replies=24, images=11)
        d["unmatched"] = 2                    # Salik 12/7
        lvl, why = ca.judge(d, None, EVENING)
        self.assertEqual(lvl, ca.YELLOW)
        self.assertEqual(why, "5 of 26 people without a photo (2 screenshots in the thread matched nobody)")
        self.assertEqual(ca.judge(day(people=26, photos=23, found=True, replies=24, images=11),
                                  None, EVENING)[0], ca.OK)

    def test_another_offices_title_is_still_a_new_name_here(self):
        from automations.ad_photo_threads import config

        class Cl:
            def conversations_history(self, **kw):
                return {"messages": [{"user": "U2", "ts": "1", "reply_count": 12,
                                      "text": "*1ST ROUND THREAD 11/30*"}]}
        config.use(config.office("kash"))     # reads like Jacob's title
        try:
            self.assertIn("1ST ROUND THREAD 11/30", ca.unrecognised_thread(Cl(), MON))
        finally:
            config.use(config.office("rafael"))

    def test_ok(self):
        lvl, why = ca.judge(day(people=10, photos=9, found=True, replies=10, images=9), None, EVENING)
        self.assertEqual((lvl, why), (ca.OK, "9/10 with photo"))

    def test_quiet_one_day_then_two(self):
        self.assertEqual(ca.judge(day(), day(people=5, d=dt.date(2026, 12, 4)), EVENING)[0], ca.QUIET)
        lvl, why = ca.judge(day(), day(d=dt.date(2026, 12, 4)), EVENING)
        self.assertEqual(lvl, ca.YELLOW)
        self.assertIn("Fri 12/4", why)

    def test_renamed_thread_is_red(self):
        d = day(people=0)
        d["thread"]["other"] = "FIRST ROUND THREAD 12/7 (14 replies)"
        lvl, why = ca.judge(d, None, EVENING)
        self.assertEqual(lvl, ca.RED)
        self.assertIn("FIRST ROUND THREAD 12/7", why)

    def test_silent_room_is_red(self):
        d = day()
        d["thread"]["room_msgs"] = 0          # Algemar 12/7: room moved
        before = day(d=dt.date(2026, 12, 4))
        before["thread"]["room_msgs"] = 0
        lvl, why = ca.judge(d, before, EVENING)
        self.assertEqual(lvl, ca.RED)
        self.assertIn("new Slack channel", why)
        self.assertIn("Fri 12/4 or Mon 12/7", why)
        d["thread"]["room_msgs"] = 6          # people talked, just no 1st rounds
        self.assertEqual(ca.judge(d, None, EVENING)[0], ca.QUIET)

    def test_one_silent_day_is_not_red(self):
        d = day()
        d["thread"]["room_msgs"] = 0          # Jennifer 12/30: thread the day before
        before = day(people=5, photos=5, found=True, replies=9, images=5, d=dt.date(2026, 12, 4))
        self.assertEqual(ca.judge(d, before, EVENING)[0], ca.QUIET)

    def test_room_messages_skips_lucy_bots_joins(self):
        class Cl:
            def conversations_history(self, **kw):
                return {"messages": [{"user": "U0BCG8F9B5Z", "text": "Lucy Processed Resumes"},
                                     {"bot_id": "B1", "text": "bot"},
                                     {"user": "U1", "subtype": "channel_join"},
                                     {"user": "U2", "text": "AM breakdown"}]}
        self.assertEqual(ca.room_messages(Cl(), MON), len(collect.source_channels()))

    def test_missing_tab(self):
        self.assertEqual(ca.judge(day(tabs=["Tre Mitchell"]), None, EVENING)[0], ca.RED)


class TalkIsNotAThread(unittest.TestCase):
    """Luke and Mercy 12/18: a question about 1st rounds isn't the day's thread."""

    def look(self, title, shots=0):
        class Cl:
            def conversations_history(self, **kw):
                return {"messages": [{"ts": "1.0", "user": "U1", "reply_count": 20, "text": title}]}

            def conversations_replies(self, **kw):
                return {"messages": [{"ts": f"2.{i}", "files": [{"mimetype": "image/png"}]}
                                     for i in range(shots)]}
        from automations.ad_photo_threads import config
        config.use(config.office("mercy"))
        try:
            return ca.unrecognised_thread(Cl(), dt.date(2026, 12, 18))
        finally:
            config.use(config.office("rafael"))

    def test_talk(self):
        for t in ("We are not booking enough first rounds",
                  "Hi when were booking applicants for 1st round, lets make sure that we",
                  "Hey were we able to confirm the 9am 1st rounds?"):
            self.assertEqual(self.look(t), "", t)

    def test_renamed_threads_still_flag(self):
        for t in ("1ST ROUND THREAD 11/30", "FIRST ROUND THREAD", "THURSDAY 12/10 FIRST RNDS",
                  ":sparkles: *Elevate- 1st rounds - December 17th*", "FRIDAY 12/11 INTERVIEWS"):
            self.assertTrue(self.look(t), t)

    def test_undated_title_with_screenshots_flags(self):
        self.assertTrue(self.look("1st rounds", shots=5))


class NobodyCame(unittest.TestCase):
    """Hasan 12/31: every slot empty, and he went RED as "source changed?"."""
    EMPTY = ["*8:15*\n*no show*", "*8:45*\n*no bookings*", "*9:15*\n*the candidate cancelled* ",
             "Hey, our last slot today is at 11:15", "*EOD*\n*No candidates showed up*"]

    def came(self, *extra):
        return ca.nobody_came([{"text": t} for t in self.EMPTY + list(extra)])

    def test_empty_day(self):
        self.assertTrue(self.came())
        d = day(found=True, replies=16, images=9)
        d["thread"]["nobody"] = True
        self.assertEqual(ca.judge(d, None, EVENING)[0], ca.QUIET)

    def test_one_person_and_it_still_counts(self):
        for t in ("*10:45*\n• Sam Doe\ngood fit:white_check_mark: / 3:star:",
                  "*12:45*\n*no bookings*\n\n*1:15*\n• Sam Doe\nnot a good fit:x:",
                  "*1:15*\nSam Doe, full-time", "Sam Doe - notes ❌"):
            self.assertFalse(self.came(t), t)

    def test_no_slots_is_not_proof(self):
        self.assertFalse(ca.nobody_came([{"text": "Sam Doe - late"}, {"text": "no show"}]))
        self.assertFalse(ca.nobody_came([]))


class RateLimit(unittest.TestCase):
    def test_waits_once(self):
        class Cl:
            retry_handlers = []
        collect.wait_when_limited(Cl)
        collect.wait_when_limited(Cl)
        self.assertEqual(len(Cl.retry_handlers), 1)
        collect.wait_when_limited(object())      # a stand-in without handlers is fine


class RedoNight(unittest.TestCase):
    def test_window(self):
        from automations.ad_photo_threads import run
        at = lambda h, m=0: dt.datetime(2026, 12, 8, h, m, tzinfo=collect.CENTRAL)
        self.assertFalse(run.in_redo_night(at(16, 30)))   # the evening posts
        self.assertFalse(run.in_redo_night(at(21, 59)))
        self.assertTrue(run.in_redo_night(at(22, 0)))
        self.assertTrue(run.in_redo_night(at(1, 30)))
        self.assertFalse(run.in_redo_night(at(2, 0)))     # before the 4 AM run
        self.assertFalse(run.in_redo_night(at(8, 45)))

    def test_daytime_tick_runs_nothing(self):
        from unittest import mock
        from automations.ad_photo_threads import run, weekly
        with mock.patch.object(weekly, "redo_channel") as redo:
            got = run._scheduled_redo(dt.datetime(2026, 12, 8, 8, 45, tzinfo=collect.CENTRAL))
        self.assertIsNone(got)
        redo.assert_not_called()

    def test_past_weeks_one_per_night_tick(self):
        from unittest import mock
        from automations.ad_photo_threads import config, post, run, weekly
        state = {}
        ok = {"failed": [], "blocks": 1}
        at = lambda h: dt.datetime(2026, 12, 14, h, 0, tzinfo=collect.CENTRAL)
        with mock.patch.object(config, "SCHEDULED_WEEKS", {"salik": ["2026-11-16", "2026-11-23"]}), \
                mock.patch.object(post, "_load_state", return_value=state), \
                mock.patch.object(post, "_save_state"), \
                mock.patch.object(config, "marks_on", return_value=False), \
                mock.patch.object(config, "use"), \
                mock.patch.object(weekly, "refresh_week", return_value=ok) as ref:
            self.assertIsNone(run._scheduled_weeks(at(15)))
            ref.assert_not_called()
            self.assertEqual(run._scheduled_weeks(at(22)), "salik:2026-11-16")
            ref.return_value = {"failed": [("x", "boom")]}
            self.assertEqual(run._scheduled_weeks(at(23)), "salik:2026-11-23")
            ref.return_value = ok
            self.assertEqual(run._scheduled_weeks(at(23)), "salik:2026-11-23")
            self.assertIsNone(run._scheduled_weeks(at(23)))

    def test_timed_entry_waits_for_its_hour(self):
        from unittest import mock
        from automations.ad_photo_threads import config, post, run, weekly
        redos = {"jacob": ("2026-11-30", "2026-12-10 18:00")}
        at = lambda h, m=0: dt.datetime(2026, 12, 10, h, m, tzinfo=collect.CENTRAL)
        saved = {}
        with mock.patch.object(config, "SCHEDULED_REDOS", redos), \
                mock.patch.object(post, "_load_state", return_value={}), \
                mock.patch.object(post, "_save_state", side_effect=saved.update), \
                mock.patch.object(config, "marks_on", return_value=False), \
                mock.patch.object(config, "use"), \
                mock.patch.object(weekly, "redo_channel", return_value={}) as redo:
            self.assertIsNone(run._scheduled_redo(at(17, 59)))
            redo.assert_not_called()
            self.assertEqual(run._scheduled_redo(at(18, 0)), "jacob")
        redo.assert_called_once()
        self.assertEqual(redo.call_args.kwargs["since"], dt.date(2026, 11, 30))
        self.assertIn("jacob:2026-11-30", saved["_scheduled_redos_done"])


class Days(unittest.TestCase):
    def test_prev_post_day(self):
        self.assertEqual(ca.prev_post_day(dt.date(2026, 12, 8)), MON)          # Tue -> Mon
        self.assertEqual(ca.prev_post_day(dt.date(2026, 12, 12)), dt.date(2026, 12, 11))  # Sat -> Fri
        self.assertEqual(ca.prev_post_day(MON), dt.date(2026, 12, 4))          # Mon -> Fri


class Message(unittest.TestCase):
    def test_lists_problems_first(self):
        rows = [{"owner": "Tre Mitchell", "channel": "C1", "level": ca.RED, "why": "x"},
                {"owner": "Kash Rai", "channel": "C2", "level": ca.QUIET, "why": "no 1st rounds that day"},
                {"owner": "Rafael Hidalgo", "channel": "C3", "level": ca.OK, "why": "9/10 with photo"}]
        text = ca.message(MON, rows)
        self.assertIn("Mon 12/7", text)
        self.assertIn("Tre Mitchell", text)
        self.assertNotIn("Kash Rai", text)          # Eve 12/11: no breakdown
        self.assertNotIn("Rafael", text)
        self.assertNotIn("All channels", text)

    def test_paused_not_listed(self):
        rows = [{"owner": "Valeria Tristan", "channel": "C1", "level": ca.PAUSED, "why": "since 11/25"},
                {"owner": "Rafael Hidalgo", "channel": "C3", "level": ca.OK, "why": "9/10 with photo"}]
        text = ca.message(MON, rows)
        self.assertNotIn("Valeria", text)           # Eve 12/11: no breakdown
        self.assertIn("All channels updated", text)

    def test_paused_office_comes_back_red(self):
        from unittest import mock
        with mock.patch.object(ca, "_thread_counts", return_value={
                "found": True, "replies": 9, "images": 9, "other": ""}):
            lvl, why = ca.paused_check(MON, None, "2026-11-25")
        self.assertEqual(lvl, ca.RED)
        self.assertIn("reconnect", why)
        with mock.patch.object(ca, "_thread_counts", return_value={
                "found": False, "replies": 0, "images": 0, "other": ""}):
            self.assertEqual(ca.paused_check(MON, None, "2026-11-25"), (ca.PAUSED, "since 11/25"))

    def test_break_ends_by_itself(self):
        for d, inside in ((dt.date(2026, 12, 21), False), (dt.date(2026, 12, 22), True),
                          (dt.date(2027, 1, 10), True), (dt.date(2027, 1, 11), False)):
            self.assertEqual(bool(ca.on_break("nii", d)), inside, d)
        self.assertEqual(ca.on_break("rafael", dt.date(2026, 12, 23)), "")

    def test_all_clear(self):
        rows = [{"owner": "Rafael Hidalgo", "channel": "C3", "level": ca.OK, "why": "9/10 with photo"}]
        self.assertIn("All channels updated", ca.message(MON, rows))


class EveryDay(unittest.TestCase):
    """Eve 12/14: the DM comes every day, weekend and Monday included."""

    def ticks(self, whens):
        from unittest import mock
        from automations.ad_photo_threads import post
        from automations.shared import incident_thread
        state, sent = {}, []
        with mock.patch.object(post, "_load_state", return_value=state), \
                mock.patch.object(post, "_save_state"), \
                mock.patch.object(incident_thread, "is_lucy", return_value=True), \
                mock.patch.object(ca, "run", side_effect=lambda d, again=False: {
                    "text": ca.message(d, [], again)}), \
                mock.patch.object(ca, "send", side_effect=sent.append):
            for w in whens:
                ca.if_due(w)
        return sent

    def test_one_a_day_all_week(self):
        whens = [dt.datetime(2026, 12, d, h, m, tzinfo=collect.CENTRAL)
                 for d in range(12, 19) for h, m in ((7, 30), (8, 0), (8, 30), (16, 30))]
        sent = self.ticks(whens)                 # Sat 12/12 .. Fri 12/18
        self.assertEqual(len(sent), 7)
        self.assertEqual(["checked again" in t for t in sent],
                         [False, True, True, False, False, False, False])
        for t in sent[:3]:
            self.assertIn("Fri 12/11", t)
        self.assertIn("Mon 12/14", sent[3])


class Holidays(unittest.TestCase):
    """12/25/2026: 30 offices RED because nobody writes on Christmas."""

    def test_christmas_and_new_year_are_skipped(self):
        for today, want in ((dt.date(2026, 12, 25), dt.date(2026, 12, 24)),
                            (dt.date(2026, 12, 26), dt.date(2026, 12, 24)),
                            (dt.date(2026, 12, 28), dt.date(2026, 12, 24)),
                            (dt.date(2026, 12, 29), dt.date(2026, 12, 28)),
                            (dt.date(2027, 1, 4), dt.date(2026, 12, 31))):
            self.assertEqual(ca.prev_post_day(today), want)
        self.assertTrue(ca.is_again(dt.date(2026, 12, 26)))
        self.assertFalse(ca.is_again(dt.date(2026, 12, 29)))


class SlowSlack(unittest.TestCase):
    """Salik 12/21: one read timeout went RED though his day was fine."""
    O = {"key": "salik", "owner": "Salik Hammad", "live_channel": "C1"}

    def test_a_timeout_is_read_once_more(self):
        good = {"key": "salik", "level": ca.OK, "why": "33/33 with photo"}
        with mock.patch.object(ca, "_audit_office",
                               side_effect=[TimeoutError("The read operation timed out"), good]):
            self.assertEqual(ca.audit_office(self.O, None, None), good)

    def test_twice_is_red_and_other_errors_are_not_retried(self):
        for err, calls in ((TimeoutError("The read operation timed out"), 2), (ValueError("x"), 1)):
            with mock.patch.object(ca, "_audit_office", side_effect=err) as m:
                self.assertEqual(ca.audit_office(self.O, None, None)["level"],
                                 ca.RED)
                self.assertEqual(m.call_count, calls)


if __name__ == "__main__":
    unittest.main()
