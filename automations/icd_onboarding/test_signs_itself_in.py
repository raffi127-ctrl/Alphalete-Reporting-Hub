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
from automations.icd_onboarding import board_chrome as BC


class _Page:
    def __init__(self, counts):
        self._counts = list(counts)
        self.url = "https://applicantstream.com/index.cfm?p=701"

    def locator(self, sel):
        got = self._counts.pop(0)
        return mock.MagicMock(count=mock.Mock(return_value=got))

    def is_closed(self):
        return False

    def evaluate(self, _expr):
        # The attach is proved by a round trip, not by `is_closed()` -- a
        # target already gone still answers "not closed" until its event
        # lands (Raf's box, release .12).
        return 1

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
    with mock.patch.object(BC, "connect",
                           return_value=(browser, ctx, page)), \
         mock.patch.object(RP, "_lucy_pids", return_value=[1]), \
         mock.patch.object(BC, "sign_in", return_value=sign_in_ok) as si, \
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
        self.assertIn("BC.sign_in(page, ctx", src)


if __name__ == "__main__":
    unittest.main()


class AConnectThatHangsIsRetriedAndDescribed(unittest.TestCase):
    """The real failure on Raf's Mac, found 2026-12-03:

        TimeoutError: BrowserType.connect_over_cdp: Timeout 180000ms exceeded.
          - <ws connected> ws://127.0.0.1:9247/devtools/browser/...

    The websocket is accepted and then nothing answers, for three minutes.
    That is VERBATIM the failure `_trim_tabs` was written for on 2026-11-30 on
    this same machine -- twelve explanations were tested for this symptom and
    the answer was already in our own docstring.

    The retry added the day before only covered a connection that came back
    DEAD, so a connect that RAISES went straight past it.
    """

    def _connects(self, *outcomes):
        calls = []

        def fake(p, url="", log=None):
            i = len(calls)
            calls.append(True)
            out = outcomes[i] if i < len(outcomes) else outcomes[-1]
            if isinstance(out, Exception):
                raise out
            browser = mock.MagicMock()
            browser.is_connected.return_value = True
            page = _Page([1])
            return browser, mock.MagicMock(), page
        return fake, calls

    def _run(self, fake, log=None):
        from automations.icd_alerts import resume_push as RP
        from automations.applicant_tracker import applicantstream as AS
        with mock.patch.object(BC, "connect", fake), \
             mock.patch.object(RP, "_lucy_pids", return_value=[1]), \
             mock.patch.object(AS.ApplicantStream, "_capture_token",
                               lambda self: None), \
             mock.patch.object(ES, "_chrome_targets",
                               return_value="chrome targets: 1 page"):
            with ES.appstream_here(log=log or (lambda *a: None)) as app:
                return app

    def test_a_hang_is_tried_once_more(self):
        fake, calls = self._connects(TimeoutError("Timeout 180000ms"), "ok")
        self._run(fake)
        self.assertEqual(2, len(calls))

    def test_two_hangs_read_nothing_and_say_what_chrome_had_open(self):
        fake, calls = self._connects(TimeoutError("Timeout 180000ms"))
        with self.assertRaises(RuntimeError) as got:
            self._run(fake)
        said = str(got.exception)
        self.assertIn("nothing replies on it", said)
        self.assertIn("chrome targets", said)
        self.assertIn("Nothing was read", said)
        self.assertEqual(2, len(calls), "it must not retry for ever")

    def test_the_target_count_is_by_type_not_just_pages(self):
        """`_trim_tabs` only ever counted `type == "page"`, so a browser with
        one tab and a pile of extension or worker targets looks tidy to it and
        still hangs the attach. Raf's Mac hangs with one page open."""
        import ast
        import inspect
        src = inspect.getsource(ES._chrome_targets)
        # THE BODY, not the docstring -- which quotes the very phrase this
        # asserts is absent, and so failed on its own explanation.
        fn = ast.parse(src.lstrip()).body[0]
        body = ast.unparse(ast.Module(body=fn.body[1:], type_ignores=[]))
        self.assertIn('type', body)
        self.assertNotIn('== \'page\'', body)
        self.assertNotIn('== "page"', body)


class APageClosedUnderUsReattachesOnce(unittest.TestCase):
    """The third shape of a dropped attach: `is_connected()` and
    `is_closed()` both answer happily and the very next call finds the page
    and the context gone. On the timing it is OUR OWN teardown -- a pass's
    `hold_appstream` exit closes the browser Playwright connected to, and that
    browser is Lucy's real Chrome; the lock frees when that process exits but
    the teardown is still in flight. Raf's box, 2026-12-03: the scheduled pass
    had the Chrome nine minutes earlier and the page was CLOSED and the
    context was CLOSED."""

    class _Dies:
        """Counts fine the second time it is asked, on a second page."""

        def __init__(self, fail_first=True):
            self.asked = 0
            self.fail_first = fail_first

        def __call__(self):
            self.asked += 1
            if self.fail_first and self.asked == 1:
                raise RuntimeError("Target page, context or browser has been closed")
            return 1

    def _run(self, counter, connects=2, log=None):
        from automations.icd_alerts import resume_push as RP
        from automations.applicant_tracker import applicantstream as AS
        made = []

        def page():
            pg = mock.MagicMock()
            pg.is_closed.return_value = False
            pg.url = "https://applicantstream.com/"
            pg.locator.return_value.count.side_effect = counter
            return pg

        def fake(p, url="", log=None):
            made.append(True)
            if len(made) > connects:
                return None, None, None
            browser = mock.MagicMock()
            browser.is_connected.return_value = True
            return browser, mock.MagicMock(), page()

        with mock.patch.object(BC, "connect", fake), \
             mock.patch.object(RP, "_lucy_pids", return_value=[1]), \
             mock.patch.object(BC, "sign_in", return_value=True), \
             mock.patch.object(AS.ApplicantStream, "_capture_token",
                               lambda self: None):
            with ES.appstream_here(log=log or (lambda *a: None)) as app:
                return app, made

    def test_it_attaches_again_and_carries_on(self):
        app, made = self._run(self._Dies())
        self.assertEqual(2, len(made), "it should have attached twice")
        self.assertIsNotNone(app)

    def test_it_says_what_it_is_doing(self):
        said = []
        self._run(self._Dies(),
                  log=lambda *a: said.append(" ".join(str(x) for x in a)))
        self.assertIn("attaching again", " ".join(said))

    def test_a_good_read_attaches_once(self):
        app, made = self._run(self._Dies(fail_first=False))
        self.assertEqual(1, len(made))

    def test_twice_in_a_row_still_reports_the_browser_state(self):
        class _Always:
            def __call__(self):
                raise RuntimeError("Target page, context or browser has been closed")
        with self.assertRaises(RuntimeError) as got:
            self._run(_Always())
        said = str(got.exception)
        self.assertIn("went away mid-read", said)
        self.assertIn("SAME CHROME", said)
