"""A "closed a run with status FAILED" alert says why, from the run's own log."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.day_orchestrator import hub_publish as hp

BUSY = ("automations.shared.tableau_patchright.OwnervilleBusy: another run on "
        "this machine has held the ownerville session")
TRACE = "\n".join(["starting", "Traceback (most recent call last):",
                   '  File "run.py", line 1, in <module>', BUSY,
                   "rep-knock-breakdown finished exit=1",
                   "x/__init__.py:54: FutureWarning: You are using Python 3.9"])


class FailureReasonTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        p = mock.patch.object(hp, "_why_path",
                              side_effect=lambda rid: self.dir / (".%s-why" % rid))
        p.start()
        self.addCleanup(p.stop)

    def _log(self, name, text, age_s=0):
        f = self.dir / name
        f.write_text(text, encoding="utf-8")
        t = time.time() - age_s
        os.utime(f, (t, t))

    def test_the_error_line_is_the_reason(self):
        self._log("rep-knock-breakdown-2026-12-30-200503.log", TRACE)
        self.assertEqual(hp._failure_reason("rep_knock_breakdown"),
                         BUSY.split("patchright.")[1])

    def test_a_rerun_log_counts_too(self):
        self._log("rerun-2026-12-30-200503-rc_watch.log", "ValueError: no tab")
        self.assertEqual(hp._failure_reason("rc_watch"), "ValueError: no tab")

    def test_the_reports_own_why_wins(self):
        self._log("rc_watch_20261230.log", "ValueError: no tab")
        (self.dir / ".rc_watch-why").write_text("the Start Time column is gone")
        self.assertEqual(hp._failure_reason("rc_watch"),
                         "the Start Time column is gone")

    def test_another_reports_log_never_answers(self):
        self._log("raf_daily_update_day1-2026-12-30-170000.log", "ValueError: x")
        self.assertEqual(hp._failure_reason("raf_daily_update"), "")

    def test_an_old_log_never_answers(self):
        self._log("rc_watch_20261230.log", "ValueError: no tab", age_s=3600)
        self.assertEqual(hp._failure_reason("rc_watch"), "")

    def test_an_earlier_run_in_the_same_log_never_answers(self):
        self._log("rc_watch_20261230.log",
                  "[Wed Dec 30 17:05:05 CST 2026] rc-watch START\n"
                  "ValueError: this morning's\n"
                  "[Wed Dec 30 17:35:05 CST 2026] rc-watch START\nexit=1")
        self.assertEqual(hp._failure_reason("rc_watch"), "")

    def test_no_error_line_means_no_reason(self):
        self._log("rc_watch_20261230.log", "all fine\nexit=1")
        self.assertEqual(hp._failure_reason("rc_watch"), "")


if __name__ == "__main__":
    unittest.main()
