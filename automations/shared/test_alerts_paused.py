"""An office's alerts can be paused until a date; its report keeps running.

    python -m unittest automations.shared.test_alerts_paused
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.day_orchestrator import notify
from automations.shared import incident_thread as inc
from automations.shared import section_drop_alert as sda

QUIET, BACK = dt.date(2027, 1, 10), dt.date(2027, 1, 11)


class AlertsPaused(unittest.TestCase):
    def test_every_spelling_is_held_until_the_last_day(self):
        for key in ("drop-nii_metrics", "drop-nii-metrics", "failure-nii_metrics",
                    "standalone-nii_metrics", "finding-nii_metrics"):
            self.assertTrue(inc.alerts_paused(key, QUIET), key)
            self.assertFalse(inc.alerts_paused(key, BACK), key)

    def test_other_offices_still_alert(self):
        for key in ("failure-kash_metrics", "drop-valeria_metrics", "failure-nii"):
            self.assertFalse(inc.alerts_paused(key, QUIET), key)

    def test_missing_section_alert_posts_nothing(self):
        client = mock.Mock()
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(sda, "_STATE_DIR", Path(d)), \
                mock.patch.object(sda, "_dedup_path",
                                  return_value=Path(d) / "x.txt"), \
                mock.patch("automations.shared.slack_metrics_post._client",
                           return_value=client):
            sda.alert(report_id="nii_metrics", failed=["Tableau Metrics"],
                      day=QUIET)
        client.chat_postMessage.assert_not_called()

    def test_morning_run_does_not_fall_back_to_a_plain_post(self):
        with mock.patch.object(notify, "_corrections_channel", return_value="C1"):
            got = notify._incident_post({}, key="failure-nii_metrics", title="t",
                                        body=["b"], day=QUIET)
        self.assertTrue(got)          # truthy = the caller posts nothing else
        self.assertEqual(got["ts"], "")


if __name__ == "__main__":
    unittest.main()
