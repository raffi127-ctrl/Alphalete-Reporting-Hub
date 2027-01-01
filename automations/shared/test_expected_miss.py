"""An expected miss posts once, then weekly; a real one always posts.

    python -m unittest automations.shared.test_expected_miss
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.shared import expected_miss as E, run_manifest as rm

NOW = dt.datetime(2026, 12, 11, 7, 41)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for p in (mock.patch.object(E, "STATE", Path(tmp.name) / "s.json"),
                  mock.patch.object(rm, "MANIFEST_DIR", Path(tmp.name))):
            p.start()
            self.addCleanup(p.stop)


class Rule(Base):
    def q(self, days, *names, report="r"):
        return E.quiet_until(report, names, NOW + dt.timedelta(days=days))

    def test_once_then_weekly(self):
        self.assertIsNone(self.q(0, "Kiarri"))
        self.assertEqual(self.q(1, "Kiarri"), "2026-12-13T00:00:00")
        self.assertTrue(self.q(6, "Kiarri"))
        self.assertIsNone(self.q(7, "Kiarri"))           # the reminder
        self.assertTrue(self.q(8, "Kiarri"))

    def test_a_new_name_posts_that_day(self):
        self.q(0, "Kiarri")
        self.assertIsNone(self.q(1, "Kiarri", "Jean"))
        self.assertTrue(self.q(2, "Kiarri", "Jean"))

    def test_each_report_speaks_for_itself(self):
        self.q(0, "Kiarri")
        self.assertIsNone(self.q(1, "Kiarri", report="other"))

    def test_trouble_means_post(self):
        self.q(0, "Kiarri")
        with mock.patch.object(Path, "write_text", side_effect=OSError):
            self.assertIsNone(self.q(1, "Kiarri"))
        E.STATE.write_text("not json")
        self.assertIsNone(self.q(1, "Kiarri"))


class Manifest(Base):
    def write(self, kind, **kw):
        with mock.patch("automations.shared.section_drop_alert.alert") as a:
            rm.write_manifest("r", failed=["Kiarri"], kind=kind, **kw)
        return a.called

    def test_expected_is_quiet_the_second_time_for_both_voices(self):
        self.assertTrue(self.write("owner_expected"))
        self.assertFalse(self.write("owner_expected"))
        self.assertTrue(rm.alert_held_for("r"))
        self.assertEqual(rm.read_manifest("r")["failed"], ["Kiarri"])

    def test_a_real_miss_always_posts(self):
        self.write("owner_expected")
        for _ in range(2):
            self.assertTrue(self.write("owner"))
        self.assertFalse(rm.alert_held_for("r"))

    def test_a_dry_run_does_not_use_up_the_post(self):
        self.write("owner_expected", dry_run=True)
        self.assertTrue(self.write("owner_expected"))


if __name__ == "__main__":
    unittest.main()
