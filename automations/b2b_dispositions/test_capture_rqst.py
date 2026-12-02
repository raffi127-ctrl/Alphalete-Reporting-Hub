"""OwnerVille never goes idle, so nothing may wait for it to.

Raf's box answered the ownerville step with

    TimeoutError: Page.goto: Timeout 25000ms exceeded.
      - navigating to "https://v2.ownerville.com/", waiting until "networkidle"

every pass, and it read as "OwnerVille is down from his machine". It was not:
the page had loaded and minted the token, and `capture_rqst` was waiting for a
background connection OwnerVille holds open on purpose. Every other OwnerVille
navigation in this repo already uses `domcontentloaded`
([[reference_ov_signin_stop_is_silent]] is a different fault -- this one never
reached a sign-in at all).
"""
from __future__ import annotations

import pathlib
import re
import unittest
from unittest import mock

from automations.b2b_dispositions import capture as CAP


class _Page:
    def __init__(self, url="", lands_on="", after_waits=0):
        self.url = url
        self._lands_on = lands_on
        self._waits = 0
        self._after = after_waits
        self.gotos = []

    def goto(self, url, **kw):
        self.gotos.append((url, kw))
        if self._after == 0:
            self.url = self._lands_on

    def wait_for_timeout(self, ms):
        self._waits += 1
        if self._waits >= self._after:
            self.url = self._lands_on


TOKEN = "292BC95B-C9D4-21BD-6C0B9829A2EA9A90"
WELCOME = "https://v2.ownerville.com/index.cfm?p=1&rqst=" + TOKEN


class TheTokenRead(unittest.TestCase):

    def test_a_url_that_already_has_one_navigates_nowhere(self):
        page = _Page(url=WELCOME)
        self.assertEqual(TOKEN, CAP.capture_rqst(page))
        self.assertEqual([], page.gotos)

    def test_it_does_not_wait_for_networkidle(self):
        page = _Page(lands_on=WELCOME)
        self.assertEqual(TOKEN, CAP.capture_rqst(page))
        self.assertEqual(1, len(page.gotos))
        self.assertEqual("domcontentloaded", page.gotos[0][1].get("wait_until"))

    def test_a_redirect_still_in_flight_is_waited_for_not_given_up_on(self):
        page = _Page(lands_on=WELCOME, after_waits=3)
        self.assertEqual(TOKEN, CAP.capture_rqst(page))
        self.assertGreaterEqual(page._waits, 3)

    def test_a_session_that_really_is_dead_still_says_so(self):
        page = _Page(lands_on="https://v2.ownerville.com/login.cfm")
        with self.assertRaises(RuntimeError) as got:
            CAP.capture_rqst(page)
        self.assertIn("isn't live", str(got.exception))


class NoShippedOwnervilleNavigationWaitsForIdle(unittest.TestCase):
    """The same mistake is cheap to make again: idle looks like the safer wait.

    SHIPPED FILES ONLY, on purpose. Six Hub-side pulls still ask for idle on
    an OwnerVille URL -- disposition_signup/campaign_scan.py,
    disposition_signup/resolve_office.py,
    focus_office_att/step4_scrape_one_day.py, rashad_metrics/knocks_pull.py,
    total_knocks/pull.py, weekly_knock_dispositions/pull.py -- and they are
    running reports on Lucys with their own timeouts. Fixing somebody else's
    working job while here is how a one-line fix takes down three boards
    ([[feedback_stay_in_scope_on_runners]]). They are written down here so the
    next person knows they were seen and left alone.

    An office box is different: it has one chance per pass and nobody watching.
    """

    ROOT = pathlib.Path(__file__).resolve().parents[2]

    def test_no_shipped_goto_to_ownerville_asks_for_networkidle(self):
        from automations.icd_alerts import package as PKG
        bad = []
        pat = re.compile(
            r"goto\(\s*[^)]*ownerville[^)]*networkidle", re.I | re.S)
        for rel in PKG.AGENT_FILES:
            if not rel.endswith(".py"):
                continue
            path = self.ROOT / rel
            if not path.exists():
                continue
            txt = path.read_text(encoding="utf-8", errors="replace")
            if "ownerville" not in txt.lower():
                continue
            for m in pat.finditer(txt):
                bad.append("%s:%d" % (rel, txt[:m.start()].count("\n") + 1))
        self.assertEqual(
            [], bad,
            "OwnerVille holds a background connection open, so these will "
            "time out on an office box rather than load -- use "
            "wait_until='domcontentloaded': %s" % bad)


if __name__ == "__main__":
    unittest.main()
