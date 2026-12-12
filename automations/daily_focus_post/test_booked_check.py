"""booked_check + the morning re-check, on the real case that asked for them:
Fri 12/4 7:14 PM said AI 21 2nd rounds for Mon 12/7 (8:30-10:00); Raf's
Saturday screenshot said 15 with 10 in the afternoon."""
import datetime as dt
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from automations.daily_focus_post import booked_check as BC
from automations.daily_focus_post import roster
from automations.daily_focus_post import run as R

MON = dt.date(2026, 12, 7)
FRI_7PM = {"8:30 AM": 4, "9:00 AM": 6, "9:30 AM": 6, "10:00 AM": 5}
SAT = {"9:00 AM": 5, "12:30 PM": 1, "1:00 PM": 1, "1:30 PM": 2,
       "2:00 PM": 3, "2:30 PM": 2, "3:30 PM": 1}
GRID = R._grid(roster.RAF)


class AsOf(unittest.TestCase):
    def test_reads_like_a_clock(self):
        self.assertEqual(BC.as_of(dt.datetime(2026, 12, 4, 19, 14)), "Fri 7:14 PM")
        self.assertEqual(BC.as_of(dt.datetime(2026, 12, 7, 0, 5)), "Mon 12:05 AM")


class Changes(unittest.TestCase):
    def test_the_saturday_rebook_is_caught(self):
        chg = BC.changes({"24065": {"label": "AI", "second": FRI_7PM, "first": {}}},
                         {"24065": {"label": "AI", "second": SAT, "first": {}}})
        self.assertEqual(len(chg), 1)
        self.assertEqual((chg[0]["was"], chg[0]["now"]), (21, 15))
        self.assertIn(("9:00 AM", 6, 5), chg[0]["moved"])
        self.assertIn(("2:00 PM", 0, 3), chg[0]["moved"])

    def test_same_total_different_times_still_counts(self):
        chg = BC.changes({"1": {"label": "Main", "second": {"8:30 AM": 2}}},
                         {"1": {"label": "Main", "second": {"2:00 PM": 2}}})
        self.assertEqual(len(chg), 1)

    def test_unchanged_is_quiet(self):
        d = {"1": {"label": "Main", "first": {"9:00 AM": 2}, "second": {}}}
        self.assertEqual(BC.changes(d, d), [])

    def test_spelling_and_zeros_do_not_count_as_change(self):
        self.assertEqual(BC.changes(
            {"1": {"label": "M", "second": {"9:00 AM": 2, "10:00 AM": 0}}},
            {"1": {"label": "M", "second": {"09:00 am": 2}}}), [])

    def test_a_funnel_the_morning_could_not_read_is_not_a_drop(self):
        self.assertEqual(BC.changes({"1": {"label": "M", "second": {"9:00 AM": 3}}},
                                    {}), [])


class ChristmasWeek(unittest.TestCase):
    """Raf's holiday schedule (2026-12-05)."""
    EVE = dt.date(2026, 12, 24)

    def _text(self, day, slots):
        return R._issues_text(roster.RAF, day, {"11280": {"second": slots}})

    def test_christmas_eve_uses_its_own_slots(self):
        self.assertEqual(self._text(self.EVE, {"11:00 AM": 8, "3:30 PM": 8}), "")
        out = self._text(self.EVE, {"9:00 AM": 1, "11:30 AM": 9})
        self.assertIn("9:00 AM", out)
        self.assertIn("slot holds 8", out)

    def test_other_thursdays_keep_the_normal_grid(self):
        self.assertIn("11:00 AM",
                      self._text(dt.date(2026, 12, 31), {"11:00 AM": 1}))

    def _booked(self, today, state, dry_run=False):
        def save(s):
            state.clear()
            state.update(s)
        with mock.patch.object(R, "_load_state", lambda: dict(state)), \
                mock.patch.object(R, "_save_state", save), \
                mock.patch.object(R.schedule, "read",
                                  side_effect=AssertionError("read")), \
                mock.patch.object(R, "_booked_thread",
                                  side_effect=AssertionError("thread")):
            return R.booked_office(roster.RAF, today, dry_run=dry_run)

    def test_nothing_is_posted_for_christmas_day_and_no_retry(self):
        state = {}
        self.assertEqual(self._booked(self.EVE, state), {"skipped": "day_off"})
        self.assertEqual({k for k in R._booked_keys(roster.RAF)
                          if state.get(k) != "2026-12-24"}, set())

    def test_dry_run_on_christmas_eve_records_nothing(self):
        state = {}
        self._booked(self.EVE, state, dry_run=True)
        self.assertEqual(state, {})

    def test_the_day_before_and_after_still_post(self):
        for d in (dt.date(2026, 12, 23), dt.date(2026, 12, 25)):
            with self.assertRaises(AssertionError):
                self._booked(d, {})


class ScheduleIssues(unittest.TestCase):
    def test_raf_grid_totals_match_his_picture(self):
        """Bottom row of Raf's 12/4 picture: 20 / 43 / 65 / 65 / 65 / 17."""
        tot = {wd: sum(c for c in s.values() if c) for wd, s in GRID.items()}
        self.assertEqual(tot, {0: 20, 1: 43, 2: 65, 3: 65, 4: 65, 5: 17})

    def test_monday_afternoon_is_flagged(self):
        iss = BC.schedule_issues(MON, [{"label": "AI", "second": SAT}], GRID)
        no_slot = [i["time"] for i in iss if i["kind"] == "no_slot"]
        self.assertEqual(no_slot, ["12:30 PM", "1:00 PM", "1:30 PM", "2:00 PM",
                                   "2:30 PM", "3:30 PM"])
        # 9:00 on Monday is "Unlimited"
        self.assertNotIn("9:00 AM", [i["time"] for i in iss])

    def test_over_capacity_counts_the_funnels_together(self):
        iss = BC.schedule_issues(MON, [
            {"label": "Main", "second": {"8:30 AM": 2}},
            {"label": "AI", "second": {"8:30 AM": 4}},
            {"label": "LinkedIn", "second": {"8:30 AM": 8}}], GRID)
        self.assertEqual(len(iss), 1)
        self.assertEqual((iss[0]["kind"], iss[0]["n"], iss[0]["cap"]),
                         ("over", 14, 8))
        txt = BC.format_issues(MON, iss)
        self.assertIn("8:30 AM", txt)
        self.assertIn("Main 2, AI 4, LinkedIn 8", txt)

    def test_nothing_before_the_grid_starts(self):
        self.assertEqual(BC.schedule_issues(
            dt.date(2026, 12, 4), [{"label": "AI", "second": SAT}], GRID,
            dt.date(2026, 12, 7)), [])

    def test_wednesday_afternoon_is_fine(self):
        wed = dt.date(2026, 12, 9)
        self.assertEqual(BC.schedule_issues(
            wed, [{"label": "AI", "second": {"2:00 PM": 6}}], GRID), [])


class Caption(unittest.TestCase):
    def test_as_of_and_issues_ride_the_caption(self):
        cap = R._booked_caption(MON, [{"label": "AI", "first": [],
                                       "second": [("9:00 AM", 5)]}],
                                "Fri 7:14 PM", ":warning: x")
        self.assertIn("(as of Fri 7:14 PM)", cap)
        self.assertTrue(cap.endswith(":warning: x"))

    def test_old_caption_unchanged_without_them(self):
        cap = R._booked_caption(MON, [{"label": "AI", "first": [],
                                       "second": [("9:00 AM", 5)]}])
        self.assertNotIn("as of", cap)


class AlertTags(unittest.TestCase):
    def test_a_clean_7pm_post_tags_nobody(self):
        self.assertEqual(R._tag_alert(roster.RAF, ""), "")

    def test_a_7pm_warning_tags_both(self):
        self.assertEqual(R._tag_alert(roster.RAF, "w"),
                         "w\n\n<@U045Z8N0ZQC> <@U07LPLU7BBP>")


class Recheck(unittest.TestCase):
    """The morning tick, with AppStream and Slack mocked."""
    def setUp(self):
        self.state = {
            R._snap_key(roster.RAF, MON): {
                "posted_at": "Fri 7:14 PM",
                "funnels": {"24065": {"label": "AI", "first": {"9:45 AM": 1},
                                      "second": FRI_7PM,
                                      "channel": "C0AUAS88FGW",
                                      "thread_ts": "DU.1"}}}}
        p = [mock.patch.object(R, "_load_state", lambda: dict(self.state)),
             mock.patch.object(R, "_save_state", self._save),
             mock.patch.object(R, "_booked_png", return_value="x.png")]
        for x in p:
            x.start()
            self.addCleanup(x.stop)
        # Saturday noon, looking at Monday's interviews
        self.now = dt.datetime(2026, 12, 5, 12, 10, tzinfo=ZoneInfo("America/Chicago"))

    def _save(self, st):
        self.state.clear()
        self.state.update(st)

    def _run(self, after, mode="live", now=None):
        office = roster.RAF.__class__(**{**roster.RAF.__dict__,
                                         "booked_recheck": mode})
        with mock.patch.object(R.schedule, "read", return_value=after) as rd, \
                mock.patch.object(R.smp, "post_reply_with_image") as img:
            out = R.recheck_office(office, dry_run=False, now=now or self.now)
        return out, img, rd

    def test_moved_posts_once_in_the_fridays_thread(self):
        out, img, rd = self._run({"24065": {"first": {"9:45 AM": 1}, "second": SAT}})
        self.assertEqual(rd.call_args.args[0], MON)   # Monday, not Saturday
        img.assert_called_once()
        kw = img.call_args.kwargs
        self.assertEqual(kw["thread_ts"], "DU.1")
        self.assertFalse(kw["dry_run"])
        self.assertIn("21 → 15", kw["comment"])
        self.assertIn("Mon 12/7", kw["comment"])
        self.assertIn("outside the Monday schedule", kw["comment"])
        # Raf 12/12: "yes, please tag both!"
        self.assertTrue(kw["comment"].endswith(
            "<@U045Z8N0ZQC> <@U07LPLU7BBP>"))
        # a second tick the same day does nothing
        out2, img2, _ = self._run({"24065": {"first": {"9:45 AM": 1}, "second": SAT}})
        img2.assert_not_called()
        self.assertEqual(out2, {"skipped": "already_checked"})

    def test_sunday_does_not_repeat_saturday(self):
        self._run({"24065": {"first": {"9:45 AM": 1}, "second": SAT}})
        sun = dt.datetime(2026, 12, 6, 12, 5, tzinfo=ZoneInfo("America/Chicago"))
        _o, img, _ = self._run({"24065": {"first": {"9:45 AM": 1}, "second": SAT}},
                               now=sun)
        img.assert_not_called()

    def test_sunday_change_is_against_saturday(self):
        self._run({"24065": {"first": {"9:45 AM": 1}, "second": SAT}})
        sun = dt.datetime(2026, 12, 6, 12, 5, tzinfo=ZoneInfo("America/Chicago"))
        _o, img, _ = self._run({"24065": {"first": {"9:45 AM": 1},
                                          "second": {"9:00 AM": 5}}}, now=sun)
        com = img.call_args.kwargs["comment"]
        self.assertIn("15 → 5", com)
        self.assertIn("Sat 12:10 PM", com)

    def _el_paso(self):
        """Friday's El Paso post went TOP LEVEL in Al's channel: no thread ts."""
        self.state[R._snap_key(roster.RAF, MON)]["funnels"] = {
            "23965": {"label": "El Paso", "first": {}, "second": {"9:00 AM": 2},
                      "channel": "C0CFLK9MK4H", "thread_ts": ""}}
        return {"23965": {"first": {}, "second": {"9:00 AM": 4}}}

    def test_a_top_level_post_is_answered_in_its_own_thread(self):
        after = self._el_paso()
        with mock.patch.object(R, "_find_booked_post", return_value="EP.9") as f:
            _o, img, _ = self._run(after)
        f.assert_called_once_with("C0CFLK9MK4H", MON)
        kw = img.call_args.kwargs
        self.assertEqual(kw["thread_ts"], "EP.9")
        self.assertNotIn("<@", kw["comment"])   # Al's channel: no tags
        self.assertFalse(kw["top_level"])

    def test_never_loose_in_the_channel_dm_raf_and_eve_instead(self):
        after = self._el_paso()
        with mock.patch.object(R, "_find_booked_post", return_value=""), \
                mock.patch.object(R, "_dm_lost_update") as dm:
            _o, img, _ = self._run(after)
        img.assert_not_called()
        dm.assert_called_once()
        self.assertEqual(dm.call_args.args[1:3], ("C0CFLK9MK4H", MON))
        self.assertIn("2 → 4", dm.call_args.args[3])

    def test_the_dm_is_one_group_dm_to_raf_and_eve(self):
        cl = mock.Mock()
        cl.conversations_open.return_value = {"channel": {"id": "G1"}}
        with mock.patch.object(R.smp, "_client", return_value=cl), \
                mock.patch("automations.icd_alerts.post.assert_posting_as_lucy"):
            self.assertTrue(R._dm_lost_update(roster.RAF, "C9", MON, "body"))
        cl.conversations_open.assert_called_once_with(
            users="U045Z8N0ZQC,U088E2KJEV8")
        self.assertIn("body", cl.chat_postMessage.call_args.kwargs["text"])

    def test_find_booked_post_matches_lucys_top_level_post(self):
        msgs = {"messages": [
            {"ts": "3", "thread_ts": "1",
             "text": "*Interviews booked for Mon 12/7* — reply"},
            {"ts": "2", "text": "*Interviews booked for Tue 12/8* — x"},
            {"ts": "1", "text": "*Interviews booked for Mon 12/7* (as of Fri "
                                "7:14 PM) — 1st/2nd: El Paso 3/2"}]}
        cl = mock.Mock()
        cl.conversations_history.return_value = msgs
        with mock.patch.object(R.smp, "_client", return_value=cl):
            self.assertEqual(R._find_booked_post("C1", MON), "1")
            self.assertEqual(R._find_booked_post("C1", dt.date(2026, 12, 9)), "")

    def test_unchanged_weekend_is_quiet(self):
        out, img, _ = self._run({"24065": {"first": {"9:45 AM": 1}, "second": FRI_7PM}})
        img.assert_not_called()
        self.assertEqual(out["posted"], [])

    def test_dry_mode_never_posts_even_live(self):
        out, img, _ = self._run({"24065": {"first": {}, "second": SAT}}, mode="dry")
        self.assertTrue(img.call_args.kwargs["dry_run"])

    def test_off_does_nothing(self):
        out, img, _ = self._run({}, mode="off")
        self.assertEqual(out, {"skipped": "off"})

    def test_due_window(self):
        o = roster.RAF.__class__(**{**roster.RAF.__dict__, "booked_recheck": "dry"})
        tz = ZoneInfo("America/Chicago")
        sat, sun, mon = 5, 6, 7
        self.assertTrue(R.recheck_due(o, dt.datetime(2026, 12, sat, 12, 0, tzinfo=tz)))
        self.assertTrue(R.recheck_due(o, dt.datetime(2026, 12, sun, 14, 0, tzinfo=tz)))
        self.assertFalse(R.recheck_due(o, dt.datetime(2026, 12, sat, 11, 59, tzinfo=tz)))
        self.assertFalse(R.recheck_due(o, dt.datetime(2026, 12, sun, 14, 1, tzinfo=tz)))
        # weekdays never: Mon-Thu the 7 PM post already has the bookings
        self.assertFalse(R.recheck_due(o, dt.datetime(2026, 12, mon, 12, 30, tzinfo=tz)))


if __name__ == "__main__":
    unittest.main()
