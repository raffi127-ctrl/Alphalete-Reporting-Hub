"""The weekly Grade Card refresh proves its own delivery, so its alert closes itself.

WHY (Megan 2026-12-09). The 12/8 "stuck, never finished on Lucy 2" alert
stayed open after the 7:44 PM re-run finished all 4 parts, because nothing
could say the card was written: `verify` was null and pull_all wrote no
manifest. Now pull_all writes output/manifests/applicant_stream_card_weekly.json
and schedule_config's verify reads it.

Pinned here:
  * a clean run -> ok manifest naming the card, and the clean-run close fires;
  * a failed part -> ok=false naming it, and NO extra Slack ping (exit 1 already
    makes the orchestrator alert: one alert, not two);
  * card exit 0 but no fresh card file -> the card counts as failed;
  * a run that dies after starting -> the seed says "did not finish", never an
    older clean file;
  * schedule_config points verify at this exact manifest id.

    python -m unittest automations.applicant_stream_card.test_pull_all_manifest
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.applicant_stream_card import pull_all as P
from automations.shared import run_manifest as RM

ROOT = Path(__file__).resolve().parents[2]


class PullAllManifest(unittest.TestCase):

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.out = self.tmp / "output"
        self.out.mkdir()
        self.mdir = self.tmp / "manifests"
        patches = [
            mock.patch.object(P, "OUTPUT", self.out),
            mock.patch.object(RM, "MANIFEST_DIR", self.mdir),
            mock.patch("automations.shared.section_drop_alert.alert"),
            mock.patch("automations.shared.section_drop_alert.resolved"),
        ]
        self.mocks = [p.start() for p in patches]
        self.alert, self.resolved = self.mocks[2], self.mocks[3]
        for p in patches:
            self.addCleanup(p.stop)

    def _fake_run(self, fail=(), write_card=True):
        def run(name, *args, env=None):
            if name.startswith("card-") and write_card:
                (self.out / "applicant-stream-card-11280.html").write_text("x")
            return not any(name.startswith(f) for f in fail)
        return run

    def _manifest(self):
        return json.loads((self.mdir / (P.REPORT_ID + ".json")).read_text())

    def test_clean_run_writes_ok_manifest_and_closes(self):
        with mock.patch.object(P, "_run", side_effect=self._fake_run()):
            rc = P.main(["--office", "11280", "--skip-setup", "--weeks", "1"])
        self.assertEqual(rc, 0)
        m = self._manifest()
        self.assertTrue(m["ok"])
        self.assertEqual(m["failed"], [])
        self.assertIn("11280 card", m["succeeded"])
        self.assertIn("applicant-stream-card-11280.html", m["note"])
        self.resolved.assert_called_once_with(P.REPORT_ID, dry_run=False)
        self.alert.assert_not_called()

    def test_failed_part_is_named_and_silent(self):
        with mock.patch.object(P, "_run", side_effect=self._fake_run(fail=("bookings-",))):
            rc = P.main(["--office", "11280", "--skip-setup", "--weeks", "1"])
        self.assertEqual(rc, 1)
        m = self._manifest()
        self.assertFalse(m["ok"])
        self.assertTrue(any(f.startswith("11280 bookings ") for f in m["failed"]), m["failed"])
        self.alert.assert_not_called()
        self.resolved.assert_not_called()

    def test_card_exit_zero_without_file_is_not_delivered(self):
        with mock.patch.object(P, "_run", side_effect=self._fake_run(write_card=False)):
            rc = P.main(["--office", "11280", "--skip-setup", "--weeks", "1"])
        self.assertEqual(rc, 1)
        self.assertIn("11280 card", self._manifest()["failed"])

    def test_run_that_dies_leaves_the_seed_not_a_clean_file(self):
        # An older clean manifest is on disk; this run dies mid-pull.
        RM.write_manifest(P.REPORT_ID, alert=False)
        self.assertTrue(self._manifest()["ok"])
        boom = mock.patch.object(P, "_run", side_effect=RuntimeError("killed"))
        with boom, self.assertRaises(RuntimeError):
            P.main(["--office", "11280", "--skip-setup", "--weeks", "1"])
        m = self._manifest()
        self.assertFalse(m["ok"])
        self.assertEqual(m["failed"], ["11280 (run did not finish)"])
        self.alert.assert_not_called()

    def test_schedule_config_verifies_this_manifest(self):
        cfg = json.loads((ROOT / "automations" / "day_orchestrator"
                          / "schedule_config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["reports"]["applicant_stream_card_weekly"]["verify"],
                         {"type": "manifest", "report_id": P.REPORT_ID})


if __name__ == "__main__":
    unittest.main()
