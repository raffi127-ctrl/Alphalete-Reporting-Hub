"""Two processes must not drive this box's one Chrome.

Raf's box kept answering the seed and the no-shows walk with

    TargetClosedError: Locator.count: Target page, context or browser has
    been closed

while a probe showed Chrome alive on its port with one page open, on
applicantstream.com, holding a live session. Not a dead browser and not the
two steps closing each other's session: a second PROCESS -- the scheduled pass
`eco_job.maybe_run` starts on an agent tick -- and
`resume_push._connect` keeps `pages[0]` and closes every other tab, so
whichever connects second closes the first one's page.
"""
from __future__ import annotations

import datetime as dt
import pathlib
import shutil
import tempfile
import unittest
from unittest import mock

from automations.icd_alerts import office_jobs as OJ
from automations.icd_onboarding import eco_job as EJ


def _job(mode="dry", **payload):
    return {"kind": "onboarding_pass", "mode": mode, "payload": payload}


class TheOnDemandPassWaitsItsTurn(unittest.TestCase):

    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, d, True)
        p = mock.patch.object(EJ, "_app_dir", return_value=d)
        p.start()
        self.addCleanup(p.stop)
        EJ.switch_on("t", steps=["ownerville"])
        self.ran = []
        self.steps = (("ownerville",
                       lambda o, w, dry_run=True, log=None:
                       self.ran.append(o) or 1),)

    def test_it_refuses_while_a_scheduled_pass_holds_the_lock(self):
        EJ.take_board_lock()
        with mock.patch("automations.icd_onboarding.eco_steps.STEPS", self.steps):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertTrue(res.get("busy"))
        self.assertIn("same Chrome", res["error"])
        self.assertEqual(self.ran, [])

    def test_it_runs_and_takes_the_lock_when_nothing_holds_it(self):
        held = []
        steps = (("ownerville",
                  lambda o, w, dry_run=True, log=None:
                  held.append(EJ.board_lock_held()) or 1),)
        with mock.patch("automations.icd_onboarding.eco_steps.STEPS", steps):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertEqual(res["status"], "ok")
        self.assertEqual(held, [True], "the pass should hold the lock while it runs")

    def test_the_lock_is_given_back_afterwards(self):
        with mock.patch("automations.icd_onboarding.eco_steps.STEPS", self.steps):
            OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertFalse(EJ.board_lock_held())

    def test_the_lock_is_given_back_even_if_the_pass_blows_up(self):
        """Otherwise it blocks the scheduled pass until the lock goes stale."""
        def boom(office, week, dry_run=True, log=None):
            raise KeyboardInterrupt("pulled")
        with mock.patch("automations.icd_onboarding.eco_steps.STEPS",
                        (("ownerville", boom),)):
            with self.assertRaises(KeyboardInterrupt):
                OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertFalse(EJ.board_lock_held())

    def test_a_stale_lock_does_not_block_forever(self):
        import time
        EJ.take_board_lock()
        old = time.time() - (EJ.STALE_LOCK_MINUTES + 1) * 60
        EJ.lock_path().write_text("%.0f" % old, encoding="utf-8")
        with mock.patch("automations.icd_onboarding.eco_steps.STEPS", self.steps):
            res = OJ.work(_job(), "raf", log=lambda *a: None)
        self.assertEqual(res["status"], "ok")


class TheHelpersAreNamed(unittest.TestCase):

    def test_office_jobs_does_not_reach_for_the_underscores(self):
        import inspect
        src = inspect.getsource(OJ.work)
        self.assertIn("EJ.board_lock_held", src)
        self.assertNotIn("EJ._lock_held", src)
        self.assertNotIn("EJ._take_lock", src)


if __name__ == "__main__":
    unittest.main()
