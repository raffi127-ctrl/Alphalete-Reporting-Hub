"""A full drafts build leaves a manifest, so a clean re-run lifts the hold a
failed 4am build left behind (2026-12-23: sixteen captains held after one).

Run:  python -m unittest automations.captainship_drafts.test_build_manifest
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.captainship_drafts import config, run, scope
from automations.shared import run_manifest


class BuildManifest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        p = mock.patch.object(run_manifest, "MANIFEST_DIR", Path(self._tmp.name))
        p.start()
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(p.stop)
        self.all = list(config.CAPTAINS)

    def held(self):
        return scope.held_captains(["captainship_drafts"], dt.date.today())[0]

    def test_no_manifest_holds_everyone(self):
        self.assertIsNone(self.held())

    def test_a_clean_full_build_lifts_the_hold(self):
        self.assertTrue(run.record_build(self.all, [], dry_run=True))
        self.assertEqual(self.held(), set())

    def test_one_failed_captain_holds_only_that_one(self):
        for c in self.all:
            run.record_build(self.all, [c.display_name], dry_run=True)
            self.assertEqual(self.held(), {c.key})

    def test_a_partial_build_says_nothing(self):
        self.assertFalse(run.record_build(self.all[:1], [], dry_run=True))
        self.assertIsNone(self.held())

    def test_a_send_writes_nothing(self):
        self.assertFalse(run.record_build(self.all, [], dry_run=False))
        self.assertIsNone(self.held())


if __name__ == "__main__":
    unittest.main()
