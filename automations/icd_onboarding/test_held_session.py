"""One ApplicantStream session for a whole pass.

The seed and the no-shows walk both read ApplicantStream. Opening one session
each meant the first step's teardown closed the Chrome the second was about to
use, and both came back with

    TargetClosedError: Locator.count: Target page, context or browser has
    been closed

on Raf's box (2026-12-01), once the import errors ahead of them were fixed and
they could reach a browser at all.
"""
from __future__ import annotations

import contextlib
import unittest
from unittest import mock

from automations.icd_onboarding import sessions as SES


class _Fake:
    """An opened session that records when it is entered and exited."""

    def __init__(self, log):
        self.log = log

    @contextlib.contextmanager
    def open(self):
        self.log.append("open")
        try:
            yield "driver-%d" % len(self.log)
        finally:
            self.log.append("close")


class AHeldSessionIsOpenedOnceAndClosedOnce(unittest.TestCase):

    def setUp(self):
        SES._HELD.clear()
        self.addCleanup(SES._HELD.clear)
        self.log = []
        fake = _Fake(self.log)
        # The module opens inline, so the two branch targets are what to patch:
        # this stays on the Lucy branch and `session()` is the fake.
        p = mock.patch("automations.icd_onboarding.fillers.on_office_machine",
                       return_value=False)
        p.start()
        self.addCleanup(p.stop)
        q = mock.patch("automations.applicant_tracker.applicantstream.session",
                       side_effect=lambda: fake.open())
        q.start()
        self.addCleanup(q.stop)

    def test_two_steps_in_one_pass_share_one_browser(self):
        with SES.hold_appstream("raf", log=lambda *a: None):
            with SES.appstream_anywhere("raf") as a:
                first = a
            # the first step has finished -- nothing may have closed yet
            self.assertEqual(self.log, ["open"])
            with SES.appstream_anywhere("raf") as b:
                second = b
        self.assertEqual(first, second)
        self.assertEqual(self.log, ["open", "close"])

    def test_a_pass_with_no_appstream_step_opens_no_browser(self):
        """Opened lazily on purpose: most passes never touch ApplicantStream."""
        with SES.hold_appstream("raf", log=lambda *a: None):
            pass
        self.assertEqual(self.log, [])

    def test_without_a_hold_each_call_opens_and_closes_its_own(self):
        """A hand run and every test still behave the way they always did."""
        with SES.appstream_anywhere("raf"):
            pass
        with SES.appstream_anywhere("raf"):
            pass
        self.assertEqual(self.log, ["open", "close", "open", "close"])

    def test_a_nested_hold_does_not_close_the_outer_one_early(self):
        with SES.hold_appstream("raf", log=lambda *a: None):
            with SES.appstream_anywhere("raf"):
                pass
            with SES.hold_appstream("raf", log=lambda *a: None):
                with SES.appstream_anywhere("raf"):
                    pass
            self.assertEqual(self.log, ["open"])
        self.assertEqual(self.log, ["open", "close"])

    def test_another_office_gets_its_own_session(self):
        with SES.hold_appstream("raf", log=lambda *a: None):
            with SES.appstream_anywhere("raf"):
                pass
            with SES.appstream_anywhere("omar"):
                pass
        self.assertEqual(self.log, ["open", "open", "close", "close"])

    def test_a_close_that_fails_is_said_not_raised(self):
        """A pass that did its work must not fail on the way out."""
        said = []
        boom = mock.MagicMock()
        boom.__enter__ = mock.MagicMock(return_value="d")
        boom.__exit__ = mock.MagicMock(side_effect=OSError("gone"))
        with mock.patch("automations.applicant_tracker.applicantstream.session",
                        return_value=boom):
            with SES.hold_appstream("x", log=said.append):
                with SES.appstream_anywhere("x"):
                    pass
        self.assertTrue(any("could not close" in s for s in said))


class BothPassesHoldIt(unittest.TestCase):

    def test_the_scheduled_pass_wraps_its_loop(self):
        import inspect
        from automations.icd_onboarding import eco_steps as ES
        self.assertIn("hold_appstream", inspect.getsource(ES.run_once))

    def test_the_on_demand_pass_holds_it_IN_THE_SUBPROCESS(self):
        """It stopped running the steps itself (2026-12-01): in the agent's
        own process a second Playwright context tore the first one down. It
        spawns `eco_steps` now, and that is where the session is held."""
        import inspect
        from automations.icd_alerts import office_jobs as OJ
        from automations.icd_onboarding import eco_steps as ES
        src = inspect.getsource(OJ.work)
        self.assertIn("automations.icd_onboarding.eco_steps", src)
        self.assertIn("hold_appstream", inspect.getsource(ES.main))


if __name__ == "__main__":
    unittest.main()


class MainActuallyRuns(unittest.TestCase):
    """`eco_steps.main` is what BOTH passes run -- the scheduled one through
    `eco_job._start` and the on-demand one as a subprocess. A name missing
    inside it takes the office's whole board down, and on 2026-12-01 one did:

        NameError: name 'SES' is not defined

    shipped in .24 and found by Raf's box, not by this suite, because nothing
    here had ever executed main's body.
    """

    def test_main_runs_a_step_end_to_end_without_a_browser(self):
        import json
        import tempfile
        from pathlib import Path
        from automations.icd_onboarding import eco_steps as ES
        rep = Path(tempfile.mkdtemp()) / "r.json"
        with mock.patch.object(ES, "STEPS",
                               (("seed", lambda o, w, dry_run=True, log=None: 4),)), \
                mock.patch.object(ES, "offices", return_value=["raf"]), \
                mock.patch("builtins.print", lambda *a, **k: None):
            rc = ES.main(["--office", "raf", "--week", "2026-11-29",
                          "--only", "seed", "--report", str(rep)])
        self.assertEqual(rc, 0)
        self.assertEqual(json.loads(rep.read_text())["seed"], {"wrote": 4})

    def test_main_reports_a_step_that_raises(self):
        import json
        import tempfile
        from pathlib import Path
        from automations.icd_onboarding import eco_steps as ES

        def boom(o, w, dry_run=True, log=None):
            raise RuntimeError("OwnerVille sign-in failed")
        rep = Path(tempfile.mkdtemp()) / "r.json"
        with mock.patch.object(ES, "STEPS", (("ownerville", boom),)), \
                mock.patch.object(ES, "offices", return_value=["raf"]), \
                mock.patch("builtins.print", lambda *a, **k: None):
            ES.main(["--office", "raf", "--week", "2026-11-29",
                     "--only", "ownerville", "--report", str(rep)])
        got = json.loads(rep.read_text())["ownerville"]
        self.assertIn("sign-in failed", got["error"])
