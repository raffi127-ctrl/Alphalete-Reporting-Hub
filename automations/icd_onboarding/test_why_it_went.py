"""When the page goes, make the page say why.

Eleven explanations for `TargetClosedError` on the no-shows walk have been
tested and eliminated -- session sharing, a dead browser, a closed tab, the
scheduled pass racing, the push quitting Chrome, two Playwright lifetimes, two
sessions at once, the CDP attach, `_connect`, `minimize`, and the new-tab
handler. Every probe of that browser succeeds before and after.

None of them covers the RENDERER CRASHING, which is exactly
`TargetClosedError` on the next call with Chrome itself perfectly alive -- and
which fits what actually fails: the Retention Report (seconds) is fine and the
training-calendar walk (10s + 15s of waiting per day, seven days, re-rendering
a heavy ColdFusion table) is not, in both the seed and the no-shows walk.

Playwright will say so if asked. These hold that the asking reaches somebody:
the listeners are registered on the session, and the sentence is picked up
where the error is actually CAUGHT -- down in the walk, not in the function
that registered them.
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.icd_onboarding import eco_steps as ES
from automations.icd_onboarding import board_chrome as BC

WEEK = dt.date(2026, 11, 29)


class _App:
    def __init__(self, said=()):
        self._went_away = list(said)
        self.page = mock.MagicMock()

    def select_office(self, *a, **k):
        pass


class WhatThePageSaid(unittest.TestCase):

    def test_a_crash_is_added_to_the_error(self):
        app = _App(["the page's renderer CRASHED"])
        said = ES._why_it_went(app, RuntimeError("Locator.count: ...closed"))
        self.assertIn("Locator.count", said)
        self.assertIn("renderer CRASHED", said)

    def test_nothing_recorded_leaves_the_error_alone(self):
        app = _App()
        self.assertEqual("boom", ES._why_it_went(app, RuntimeError("boom")))

    def test_an_error_with_no_message_still_names_its_class(self):
        app = _App()
        self.assertEqual("TimeoutError",
                         ES._why_it_went(app, TimeoutError()))

    def test_a_session_too_old_to_have_the_field_is_fine(self):
        self.assertEqual("boom", ES._why_it_went(object(), RuntimeError("boom")))


class TheWalkPicksItUp(unittest.TestCase):
    """The listeners are registered in `appstream_here`; the failures happen
    down in `fdot`. Registered and never read is the same as not registered."""

    def test_no_shows_reports_it(self):
        from automations.icd_onboarding import sessions as SES
        from automations.office_admin import fdot
        import contextlib

        app = _App(["the page's renderer CRASHED"])

        @contextlib.contextmanager
        def held(office_key="", *, log=print):
            yield app

        with mock.patch.object(ES, "_appstream_id", return_value="11280"), \
             mock.patch.object(SES, "appstream_anywhere", held), \
             mock.patch.object(fdot, "no_shows_week",
                               side_effect=RuntimeError("Locator.count: closed")):
            with self.assertRaises(RuntimeError) as got:
                ES.from_no_shows("raf", WEEK, dry_run=True, log=lambda *a: None)
        self.assertIn("renderer CRASHED", str(got.exception))

    def test_the_seed_reports_it_in_its_log_line(self):
        import inspect
        src = inspect.getsource(ES.seed)
        self.assertIn("_why_it_went(app, e)", src)

    def test_the_listeners_are_registered_on_the_session(self):
        import inspect
        src = inspect.getsource(ES.appstream_here)
        for ev in ('page.on("crash"', 'page.on("close"', 'ctx.on("close"'):
            self.assertIn(ev, src)
        self.assertIn("_went_away", src)


if __name__ == "__main__":
    unittest.main()


class ADroppedAttachIsRetriedOnce(unittest.TestCase):
    """The step's own first call reports `browser connected=False contexts=0`
    -- the whole CDP connection gone, not a dead page. That rules out the
    renderer and all eleven earlier explanations, every one of which leaves
    the browser connected.

    Prior art on this exact Mac: `_trim_tabs` exists because on 2026-11-30
    `connect_over_cdp` there "hung 180s nine times -- 'ws connected', then
    nothing". The probes miss it because they attach and ask immediately; a
    step attaches and then works for minutes.
    """

    def _conn(self, *alive):
        """A `board_chrome.connect` that hands back browsers with the
        given liveness."""
        calls = []

        def fake(p, url="", log=None):
            i = len(calls)
            calls.append(True)
            ok = alive[i] if i < len(alive) else False
            browser = mock.MagicMock()
            browser.is_connected.return_value = ok
            page = mock.MagicMock()
            page.is_closed.return_value = not ok
            page.locator.return_value.count.return_value = 1
            return browser, mock.MagicMock(), page
        return fake, calls

    def _run(self, fake):
        from automations.icd_alerts import resume_push as RP
        from automations.applicant_tracker import applicantstream as AS
        with mock.patch.object(BC, "connect", fake), \
             mock.patch.object(AS.ApplicantStream, "_capture_token",
                               lambda self: None):
            with ES.appstream_here(log=lambda *a: None) as app:
                return app

    def test_a_good_attach_is_used_as_is(self):
        fake, calls = self._conn(True)
        self._run(fake)
        self.assertEqual(1, len(calls), "it must not reconnect needlessly")

    def test_one_that_drops_is_made_again(self):
        fake, calls = self._conn(False, True)
        self._run(fake)
        self.assertEqual(2, len(calls))

    def test_two_in_a_row_is_said_plainly_and_nothing_is_read(self):
        fake, calls = self._conn(False, False)
        with self.assertRaises(RuntimeError) as got:
            self._run(fake)
        said = str(got.exception)
        self.assertIn("dropped twice", said)
        self.assertIn("Nothing was read", said)
        self.assertEqual(2, len(calls), "it must not retry for ever")


class SameChromeOrADifferentOne(unittest.TestCase):
    """The listeners said CLOSED, not CRASHED -- so something closed it, and
    the candidates split cleanly on one question. `_quit_lucy_chrome(force=
    True)` on the push's hang path bypasses the board lock, and a
    quit-and-relaunch shows up as different pids. Same pids means the browser
    lived through it and only our context was taken, which is a Playwright
    teardown rather than a killed process."""

    def test_the_failure_reports_the_pids_both_times(self):
        import inspect
        src = inspect.getsource(ES.appstream_here)
        self.assertIn("_pids_at_start", src)
        self.assertIn("CHROME WAS RESTARTED", src)
        self.assertIn("SAME CHROME", src)
        self.assertLess(src.index("_pids_at_start ="),
                        src.index("CHROME WAS RESTARTED"),
                        "it has to be read BEFORE the work, not after")
