"""Two browser sessions cannot be open at once in one process.

A sync Playwright is per thread and there is one of it. `hold_appstream` holds
the ApplicantStream session -- and with it an open `sync_playwright()` -- for
the whole pass, which was right while the seed and the no-shows walk were the
only steps that needed a browser. The moment a step that opens its OWN
Playwright ran inside that hold:

    Error: It looks like you are using Playwright Sync API inside the asyncio
    loop. Please use the Async API instead.

Raf's box, 2026-12-02 10:22: the seed opened AppStream and did real work (92
scheduled, 55 showed up), then `ownerville` -- the very next step -- raised
that before it touched a page. It is Playwright saying "there is already one
of me here", and it has nothing to do with asyncio.

PROVEN, NOT GUESSED. The attach probe in the same minute connected to that
same Chrome in 0.4 seconds and ran evaluate, title and the seed's own
`#searchMC` count, all fine. The browser was never the problem.
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.icd_onboarding import eco_steps as ES

WEEK = dt.date(2026, 11, 29)


class TheGroups(unittest.TestCase):

    def test_appstream_steps_go_last_and_together(self):
        groups = ES._in_session_groups(ES.STEPS)
        self.assertEqual([False, True], [needs for needs, _ in groups])
        self.assertEqual(["seed", "no_shows"],
                         [n for n, _ in groups[-1][1]])

    def test_a_pass_of_only_appstream_steps_is_one_group(self):
        steps = [(n, f) for n, f in ES.STEPS if n in ("seed", "no_shows")]
        groups = ES._in_session_groups(steps)
        self.assertEqual(1, len(groups))
        self.assertTrue(groups[0][0])

    def test_a_pass_with_no_appstream_step_never_opens_one(self):
        steps = [(n, f) for n, f in ES.STEPS if n == "ownerville"]
        groups = ES._in_session_groups(steps)
        self.assertEqual([(False, steps)], groups)

    def test_every_step_is_in_exactly_one_group(self):
        groups = ES._in_session_groups(ES.STEPS)
        got = [n for _, g in groups for n, _ in g]
        self.assertEqual(sorted(n for n, _ in ES.STEPS), sorted(got))
        self.assertEqual(len(got), len(set(got)))


class NothingOpensABrowserInsideTheHold(unittest.TestCase):
    """The behaviour, not the shape: run a pass and record when the hold is
    open as each step runs."""

    def setUp(self):
        from automations.icd_onboarding import sessions as SES
        self.held = []
        self.when = {}

        import contextlib

        @contextlib.contextmanager
        def hold(office_key="", *, log=print):
            self.held.append("open")
            try:
                yield
            finally:
                self.held.append("shut")
        p = mock.patch.object(SES, "hold_appstream", hold)
        p.start()
        self.addCleanup(p.stop)

    def _step(self, name):
        def fn(*a, **k):
            self.when[name] = "inside" if self.held[-1:] == ["open"] else "outside"
            return 0
        return (name, fn)

    def test_run_once(self):
        steps = (self._step("ownerville"), self._step("seed"),
                 self._step("owner_submit"), self._step("no_shows"))
        with mock.patch.object(ES, "STEPS", steps):
            ES.run_once("raf", WEEK, dry_run=True, log=lambda *a: None)
        self.assertEqual("outside", self.when["ownerville"])
        self.assertEqual("outside", self.when["owner_submit"])
        self.assertEqual("inside", self.when["seed"])
        self.assertEqual("inside", self.when["no_shows"])
        self.assertEqual(["open", "shut"], self.held,
                         "the hold is entered once, after the others are done")

    def test_the_cli_the_box_actually_runs(self):
        steps = (self._step("ownerville"), self._step("seed"))
        with mock.patch.object(ES, "STEPS", steps):
            rc = ES.main(["--office", "raf", "--week", WEEK.isoformat()])
        self.assertEqual(0, rc)
        self.assertEqual("outside", self.when["ownerville"])
        self.assertEqual("inside", self.when["seed"])

    def test_a_step_that_blows_up_still_closes_the_hold(self):
        def bang(*a, **k):
            raise RuntimeError("the calendar walk lost its page")
        with mock.patch.object(ES, "STEPS", (("seed", bang),)):
            ES.run_once("raf", WEEK, dry_run=True, log=lambda *a: None)
        self.assertEqual(["open", "shut"], self.held)


if __name__ == "__main__":
    unittest.main()
