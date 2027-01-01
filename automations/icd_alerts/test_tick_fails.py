"""One missed minute is not an alert; a real failure still is.

    python -m unittest automations.icd_alerts.test_tick_fails
"""
import datetime as dt
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from automations.icd_alerts import tick_fails as T

T0 = dt.datetime(2026, 12, 29, 15, 5)


class Blips(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.d = Path(t.name)

    def fail(self, minutes, leg="alerts"):
        return T.worth_an_alert(self.d, leg, T0 + dt.timedelta(minutes=minutes))

    def clean(self):
        T.streak_path(self.d, "alerts").unlink()

    def test_one_or_two_misses_stay_quiet_the_third_alerts(self):
        self.assertEqual([self.fail(i) for i in range(4)],
                         [False, False, True, True])

    def test_a_clean_tick_starts_over(self):
        self.fail(0), self.fail(1)
        self.clean()
        self.assertFalse(self.fail(3))

    def test_slow_ticks_alert_after_ten_minutes(self):
        self.assertFalse(self.fail(0))
        self.assertTrue(self.fail(11))

    def test_on_and_off_all_day_alerts_on_the_tenth(self):
        got = []
        for i in range(10):
            got.append(self.fail(i * 20))
            self.clean()
        self.assertEqual(got, [False] * 9 + [True])

    def test_legs_and_old_streaks_do_not_add_up(self):
        self.fail(0), self.fail(1)
        self.assertFalse(self.fail(2, leg="callouts"))
        self.assertFalse(self.fail(200))

    def test_exit_codes_the_shell_reads(self):
        run = lambda *a: subprocess.run(
            [sys.executable, "-m", "automations.icd_alerts.tick_fails", *a],
            capture_output=True).returncode
        self.assertEqual(run(str(self.d), "alerts"), T.QUIET)
        self.assertNotEqual(run(str(self.d / "gone"), "alerts"), T.QUIET)

    def test_both_scripts_ask_first(self):
        for f in ("icd_alerts_poster.sh", "icd_alerts_side_legs.sh"):
            sh = Path("deploy", f).read_text(encoding="utf-8")
            self.assertIn("automations.icd_alerts.tick_fails", sh)
            self.assertIn('-ne 10 ', sh)


if __name__ == "__main__":
    unittest.main()
