"""A held session that has died is not handed to the next step.

Raf's box, 2026-12-03: the seed and the no-shows walk failed as a PAIR, every
time, and the second one failed instantly with the same sentence about the
same page. Both run inside one `hold_appstream`, so when the seed's page went,
the walk borrowed that same dead page.

One broken step was quietly making the next one broken too -- and the shared
session, which exists only to save opening a second browser, was the thing
doing it. `run_once` already keeps "one step never costs the others" for
exceptions; this is that rule for the session they share.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.icd_onboarding import sessions as SES


class _App:
    def __init__(self, closed=False):
        self.page = mock.MagicMock()
        self.page.is_closed.return_value = closed


class ADeadHeldSessionIsReplaced(unittest.TestCase):

    def setUp(self):
        SES._HELD.clear()
        self.addCleanup(SES._HELD.clear)

    def _borrow(self, held_app, fresh, log=None):
        """What `appstream_anywhere` yields for office 'raf'."""
        import contextlib
        SES._HELD["raf"] = {"app": held_app, "close": lambda: None}
        from automations.icd_onboarding import fillers as F

        @contextlib.contextmanager
        def opened(log=print):
            yield fresh

        with mock.patch.object(F, "on_office_machine", return_value=True), \
             mock.patch("automations.icd_onboarding.eco_steps.appstream_here",
                        opened):
            with SES.appstream_anywhere("raf", log=log or (lambda *a: None)) as got:
                return got

    def test_a_live_one_is_borrowed(self):
        live = _App()
        fresh = _App()
        self.assertIs(live, self._borrow(live, fresh))

    def test_a_dead_one_is_not(self):
        dead = _App(closed=True)
        fresh = _App()
        self.assertIs(fresh, self._borrow(dead, fresh),
                      "the next step must not inherit a dead page")

    def test_a_page_that_cannot_even_be_asked_is_dead(self):
        dead = _App()
        dead.page.is_closed.side_effect = RuntimeError("target closed")
        fresh = _App()
        self.assertIs(fresh, self._borrow(dead, fresh))

    def test_it_says_so(self):
        said = []
        self._borrow(_App(closed=True), _App(),
                     log=lambda *a: said.append(" ".join(str(x) for x in a)))
        self.assertIn("no longer usable", " ".join(said))

    def test_the_dead_one_is_closed_and_forgotten(self):
        closed = []
        SES._HELD.clear()
        dead = _App(closed=True)
        fresh = _App()
        import contextlib
        from automations.icd_onboarding import fillers as F
        SES._HELD["raf"] = {"app": dead,
                            "close": lambda: closed.append(True)}

        @contextlib.contextmanager
        def opened(log=print):
            yield fresh

        with mock.patch.object(F, "on_office_machine", return_value=True), \
             mock.patch("automations.icd_onboarding.eco_steps.appstream_here",
                        opened):
            with SES.appstream_anywhere("raf", log=lambda *a: None):
                pass
        self.assertEqual([True], closed, "the dead session must be let go of")

    def test_a_close_that_fails_does_not_stop_the_step(self):
        """It is already gone; refusing to close is not a reason to refuse to
        work."""
        SES._HELD.clear()
        import contextlib
        from automations.icd_onboarding import fillers as F
        fresh = _App()
        SES._HELD["raf"] = {
            "app": _App(closed=True),
            "close": lambda: (_ for _ in ()).throw(RuntimeError("gone")),
        }

        @contextlib.contextmanager
        def opened(log=print):
            yield fresh

        with mock.patch.object(F, "on_office_machine", return_value=True), \
             mock.patch("automations.icd_onboarding.eco_steps.appstream_here",
                        opened):
            with SES.appstream_anywhere("raf", log=lambda *a: None) as got:
                self.assertIs(fresh, got)


if __name__ == "__main__":
    unittest.main()
