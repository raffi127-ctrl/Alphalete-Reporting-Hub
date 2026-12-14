"""Tests for the stuck-probe restart (readiness.hang_guard + run._probe_hung).

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.day_orchestrator.test_probe_hang

WHAT THESE GUARD (2026-12-14). A readiness probe runs patchright inside the
orchestrator process. That morning on Lucy 2 a probe's browser driver died
mid-call and the call never returned, so the whole batch sat frozen 05:10-07:44
and the Morning Reports PDF went with 4 of 8 pages. Every probe now runs under a
timer; when one is stuck, the launchd run restarts itself (at most
PROBE_HANG_RESTARTS_MAX times a day, then it posts for a person).
"""
from __future__ import annotations

import datetime as dt
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.day_orchestrator import readiness as RD
from automations.day_orchestrator import run as R


class HangGuardTest(unittest.TestCase):
    def tearDown(self):
        RD.on_probe_hang = None

    def test_no_hook_no_timer(self):
        RD.on_probe_hang = None
        before = threading.active_count()
        with RD.hang_guard("tableau:x", seconds=0.01):
            self.assertEqual(threading.active_count(), before)
            time.sleep(0.05)

    def test_fires_when_the_probe_overstays(self):
        fired = threading.Event()
        got = []
        RD.on_probe_hang = lambda sid, secs: (got.append((sid, secs)), fired.set())
        with RD.hang_guard("tableau:tracker_nds", seconds=0.05):
            self.assertTrue(fired.wait(2))
        self.assertEqual(got, [("tableau:tracker_nds", 0.05)])

    def test_quiet_when_the_probe_returns_in_time(self):
        got = []
        RD.on_probe_hang = lambda sid, secs: got.append(sid)
        with RD.hang_guard("tableau:x", seconds=0.3):
            pass
        time.sleep(0.5)
        self.assertEqual(got, [])

    def test_source_ready_runs_the_probe_under_the_guard(self):
        fired = threading.Event()
        got = []
        RD.on_probe_hang = lambda sid, secs: (got.append(sid), fired.set())
        cache = RD.ReadinessCache(mock.Mock(), dry_run=True,
                                  target_date=dt.date(2026, 12, 14), verbose=False)

        def slow_probe(source_id):
            fired.wait(2)
            return RD.Readiness(False, "still loading")

        with mock.patch.object(RD, "PROBE_HANG_S", 0.05), \
                mock.patch.object(cache, "_probe_source", side_effect=slow_probe):
            r = cache.source_ready("tableau:order_log")
        self.assertEqual(got, ["tableau:order_log"])
        self.assertFalse(r.ready)


LAUNCHCTL_RUNNING = """{
\t"Label" = "com.alphalete.day-orchestrator";
\t"LastExitStatus" = 0;
\t"PID" = %d;
\t"Program" = "/bin/bash";
};
"""
LAUNCHCTL_IDLE = """{
\t"Label" = "com.alphalete.day-orchestrator";
\t"LastExitStatus" = 0;
};
"""


class LaunchdOwnsMeTest(unittest.TestCase):
    def _with(self, out):
        done = mock.Mock(stdout=out)
        return mock.patch.object(R.subprocess, "run", return_value=done)

    def test_parent_is_the_job(self):
        with self._with(LAUNCHCTL_RUNNING % os.getppid()):
            self.assertTrue(R._launchd_owns_me())

    def test_some_other_pid(self):
        with self._with(LAUNCHCTL_RUNNING % 999999):
            self.assertFalse(R._launchd_owns_me())

    def test_job_not_running(self):
        with self._with(LAUNCHCTL_IDLE):
            self.assertFalse(R._launchd_owns_me())


class ProbeHungTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.count = mock.patch.object(R, "_HANG_COUNT_PATH",
                                       Path(self.tmp.name) / "probe_hang_restarts.json")
        self.count.start()
        self.popen = mock.patch.object(R.subprocess, "Popen")
        self.popen_mock = self.popen.start()
        self.log = mock.patch.object(R, "_log")
        self.log_mock = self.log.start()

    def tearDown(self):
        self.popen.stop()
        self.log.stop()
        self.count.stop()
        self.tmp.cleanup()

    def _kicks(self):
        return [c for c in self.popen_mock.call_args_list
                if "kickstart -k" in " ".join(c.args[0])]

    def test_hand_run_never_restarts(self):
        with mock.patch.object(R, "_launchd_owns_me", return_value=False):
            R._probe_hung("tableau:order_log", 2700)
        self.assertEqual(self._kicks(), [])
        self.assertIn("Not the launchd run", self.log_mock.call_args.args[0])

    def test_launchd_run_restarts_its_own_job(self):
        with mock.patch.object(R, "_launchd_owns_me", return_value=True):
            R._probe_hung("tableau:order_log", 2700)
        kicks = self._kicks()
        self.assertEqual(len(kicks), 1)
        cmd = " ".join(kicks[0].args[0])
        self.assertIn("gui/%d/%s" % (os.getuid(), R.ORCH_LABEL), cmd)
        self.assertTrue(kicks[0].kwargs.get("start_new_session"))
        self.assertIn("45 min", self.log_mock.call_args.args[0])

    def test_stops_restarting_after_the_daily_cap_and_posts(self):
        with mock.patch.object(R, "_launchd_owns_me", return_value=True), \
                mock.patch("automations.day_orchestrator.notify.post_alert") as alert:
            for _ in range(R.PROBE_HANG_RESTARTS_MAX + 1):
                R._probe_hung("tableau:order_log", 2700)
        self.assertEqual(len(self._kicks()), R.PROBE_HANG_RESTARTS_MAX)
        alert.assert_called_once()
        self.assertTrue(alert.call_args.kwargs.get("needs_human"))

    def test_count_starts_over_on_a_new_day(self):
        self.assertEqual(R._count_hang_restart("2026-12-14"), 1)
        self.assertEqual(R._count_hang_restart("2026-12-14"), 2)
        self.assertEqual(R._count_hang_restart("2026-12-15"), 1)


if __name__ == "__main__":
    unittest.main()
