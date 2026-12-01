"""Lucy 2's six B2B runs share one ORDERLOG download (lucy-cleanup 3.4).

Before 2026-12-01 each separate process pulled the ~120MB export itself (9 pulls
between 4:24 and 8:31 on 12/01, ~15 min each). Pinned here:
  * a recent shared file (another process's pull) is reused, no Tableau pull
  * an older one is pulled again (the 8:30 floor pass wants a NEWER extract)
  * a pull is written to a side file and swapped in whole
  * a copy the freshness gate calls behind stops being shared, but this
    process can still read it

  python -m automations.b2b_metrics.test_orderlog_shared_reuse

3.9-safe (no walrus, no match, no PEP-604 unions evaluated at runtime).
"""
from __future__ import annotations

import datetime as dt
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from automations.b2b_metrics import capture as C


class _Office:
    key = "test"
    owner = "TEST OWNER"


class SharedOrderLog(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp(prefix="b2b_share_test_"))
        self.shared = self.root / "output" / "b2b_metrics" / "_shared"
        self.shared.mkdir(parents=True)
        self.csv = self.shared / "orderlog_{}.csv".format(dt.date.today().isoformat())
        self.pulls = []
        from automations.att_order_log import clean, run as al_run

        def fake_pull(today, dest, log=print):
            self.pulls.append(Path(dest).name)
            Path(dest).write_text("x" * 2000)
            return dest

        self.patches = [
            mock.patch.object(C, "REPO_ROOT", self.root),
            mock.patch.object(al_run, "_pull", fake_pull),
            mock.patch.object(clean, "load_rows", lambda p, owner_prefix=None:
                              [{"path": str(p)}]),
        ]
        for p in self.patches:
            p.start()
        C._CSV_ONCE.clear()
        C._LINE_CACHE.clear()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        C._CSV_ONCE.clear()
        C._LINE_CACHE.clear()
        shutil.rmtree(self.root, ignore_errors=True)

    def _lines(self):
        return C._order_lines(_Office(), self.root, log=lambda *a: None)

    def test_recent_file_from_another_run_is_reused(self):
        self.csv.write_text("y" * 2000)
        self._lines()
        self.assertEqual(self.pulls, [])

    def test_old_file_is_pulled_again(self):
        self.csv.write_text("y" * 2000)
        old = time.time() - C.REUSE_MAX_AGE_S - 5
        os.utime(self.csv, (old, old))
        self._lines()
        self.assertEqual(len(self.pulls), 1)

    def test_pull_goes_to_a_side_file_then_swaps_in(self):
        self._lines()
        self.assertEqual(self.pulls, [self.csv.name.replace(".csv", ".part.csv")])
        self.assertTrue(self.csv.exists())
        self.assertFalse((self.shared / self.pulls[0]).exists())

    def test_tiny_file_is_not_trusted(self):
        self.csv.write_text("x")
        self._lines()
        self.assertEqual(len(self.pulls), 1)

    def test_behind_copy_stops_being_shared_but_stays_readable(self):
        self.csv.write_text("y" * 2000)
        with mock.patch.object(C, "_require_fresh_gate",
                               side_effect=C.OrderLogNotFresh(None, None)):
            with self.assertRaises(C.OrderLogNotFresh):
                self._lines()
            self.assertTrue(self.csv.exists(), "this process still needs it")
            self.assertIsNone(C._recent_shared(self.csv))
            # payout's re-call in the same process: no new pull.
            with self.assertRaises(C.OrderLogNotFresh):
                self._lines()
        self.assertEqual(self.pulls, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
