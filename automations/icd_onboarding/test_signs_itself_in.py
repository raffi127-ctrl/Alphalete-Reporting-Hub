"""An expired ApplicantStream session signs itself in. Nobody is asked.

Raf's box, 2026-12-03: the seed and the no-shows walk both answered

    this computer's ApplicantStream session has gone -- the console came back
    without the office switcher ... Sign in again with
    `python -m automations.icd_alerts.as_signin`.

and stopped. That message is an instruction to a human, which is the one thing
`resources/lucy-login-standard.md` says never to write: logging in never needs
a person, the Cloudflare box clears itself given the 20-30 second waits, and
`resume_push.sign_in` already does it unattended on that same machine, in that
same browser, several times an hour. Where the code and that doc disagree, the
CODE is the stale one (Megan, 2026-09-03).

It cost both steps a day of looking like a browser fault.
"""
from __future__ import annotations

import unittest
from unittest import mock

from automations.icd_onboarding import eco_steps as ES


class _Page:
    def __init__(self, counts):
        self._counts = list(counts)
        self.url = "https://applicantstream.com/index.cfm?p=701"

    def locator(self, sel):
        got = self._counts.pop(0)
        return mock.MagicMock(count=mock.Mock(return_value=got))

    def is_closed(self):
        return False

    def set_default_timeout(self, *a):
        pass

    def set_default_navigation_timeout(self, *a):
        pass

    def on(self, *a, **k):
        pass


def _run(counts, sign_in_ok=True, log=None):
    from automations.icd_alerts import resume_push as RP
    from automations.applicant_tracker import applicantstream as AS
    page = _Page(counts)
    ctx = mock.MagicMock()
    browser = mock.MagicMock()
    browser.is_connected.return_value = True
    with mock.patch.object(RP, "_connect",
                           return_value=(browser, ctx, page)), \
         mock.patch.object(RP, "_lucy_pids", return_value=[1]), \
         mock.patch.object(RP, "sign_in", return_value=sign_in_ok) as si, \
         mock.patch.object(AS.ApplicantStream, "_capture_token",
                           lambda self: None):
        with ES.appstream_here(log=log or (lambda *a: None)) as app:
            return app, si


class ItSignsItselfIn(unittest.TestCase):

    def test_a_live_session_is_left_alone(self):
        app, si = _run([1])
        self.assertEqual(0, si.call_count, "it must not sign in needlessly")

    def test_an_expired_one_is_signed_in_and_then_used(self):
        app, si = _run([0, 1])
        self.assertEqual(1, si.call_count)
        self.assertIsNotNone(app)

    def test_it_says_so_without_telling_anybody_to_do_it(self):
        said = []
        _run([0, 1], log=lambda *a: said.append(" ".join(str(x) for x in a)))
        blob = " ".join(said).lower()
        self.assertIn("signing in again", blob)
        for banned in ("as_signin", "sign in again with", "a human",
                       "needs a person"):
            self.assertNotIn(banned, blob,
                             "the log tells somebody to do it: %r" % banned)

    def test_a_sign_in_that_does_not_take_reads_nothing(self):
        with self.assertRaises(RuntimeError) as got:
            _run([0], sign_in_ok=False)
        said = str(got.exception)
        self.assertIn("Nothing was read", said)

    def test_a_console_still_missing_the_switcher_reads_nothing(self):
        with self.assertRaises(RuntimeError) as got:
            _run([0, 0])
        said = str(got.exception)
        self.assertIn("STILL", said)
        self.assertIn("Nothing was read", said)
        self.assertIn("user name", said,
                      "the known cause belongs in the message")


class TheBannedSentenceIsGone(unittest.TestCase):
    """`lucy-login-standard.md` lists the phrases not to write. The raise this
    replaced was one of them, in the shipped code, on the office path."""

    def test_the_step_no_longer_sends_anybody_to_as_signin(self):
        import inspect
        src = inspect.getsource(ES.appstream_here)
        at = src.index("signing in again")
        before = src[:at]
        self.assertNotIn("Sign in again with", before)
        self.assertIn("RP.sign_in(page, ctx", src)


if __name__ == "__main__":
    unittest.main()
