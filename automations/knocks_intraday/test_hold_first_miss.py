"""A board missed because OwnerVille was slow gets one more pass before the red.

Run:  PYTHONPATH=. python -m unittest automations.knocks_intraday.test_hold_first_miss

No browser, no Slack, no real state: build/post are stubbed, files are temp.
"""
from __future__ import annotations

import datetime as dt
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from zoneinfo import ZoneInfo

from automations.knocks_intraday import run as R, schedule as S

EOD = S.SLOTS_BY_KEY["eod"]
NY = ZoneInfo("America/New_York")
DAY = dt.date(2026, 12, 29)                       # a Tuesday
OFFICE = SimpleNamespace(key="joseph", timezone="America/New_York")
SLOW = RuntimeError("ownerville Office-Access offices table never finished "
                    "loading after 3 attempts")
KEY = "joseph:eod:2026-12-29"


def at(h, m=0):
    return dt.datetime(2026, 12, 29, h, m, tzinfo=NY)


def rec(**over):
    r = {"key": "joseph", "office": "Joseph", "day": DAY, "png": None,
         "rows": [], "error": SLOW}
    r.update(over)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = []
        for p in (mock.patch.object(R, "_ran_path",
                                    lambda: Path(tmp.name) / "ran.json"),
                  mock.patch.object(S, "office_zone", lambda o: NY),
                  mock.patch.object(S, "slots_for", lambda o: S.SLOTS),
                  mock.patch.object(R.roster, "everyone", lambda: [OFFICE])):
            p.start()
            self.addCleanup(p.stop)

    def hold(self, now, *recs):
        return R.may_hold(EOD, [(OFFICE, DAY)], list(recs) or [rec()],
                          now=now, logfn=self.log.append)


class HoldTest(Base):
    def test_first_miss_waits_second_goes_red(self):
        self.assertTrue(self.hold(at(21, 8)))
        self.assertTrue(any("eod HELD:" in l for l in self.log))
        self.assertFalse(self.hold(at(21, 20)))
        self.assertFalse(self.hold(at(21, 30)))

    def test_no_time_for_another_pass_goes_red(self):
        self.assertFalse(self.hold(at(21, 55)))

    def test_other_failures_go_red_at_once(self):
        for err in (RuntimeError("name not found in ownerville"), None):
            # error None + a drawn board = the Slack post failed
            r = rec(error=err, png=Path("x.png"), rows=[{}])
            self.assertFalse(self.hold(at(21, 8), r), err)

    def test_one_real_failure_is_not_hidden_by_a_slow_one(self):
        other = rec(error=RuntimeError("no ov access (impersonate denied)"))
        self.assertFalse(self.hold(at(21, 8), rec(), other))

    def test_a_wait_that_cannot_be_recorded_is_not_taken(self):
        with mock.patch.object(R, "save_holds", lambda h: False):
            self.assertFalse(self.hold(at(21, 8)))


class OverdueTest(Base):
    def over(self, now, markers=()):
        return R.overdue_holds(now, set(markers), logfn=self.log.append)

    def test_still_has_a_pass_coming(self):
        self.hold(at(21, 8))
        self.assertEqual(self.over(at(21, 30)), 0)
        self.assertEqual(R.load_holds(), {KEY: "waiting"})

    def test_window_shut_without_a_retry_goes_red_once(self):
        self.hold(at(21, 8))
        self.assertEqual(self.over(at(22, 5)), 1)
        self.assertIn("[knocks] eod: posted=0 skipped=0 failed=1", self.log)
        self.assertEqual(self.over(at(22, 10)), 0)

    def test_overnight_outage_still_goes_red(self):
        self.hold(at(21, 8))
        self.assertEqual(self.over(at(9) + dt.timedelta(days=2)), 1)

    def test_landed_is_forgotten(self):
        self.hold(at(21, 8))
        self.assertEqual(self.over(at(22, 5), [KEY]), 0)
        self.assertEqual(R.load_holds(), {})


class RunSlotTest(Base):
    def go(self, **kw):
        with mock.patch.object(R, "build", lambda *a, **k: [rec()]), \
             mock.patch.object(R, "post", lambda *a, **k: 1), \
             mock.patch.object(R, "record_delivery", lambda *a, **k: None), \
             mock.patch.object(R, "may_hold", lambda *a, **k: True):
            return R.run_slot(EOD, [(OFFICE, DAY)], logfn=self.log.append, **kw)

    def test_only_a_live_tick_waits(self):
        self.assertEqual(self.go(dry_run=False, hold=True), 0)
        self.assertEqual(self.go(dry_run=False), 1)            # hand re-run
        self.assertEqual(self.go(dry_run=True, hold=True), 1)


@unittest.skipIf(os.name == "nt", "bash wrapper")
class WrapperTest(unittest.TestCase):
    """deploy/knocks_intraday.sh, run for real in a throwaway folder with a
    stand-in python that prints what run.py would."""

    def publish(self, out, rc):
        repo = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            (d / "deploy").mkdir()
            (d / ".venv/bin").mkdir(parents=True)
            src = (repo / "deploy/knocks_intraday.sh").read_text()
            # a live pass elsewhere on this Mac must not skip the test
            guard = 'if pgrep -f "automations.knocks_intraday.run" > /dev/null 2>&1; then'
            self.assertIn(guard, src)
            src = src.replace(guard, "if false; then")
            (d / "deploy/knocks_intraday.sh").write_text(src)
            (d / "deploy/knocks_day_off.sh").write_text("exit 1\n")
            py = d / ".venv/bin/python"
            py.write_text('#!/bin/bash\nif [ "$1" = "-c" ]; then '
                          'echo "$2" > published; exit 0; fi\n'
                          "cat <<'X'\n%s\nX\nexit %d\n" % (out, rc))
            py.chmod(0o755)
            subprocess.run(["bash", "deploy/knocks_intraday.sh", "--tick",
                            "--send"], cwd=d, timeout=30)
            p = d / "published"
            if not p.exists():
                return None
            return "success" if "'success' if 0 == 0" in p.read_text() else "failed"

    def test_what_gets_published(self):
        miss = "[knocks] eod: posted=3 skipped=0 failed=2"
        self.assertEqual(self.publish(miss, 1), "failed")
        self.assertIsNone(self.publish(
            miss + "\n[knocks] eod HELD: OwnerVille was slow for joseph", 0))
        self.assertEqual(self.publish(
            "[knocks] eod: posted=2 skipped=0 failed=0", 0), "success")
        # held, but something else failed too: still red
        self.assertEqual(self.publish(
            miss + "\n[knocks] eod HELD: x\n"
            "[knocks] h20: posted=0 skipped=0 failed=1", 1), "failed")


if __name__ == "__main__":
    unittest.main()
