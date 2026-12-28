"""Pictures taken in the background while the data downloads (Megan 2026-12-27)."""
from __future__ import annotations

import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.office_metrics import metrics_shot as MS


@unittest.skipIf(sys.platform == "win32", "no background run on Windows")
class Prewarm(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        p = mock.patch.object(MS, "_cache_dir", return_value=self.dir)
        p.start()
        self.addCleanup(p.stop)

    def _png(self, owner):
        (self.dir / f"{MS._slug(owner)}.png").write_bytes(b"x")

    def test_on_for_real_posts(self):
        self.assertTrue(MS.PREWARM_LIVE)   # Megan, 2026-12-27

    def test_nothing_running_returns_at_once(self):
        t = time.monotonic()
        self.assertIsNone(MS.wait_for_prewarm("Ann A", wait_s=30))
        self.assertLess(time.monotonic() - t, 2)

    def test_waits_for_its_own_picture_not_for_everyones(self):
        with MS._capture_lock() as mine:
            self.assertTrue(mine)
            threading.Timer(0.3, self._png, ["Ann A"]).start()
            got = MS.wait_for_prewarm("Ann A", wait_s=30, poll_s=0.05)
        self.assertEqual(got, self.dir / "ann_a.png")

    def test_gives_up_when_the_wait_runs_out(self):
        with MS._capture_lock():
            self.assertIsNone(MS.wait_for_prewarm("Ann A", wait_s=0.2, poll_s=0.05))

    def test_only_one_run_takes_the_pictures(self):
        with MS._capture_lock(), mock.patch.object(MS, "capture_all") as cap:
            self.assertEqual(MS.capture_only("Ann A", filter_field="f"), 0)
        cap.assert_not_called()

    def test_background_run_uses_its_own_profile_and_own_office_first(self):
        with mock.patch.object(MS, "owners_on_this_box", return_value=["Bob B", "Ann A"]), \
                mock.patch.object(MS, "capture_all", return_value={"Ann A": 1}) as cap:
            self.assertEqual(MS.capture_only("Ann A", filter_field="f"), 0)
        self.assertEqual(cap.call_args.args[0], ["Ann A", "Bob B"])
        self.assertEqual(cap.call_args.kwargs["profile_dir"], MS.PREWARM_PROFILE)

    def test_already_have_the_picture_starts_nothing(self):
        self._png("Ann A")
        with mock.patch.object(MS.subprocess, "Popen") as po:
            self.assertIsNone(MS.start_prewarm("Ann A", env={}))
        po.assert_not_called()

    def test_a_failed_start_never_breaks_the_run(self):
        with mock.patch.object(MS.subprocess, "Popen", side_effect=OSError("no")):
            self.assertIsNone(MS.start_prewarm("Ann A", env={}))


if __name__ == "__main__":
    unittest.main()
