"""Offline: today's order log pulled again over this morning's copy (nds_metrics.run.refresh, nds_churn --refresh)."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.nds_churn import run as CR
from automations.nds_metrics import run as R
from automations.nds_metrics import sara_fill

DAY = dt.date(2026, 12, 10)


class TestRefresh(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.day = self.dir / "nds_orderlog_2026-12-10.csv"
        self.raw = sara_fill.raw_path(self.day)
        self.day.write_text("filled this morning")
        self.raw.write_text("raw this morning")

    def _pull(self, body):
        def pull(today, log=print, days=60, out=None):
            self.assertIsNotNone(out)                      # never this morning's cache
            if body is None:
                raise RuntimeError("no answer")
            out.write_text(body)
            return out
        return pull

    def test_new_file_takes_the_days_name_and_the_old_raw_copy_goes(self):
        with mock.patch.object(R, "OUT_DIR", self.dir), mock.patch.object(R, "pull", self._pull("corrected")), \
                mock.patch.object(R, "_sara_filled", lambda p, today, log: p):
            got = R.refresh(DAY, log=lambda m: None)
        self.assertEqual(got, self.day)
        self.assertEqual(self.day.read_text(), "corrected")
        self.assertFalse(self.raw.exists())
        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [self.day.name])

    def test_a_failed_pull_keeps_this_mornings_files(self):
        with mock.patch.object(R, "OUT_DIR", self.dir), mock.patch.object(R, "pull", self._pull(None)):
            with self.assertRaises(RuntimeError):
                R.refresh(DAY, log=lambda m: None)
        self.assertEqual(self.day.read_text(), "filled this morning")
        self.assertEqual(self.raw.read_text(), "raw this morning")

    def test_filling_the_file_keeps_the_time_it_was_pulled(self):
        import os
        self.day.write_bytes(b"Rep,DTR Status\r\nA,Posted\r\n")
        os.utime(self.day, (1_796_900_000, 1_796_900_000))
        sara_fill._write(self.day, b"", [["Rep", "DTR Status"], ["A", "Disconnected"]])
        self.assertIn(b"Disconnected", self.day.read_bytes())
        self.assertEqual(int(self.day.stat().st_mtime), 1_796_900_000)

    def test_churn_reads_the_raw_copy_either_way(self):
        with mock.patch.object(R, "pull", lambda today, log=print: self.day), \
                mock.patch.object(R, "refresh", lambda today, log=print: self.day) as _r:
            self.assertEqual(CR.pull(DAY, log=lambda m: None), self.raw)
            self.assertEqual(CR.pull(DAY, log=lambda m: None, refresh=True), self.raw)
            self.raw.unlink()
            self.assertEqual(CR.pull(DAY, log=lambda m: None, refresh=True), self.day)


if __name__ == "__main__":
    unittest.main()
