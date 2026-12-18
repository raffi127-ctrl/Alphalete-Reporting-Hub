"""Every office on its own clock and its own channels (Eve 2026-09-23).

    python -m unittest automations.ad_photo_threads.test_offices
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from automations.ad_photo_threads import config, run

_REAL_SCHEDULED_MERGES = run._scheduled_merges


def _office(key, tz, live=True):
    return {"key": key, "owner": key.title(), "tz": tz, "live": live,
            "sheet_id": f"sheet-{key}", "source_channel": f"SRC-{key}",
            "live_channel": f"LIVE-{key}", "paused_before": "", "sources": []}


class OfficesTest(unittest.TestCase):
    def setUp(self):
        # nightly() also runs the scheduled merges -- never against real Slack here.
        m = mock.patch.object(run, "_scheduled_merges", lambda: None)
        m.start(); self.addCleanup(m.stop)
        self._saved = (config.SHEET_ID, config.SOURCE_CHANNEL_ID,
                       config.LIVE_CHANNEL_ID, config.NIGHTLY_PAUSED_BEFORE,
                       config.SOURCES)

    def tearDown(self):
        (config.SHEET_ID, config.SOURCE_CHANNEL_ID, config.LIVE_CHANNEL_ID,
         config.NIGHTLY_PAUSED_BEFORE, config.SOURCES) = self._saved

    def test_rafael_entry_is_the_old_globals(self):
        raf = config.office("rafael")
        self.assertEqual(raf["live_channel"], "C0C3LCLKZTN")
        self.assertEqual(raf["source_channel"], "C0AUAS88FGW")
        self.assertIs(raf["sources"], config.SOURCES)

    def test_every_office_has_its_own_channels(self):
        # Appearance-only offices (Camila 12/4) have no photos channel at all.
        offices = [o for o in config.OFFICES if not o.get("appearance_only")]
        live = [o["live_channel"] for o in offices]
        self.assertEqual(len(live), len(set(live)))
        for o in offices:
            self.assertNotEqual(o["live_channel"], o["source_channel"], o["key"])

    def test_use_points_the_globals_at_the_office(self):
        config.use(config.office("carlos"))
        self.assertEqual(config.LIVE_CHANNEL_ID, "C0C3XGN541G")
        self.assertEqual(config.SOURCE_CHANNEL_ID, "C09L1S3MQ1E")
        self.assertEqual(config.SOURCES[0]["tab"], "Carlos Hidalgo")

    def test_eastern_offices_are_not_on_central(self):
        # Salik moved to Houston in October (Maddie 10/21) -> Central now.
        for key, zone in [("salik", "America/Chicago"), ("samuel", "America/New_York"),
                          ("aya", "America/Indiana/Indianapolis")]:
            self.assertEqual(config.office_zone(config.office(key)), zone, key)

    def test_raf_funnels_each_in_their_own_channel(self):
        f1, f2, f3 = (config.office(k) for k in ("rafael", "rafael_f2", "rafael_f3"))
        self.assertEqual([s["office_id"] for s in f1["sources"]], ["11280"])
        self.assertEqual([s["office_id"] for s in f2["sources"]], ["23965"])
        self.assertEqual([s["office_id"] for s in f3["sources"]], ["24065"])
        self.assertEqual(f2["live_channel"], "C0C4VMBEU7P")
        self.assertEqual(f3["live_channel"], "C0C4UJHR2CB")
        self.assertEqual(f2["source_channel"], f1["source_channel"])
        # Eve 12/8: the 3rd funnel's 1st rounds moved to their own room 10/26;
        # Raf's room is still read for the days before.
        self.assertEqual(f3["source_channel"], ["C0CBEDBFXM2", f1["source_channel"]])

    def test_raf_funnel_thread_wordings_dont_cross(self):
        irving = "🦏 Alphalete (Irving) - September 18th- 1st Rounds 🦏"
        second = "📱 2nd funnel IMessage Test - September 18th - 1st rounds 📱"
        third = ":sparkles:*3rd funnel  - September 25 - 1st rounds*:sparkles:"
        rx = {k: config.office(k)["sources"][0]["thread_re"]
              for k in ("rafael", "rafael_f2", "rafael_f3")}
        for key, mine in (("rafael", irving), ("rafael_f2", second), ("rafael_f3", third)):
            for text in (irving, second, third):
                self.assertEqual(bool(rx[key].search(text)), text == mine, (key, text))

    def test_carlos_thread_wording(self):
        rx = config.office("carlos")["sources"][0]["thread_re"]
        self.assertTrue(rx.search(":wolf:*ALPHALETE MARKETING - 1st ROUNDS - SEPTEMBER 23rd*:wolf:"))
        self.assertFalse(rx.search(":wolf:*EOD: 09/22- Interviewer's Daily Report - Alphalete*:wolf:"))

    def _tick(self, offices, now_utc):
        ran = []

        class _Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return now_utc.astimezone(tz)

        with mock.patch.object(config, "OFFICES", offices), \
                mock.patch.object(run.dt, "datetime", _Clock), \
                mock.patch("automations.ad_photo_threads.post.day_done",
                           side_effect=lambda ch, day: ran.append((ch, day)) or True):
            run.nightly()
        return ran

    def test_each_office_waits_for_its_own_430(self):
        # Wed 9/23 4:45 PM Central = 5:45 PM Eastern = 2:45 PM Pacific.
        now = dt.datetime(2026, 9, 23, 16, 45, tzinfo=ZoneInfo("America/Chicago"))
        ran = self._tick([_office("east", "America/New_York"),
                          _office("central", "America/Chicago"),
                          _office("west", "America/Los_Angeles")], now)
        self.assertEqual([ch for ch, _ in ran], ["LIVE-east", "LIVE-central"])
        self.assertEqual(ran[0][1], dt.date(2026, 9, 23))

    def test_offices_not_live_are_skipped(self):
        now = dt.datetime(2026, 9, 23, 18, 0, tzinfo=ZoneInfo("America/Chicago"))
        ran = self._tick([_office("on", "America/Chicago"),
                          _office("off", "America/Chicago", live=False)], now)
        self.assertEqual([ch for ch, _ in ran], ["LIVE-on"])

    def test_scheduled_merge_runs_once_on_or_after_its_date(self):
        import tempfile
        from pathlib import Path
        from automations.ad_photo_threads import post
        calls = []
        with tempfile.TemporaryDirectory() as tmp,                 mock.patch.object(post, "STATE_PATH", Path(tmp) / "s.json"),                 mock.patch.object(config, "SCHEDULED_MERGES", {"carlos": "2026-09-25"}),                 mock.patch.object(post, "merge_dups", side_effect=lambda ch, d: calls.append((ch, d)) or {}),                 mock.patch("automations.ad_photo_threads.collect.central_today",
                           side_effect=[dt.date(2026, 9, 24), dt.date(2026, 9, 25), dt.date(2026, 9, 25)]):
            fn = _REAL_SCHEDULED_MERGES
            fn()          # 9/24: too early
            fn()          # 9/25: runs
            fn()          # 9/25 again: already done
        self.assertEqual(calls, [("C0C3XGN541G", dt.date(2026, 9, 25))])

    def test_one_office_failing_does_not_stop_the_next(self):
        now = dt.datetime(2026, 9, 23, 18, 0, tzinfo=ZoneInfo("America/Chicago"))
        seen = []

        def done(ch, day):
            seen.append(ch)
            if ch == "LIVE-a":
                raise RuntimeError("boom")
            return True

        class _Clock(dt.datetime):
            @classmethod
            def now(cls, tz=None):
                return now.astimezone(tz)

        with mock.patch.object(config, "OFFICES", [_office("a", "America/Chicago"),
                                                   _office("b", "America/Chicago")]), \
                mock.patch.object(run.dt, "datetime", _Clock), \
                mock.patch("automations.ad_photo_threads.post.day_done", side_effect=done),                 mock.patch.object(run, "_alert") as alert:
            rc = run.nightly()
        self.assertEqual(seen, ["LIVE-a", "LIVE-b"])
        self.assertEqual(rc, 1)
        # Carlos 10/29: a crash is said in #claudecorrections, not only logged.
        self.assertEqual(alert.call_count, 1)
        self.assertEqual(alert.call_args[0][0]["key"], "a")
        self.assertIn("boom", alert.call_args[1]["crash"])

    def test_alert_from_a_machine_that_is_not_lucy_only_prints(self):
        with mock.patch("automations.shared.incident_thread.is_lucy", return_value=False),                 mock.patch("automations.shared.incident_thread.open_or_followup") as op:
            run._alert(_office("a", "America/Chicago"), dt.date(2026, 10, 29),
                       failed=[("Midlothian", "Timeout")], no_thread=["Grapevine"])
        op.assert_not_called()

    def test_alert_names_each_missing_ad_and_the_rerun(self):
        with mock.patch("automations.shared.incident_thread.is_lucy", return_value=True),                 mock.patch("automations.shared.incident_thread.open_or_followup") as op:
            run._alert(_office("carlos", "America/Chicago"), dt.date(2026, 10, 29),
                       failed=[("Midlothian", "Timeout")], no_thread=["Grapevine"])
        body = "\n".join(op.call_args[1]["body"])
        self.assertIn("Midlothian", body)
        self.assertIn("Grapevine", body)
        self.assertIn("--office carlos --date 2026-10-29", body)
        self.assertEqual(op.call_args[1]["key"], "ad_photo_threads:carlos")



class JacobThreadTitle(unittest.TestCase):
    """Maddie 11/24: from 11/23 Jacob's 1st rounds come in a thread titled
    "*1st Round Thread 11/23*"; Lucy's scorecard posts must still not match."""

    def test_new_and_old_titles_match_scorecards_dont(self):
        rx = next(o for o in config.OFFICES if o["key"] == "jacob")["sources"][0]["thread_re"]
        self.assertTrue(rx.search("*1st Round Thread 11/23*"))
        self.assertTrue(rx.search(":star:*ROCKSTARWORLD INCORPORATED - 1st Rounds - 11/20*:star:"))
        self.assertFalse(rx.search(":clipboard: *1st Round Scorecards - Jacob Dover's office - Mon 11/16*"))
        self.assertFalse(rx.search("*1st Round Interviews*"))


class RashadThreadTitle(unittest.TestCase):
    """Maddie 12/7: from 10/27 Rashad's 1st rounds come in "FIRST ROUND
    THREAD: 10/27"; the EOD recap and Lucy's scorecards must still not match."""

    def test_new_and_old_titles_match_recaps_dont(self):
        rx = next(o for o in config.OFFICES if o["key"] == "rashad")["sources"][0]["thread_re"]
        self.assertTrue(rx.search("FIRST ROUND THREAD: 12/04"))
        self.assertTrue(rx.search("ELEVATE SPECIALIZED ACQUISITIONS- 1st ROUNDS -OCTOBER 20"))
        self.assertTrue(rx.search(":sparkles: *Elevate- 1st rounds - December 17th* :sparkles:"))
        self.assertFalse(rx.search(":sparkles: *EOD-ELEVATE 1st ROUNDS* :sparkles:"))
        self.assertFalse(rx.search("EOD-ELEVATE SPECIALIZED ACQUISITIONS 1st ROUNDS"))
        self.assertFalse(rx.search("EOD - 12/04 - INTERVIEWERS DAILY REPORT"))
        self.assertFalse(rx.search(":clipboard: *1st Round Scorecards - Rashad Reed's office*"))


if __name__ == "__main__":
    unittest.main()
