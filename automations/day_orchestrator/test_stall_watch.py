import datetime as dt
import unittest
from unittest import mock

from automations.day_orchestrator import stall_watch as sw


def _ts(s):
    return dt.datetime.fromisoformat(s) if s else None


class OwnervilleStallTests(unittest.TestCase):
    def test_new_holder_starts_the_clock(self):
        seen = {}
        now = dt.datetime(2026, 10, 30, 13, 2)
        self.assertIsNone(sw.ov_stall(now, [39519], seen, namer=str))
        self.assertIn("39519", seen)

    def test_same_holder_90_min_in_selling_hours_alerts(self):
        seen = {"39519": "2026-10-30T13:02:00"}
        now = dt.datetime(2026, 10, 30, 14, 32)
        s = sw.ov_stall(now, [39519], seen, namer=lambda p: "automations.x.run")
        self.assertEqual(s["mins"], 90)
        self.assertEqual(s["job"], "automations.x.run")

    def test_a_job_of_normal_length_is_not_an_alert(self):
        """82 of the 84 alerts at the old 30-minute line (10/30-12/31)."""
        seen = {"39519": "2026-12-30T20:18:00"}
        now = dt.datetime(2026, 12, 30, 20, 48)
        self.assertIsNone(sw.ov_stall(now, [39519], seen, namer=str))

    def test_morning_batch_is_not_an_alert(self):
        seen = {"1": "2026-10-30T05:00:00"}
        now = dt.datetime(2026, 10, 30, 8, 30)
        self.assertIsNone(sw.ov_stall(now, [1], seen, namer=str))

    def test_released_holder_is_forgotten(self):
        seen = {"1": "2026-10-30T12:00:00"}
        now = dt.datetime(2026, 10, 30, 13, 0)
        self.assertIsNone(sw.ov_stall(now, [], seen, namer=str))
        self.assertEqual(seen, {})

    def test_new_pid_restarts_the_clock(self):
        seen = {"1": "2026-10-30T12:00:00"}
        now = dt.datetime(2026, 10, 30, 13, 0)
        self.assertIsNone(sw.ov_stall(now, [2], seen, namer=str))


class QueueStallTests(unittest.TestCase):
    NOW = dt.datetime(2026, 10, 30, 14, 0)

    def _q(self, rows):
        return sw.queue_stall(rows, self.NOW, _ts, lambda a: a != "logtail")

    def test_long_wait_alerts_and_names_what_runs_ahead(self):
        rows = [
            {"Status": "running", "Action": "rerun", "Args": "daily_rep_breakdown", "By": "Eve"},
            {"Status": "queued", "Action": "rerun", "Args": "x", "By": "Megan",
             "Queued At": "2026-10-30T12:20:00"},
        ]
        q = self._q(rows)
        self.assertEqual(q["mins"], 100)
        self.assertEqual(q["running"]["Args"], "daily_rep_breakdown")

    def test_short_wait_is_fine(self):
        rows = [{"Status": "queued", "Action": "rerun", "Args": "x",
                 "Queued At": "2026-10-30T13:30:00"}]
        self.assertIsNone(self._q(rows))

    def test_read_lane_rows_are_ignored(self):
        rows = [{"Status": "queued", "Action": "logtail", "Args": "x",
                 "Queued At": "2026-10-30T10:00:00"}]
        self.assertIsNone(self._q(rows))

    def test_done_rows_are_ignored(self):
        rows = [{"Status": "done", "Action": "rerun", "Args": "x",
                 "Queued At": "2026-10-30T10:00:00"}]
        self.assertIsNone(self._q(rows))


class VerdictTests(unittest.TestCase):
    LIM = sw.limits({
        "daily_rep_breakdown": {"command": ["automations.focus_office_att.daily"],
                                "timeout_minutes": 195},
        "shot_a": {"command": ["automations.tableau_screenshots.run"],
                   "timeout_minutes": 45},
        "shot_b": {"command": ["automations.tableau_screenshots.run"],
                   "timeout_minutes": 120},
        "no_limit": {"command": ["automations.x.run"]},
    })
    NOW = dt.datetime(2026, 10, 30, 13, 32)

    def test_limits_by_module_take_the_longest_and_default_45(self):
        self.assertEqual(self.LIM["automations.tableau_screenshots.run"], 120)
        self.assertEqual(self.LIM["automations.x.run"], 45)
        self.assertEqual(self.LIM["daily_rep_breakdown"], 195)

    def test_inside_its_limit_clears_on_its_own(self):
        v = sw.ov_verdict("automations.focus_office_att.daily", 60, self.NOW, self.LIM)
        self.assertFalse(v["act"])
        self.assertEqual(v["by"], self.NOW + dt.timedelta(minutes=135))

    def test_past_its_limit_needs_someone(self):
        v = sw.ov_verdict("automations.focus_office_att.daily", 200, self.NOW, self.LIM)
        self.assertTrue(v["act"])

    def test_unknown_job_needs_someone(self):
        self.assertTrue(sw.ov_verdict("automations.mystery.run", 5, self.NOW, self.LIM)["act"])

    def test_unknown_age_needs_someone(self):
        self.assertTrue(sw.ov_verdict("automations.x.run", None, self.NOW, self.LIM)["act"])

    def test_queue_behind_a_long_rerun_clears_on_its_own(self):
        q = {"mins": 60, "running": {"Action": "rerun", "Args": "daily_rep_breakdown"}}
        v = sw.queue_verdict(q, self.LIM)
        self.assertFalse(v["act"])
        self.assertEqual(v["job"], "daily_rep_breakdown")

    def test_queue_with_nothing_running_needs_someone(self):
        self.assertTrue(sw.queue_verdict({"mins": 60, "running": None}, self.LIM)["act"])

    def test_queue_past_the_rerun_limit_needs_someone(self):
        q = {"mins": 300, "running": {"Action": "rerun", "Args": "daily_rep_breakdown"}}
        self.assertTrue(sw.queue_verdict(q, self.LIM)["act"])

    def test_messages_say_which_case(self):
        stall = {"job": "automations.x.run", "pid": 1, "mins": 30,
                 "since": dt.datetime(2026, 10, 30, 13, 2)}
        _, body, _ = sw.ov_message("Lucy 3", stall, {"act": True, "limit": 45})
        self.assertIn("Needs someone", body[0])
        _, body, _ = sw.ov_message("Lucy 3", stall, {
            "act": False, "limit": 45, "by": dt.datetime(2026, 10, 30, 13, 47)})
        self.assertIn("Clears on its own", body[0])
        self.assertIn("1:47 PM", body[0])


class OnlyPostsWhenSomeoneMustActTests(unittest.TestCase):
    """check() end to end, with every outside call replaced."""

    def _check(self, age, limit, queue_rows=None):
        from types import SimpleNamespace
        from unittest import mock
        from automations.day_orchestrator import notify, registry
        from automations.shared import incident_thread as inc
        now = dt.datetime(2026, 12, 30, 20, 48)
        state = {"ov_seen": {"77": (now - dt.timedelta(minutes=age)).isoformat()},
                 "chrome_sweep": "2026-12-30", "pictures_try": "2026-12-30"}
        cfg = SimpleNamespace(raw={"reports": {
            "long_job": {"command": ["automations.long.run"],
                         "timeout_minutes": limit}}})
        with mock.patch.object(registry, "load_config", return_value=cfg), \
                mock.patch.object(notify, "_corrections_channel", return_value="C"), \
                mock.patch.object(notify, "_incident_post") as post, \
                mock.patch.object(inc, "open_keys", return_value=[]), \
                mock.patch.object(inc, "resolve_if_open") as close, \
                mock.patch.object(sw, "_load", return_value=state), \
                mock.patch.object(sw, "_save"), \
                mock.patch.object(sw, "free_gb", return_value=200.0), \
                mock.patch.object(sw, "ov_holders", return_value=[77]), \
                mock.patch.object(sw, "_ps", side_effect=lambda pid, field: (
                    "%d:00" % age if field == "etime"
                    else "python -m automations.long.run")):
            n = sw.check("Lucy 3", rows=queue_rows, now=now)
        keys = [c.kwargs.get("key") for c in post.call_args_list]
        closed = [c.args[0] for c in close.call_args_list]
        return n, keys, closed

    def test_long_job_inside_its_limit_says_nothing(self):
        n, keys, closed = self._check(age=100, limit=195)
        self.assertEqual((n, keys), (0, []))
        # ...and it is not reported as free while the job still has it.
        self.assertNotIn(sw.ov_key("Lucy 3"), closed)

    def test_job_past_its_limit_is_posted(self):
        n, keys, _ = self._check(age=100, limit=45)
        self.assertEqual((n, keys), (1, [sw.ov_key("Lucy 3")]))


class EtimeTests(unittest.TestCase):
    def test_shapes(self):
        self.assertEqual(sw.parse_etime("05:30"), 5)
        self.assertEqual(sw.parse_etime("01:05:30"), 65)
        self.assertEqual(sw.parse_etime("2-01:00:00"), 2940)
        self.assertIsNone(sw.parse_etime(""))
        self.assertIsNone(sw.parse_etime("garbage"))


class JobNameTests(unittest.TestCase):
    def test_module_is_read_from_command_line(self):
        m = sw._MODULE_RE.search(
            "/Users/lucy3/recruiting-report/.venv/bin/python3.9 -u -m "
            "automations.focus_office_att.daily --apply")
        self.assertEqual(m.group(1), "automations.focus_office_att.daily")


class PicturesDue(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 18, 14, 0)

    def test_weekly(self):
        self.assertTrue(sw.pictures_due({}, self.NOW, 70))           # never run
        self.assertFalse(sw.pictures_due({"pictures_sweep": "2026-12-12"},
                                         self.NOW, 70))               # 6 days
        self.assertTrue(sw.pictures_due({"pictures_sweep": "2026-12-11"},
                                        self.NOW, 70))                # 7 days

    def test_sooner_when_low_but_once_a_day(self):
        st = {"pictures_sweep": "2026-12-17"}
        self.assertTrue(sw.pictures_due(st, self.NOW, 15))
        st["pictures_try"] = "2026-12-18"
        self.assertFalse(sw.pictures_due(st, self.NOW, 15))

    def test_never_during_the_4am_batch(self):
        self.assertFalse(sw.pictures_due({}, self.NOW.replace(hour=4), 5))
        self.assertFalse(sw.pictures_due({}, self.NOW.replace(hour=3), 5))


class LateTableauRecheckTests(unittest.TestCase):
    def run_at(self, hour, owed, saved):
        from automations.shared import tableau_freshness as tf
        with mock.patch.object(sw, "_load", return_value=dict(saved)), \
                mock.patch.object(sw, "_save", side_effect=saved.update), \
                mock.patch.object(tf, "held_alerts", return_value=owed), \
                mock.patch.object(sw.subprocess, "Popen") as popen:
            sw.tableau_recheck(dt.datetime(2026, 12, 30, hour, 5))
            return popen.call_count

    def test_starts_once_an_hour_from_5_only_while_something_is_late(self):
        saved = {}
        self.assertEqual(self.run_at(4, [{"view": "x"}], saved), 0)
        self.assertEqual(self.run_at(5, [], saved), 0)
        self.assertEqual(self.run_at(5, [{"view": "x"}], saved), 1)
        self.assertEqual(self.run_at(5, [{"view": "x"}], saved), 0)
        self.assertEqual(self.run_at(6, [{"view": "x"}], saved), 1)


if __name__ == "__main__":
    unittest.main()


class DiskTests(unittest.TestCase):
    def test_pace_needs_two_days(self):
        h = {}
        self.assertIsNone(sw.disk_pace(h, dt.date(2026, 12, 11), 39.0))
        self.assertEqual(h, {"2026-12-11": 39.0})

    def test_pace_is_gb_lost_per_day(self):
        h = {"2026-12-01": 60.0}
        self.assertAlmostEqual(sw.disk_pace(h, dt.date(2026, 12, 11), 35.0), 2.5)

    def test_growing_free_space_is_zero_pace(self):
        h = {"2026-12-10": 1.0}
        self.assertEqual(sw.disk_pace(h, dt.date(2026, 12, 11), 39.0), 0.0)

    def test_history_keeps_two_weeks(self):
        h = {"2026-11-%02d" % d: 50.0 for d in range(1, 30)}
        sw.disk_pace(h, dt.date(2026, 12, 11), 30.0)
        self.assertEqual(len(h), sw.DISK_HISTORY_DAYS)
        self.assertIn("2026-12-11", h)

    def test_message_says_how_long_and_how_to_look(self):
        title, body, details = sw.disk_message("Lucy 4", 12.4, 2.5)
        self.assertIn("12 GB left", title)
        self.assertIn("about 4 days away", body[0])
        self.assertIn('lucy disk_report --machine "Lucy 4"', body[1])
        self.assertIn("25 GB", details[0])

    def test_message_without_a_pace_still_reads(self):
        _, body, _ = sw.disk_message("Lucy 2", 18.0, None)
        self.assertNotIn("day", body[0].split("12/11")[1])

    def test_thresholds_leave_a_gap(self):
        self.assertLess(sw.DISK_LOW_GB, sw.DISK_CLEAR_GB)
        self.assertEqual(sw.disk_key("Lucy 4"),
                         "standalone-lucy_stall_disk_lucy_4")
