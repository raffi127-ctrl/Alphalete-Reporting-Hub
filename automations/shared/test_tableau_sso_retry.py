"""A timed-out Tableau SSO hop gets a second try, not a dead report.

Run:  PYTHONPATH=. .venv/bin/python -m unittest \
          automations.shared.test_tableau_sso_retry

WHY (2026-09-07). captainship_activations failed five times, every time on the
same line and the same message:

    patchright._impl._errors.TimeoutError: Page.goto: Timeout 30000ms exceeded.
      - navigating to "https://v2.ownerville.com/index.cfm?p=81&rqst=...&ssook=1"

6373cfb2 gave both navigations their own 90s budget, which is the right first
move — 30s was a number with no relation to what the hop costs. This is the
other half.

A bigger number alone leaves two holes. The chain can outrun ANY budget while
still having ARRIVED (the redirect ends on Tableau; only the last document is
slow to fire domcontentloaded), and until now the exception decided the outcome
rather than where the page ended up. And a login that times out had no retry at
all, while the download it exists to serve gets three attempts plus a
fresh-login escape hatch — so the report died on a hop that a second try would
very likely have cleared.

Which matters here more than anywhere else: captainship_activations opens EIGHT
back-to-back logins in its PSS phase (one per captain, isolated on purpose so a
Tableau filter can't leak into the next pull), and it never failed on the first
one. It failed on a later hop, after all of phase 1 had already been paid for.

The retry fetches a FRESH rqst: ownerville issues a new token per visit, so
replaying a spent one is a dead hop.
"""
from __future__ import annotations  # Lucy 1 / mini run Python 3.9

import unittest

from automations.shared import tableau_patchright as tp


class FakePage:
    """Records goto() calls. `outcomes` is one entry per SSO-hop goto: either a
    URL to land on, or an exception to raise (after which `url` stays at
    `stalled_url`). Token fetching is stubbed out, so every goto here is a hop."""

    def __init__(self, outcomes, stalled_url="https://v2.ownerville.com/index.cfm"):
        self.outcomes = list(outcomes)
        self.stalled_url = stalled_url
        self.url = stalled_url
        self.hops = []

    def goto(self, url, **kw):
        self.hops.append((url, kw))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            self.url = self.stalled_url
            raise outcome
        self.url = outcome

    def wait_for_timeout(self, ms):
        pass


TABLEAU_HOME = "https://us-east-1.online.tableau.com/#/site/sci/home"


class SsoRetryTest(unittest.TestCase):

    def setUp(self):
        self.tokens = []

        def fake_fetch(page):
            self.tokens.append("TOKEN%d" % len(self.tokens))
            return self.tokens[-1]

        self.addCleanup(setattr, tp, "_fetch_ownerville_sso_token",
                        tp._fetch_ownerville_sso_token)
        tp._fetch_ownerville_sso_token = fake_fetch

    # -- the happy path has to stay exactly what it was ------------------

    def test_clean_goto_onto_tableau_is_one_hop(self):
        page = FakePage([TABLEAU_HOME])
        tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(len(page.hops), 1)
        self.assertEqual(len(self.tokens), 1)

    # -- a clean goto that stops short (lucy-cleanup 2.6.5, 2026-12-01) ----
    # This used to be accepted unjudged. Fleet logs, week to 12/01: every
    # landing on Lucy 1/2/4 (208/76/107) was tableau.com; Lucy 3 stopped on
    # OwnerVille p=2 five times and every view after it hit "Sign in to
    # Tableau Cloud" -- the NDS export read as zero orders.

    def test_a_clean_goto_that_stays_on_ownerville_retries_on_a_fresh_token(self):
        p2 = "https://v2.ownerville.com/index.cfm?p=2&rqst=DA8D4D77"
        page = FakePage([p2, TABLEAU_HOME])
        tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(len(page.hops), 2)
        self.assertEqual(len(self.tokens), 2, "the retry must fetch a NEW rqst")

    def test_never_reaching_tableau_raises_instead_of_pretending(self):
        p2 = "https://v2.ownerville.com/index.cfm?p=2&rqst=DA8D4D77"
        page = FakePage([p2] * tp._SSO_ATTEMPTS)
        with self.assertRaises(RuntimeError) as caught:
            tp._sso_to_tableau(page, verbose=False)
        self.assertIn("never reached Tableau", str(caught.exception))
        self.assertIn("p=2", str(caught.exception))

    def test_p2_bounce_clears_the_lingering_impersonation_then_retries(self):
        # Lucy 3, 12/01: a switching run left the shared session inside an ICD;
        # every hop bounced to p=2 until exitImpersonate was called.
        p2 = "https://v2.ownerville.com/index.cfm?p=2&rqst=DA8D4D77_DBC6"
        page = FakePage([p2, TABLEAU_HOME])
        calls = []

        def evaluate(script, arg=None):
            calls.append((script, arg))
            return {"ok": True}
        page.evaluate = evaluate
        self.addCleanup(setattr, tp, "_OV_LOCK_DEPTH", tp._OV_LOCK_DEPTH)
        tp._OV_LOCK_DEPTH = 1          # this hop holds the session lock alone
        tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(len(page.hops), 2)
        self.assertEqual(len(calls), 1)
        self.assertIn("exitImpersonate", calls[0][0])
        self.assertEqual(calls[0][1], "DA8D4D77_DBC6", "uses the page's own rqst")

    def test_no_clear_when_nested_or_without_the_lock(self):
        # Nested in a caller's ownerville_session() the impersonation may be
        # theirs on purpose; with no lock it may be anybody's.
        p2 = "https://v2.ownerville.com/index.cfm?p=2&rqst=DA8D4D77_DBC6"
        self.addCleanup(setattr, tp, "_OV_LOCK_DEPTH", tp._OV_LOCK_DEPTH)
        for depth in (0, 2):
            tp._OV_LOCK_DEPTH = depth
            page = FakePage([p2, TABLEAU_HOME])
            calls = []
            page.evaluate = lambda script, arg=None: calls.append(arg) or {"ok": True}
            tp._sso_to_tableau(page, verbose=False)
            self.assertEqual(calls, [], "depth %d must not exit anyone's impersonation" % depth)

    def test_only_a_p2_bounce_triggers_the_clear(self):
        self.assertTrue(tp._bounced_by_impersonation(
            "https://v2.ownerville.com/index.cfm?p=2&rqst=X"))
        self.assertTrue(tp._bounced_by_impersonation(
            "https://v2.ownerville.com/index.cfm?p=2&bounce=990&rqst=X"))
        self.assertFalse(tp._bounced_by_impersonation(
            "https://v2.ownerville.com/index.cfm?p=21&rqst=X"))
        self.assertFalse(tp._bounced_by_impersonation(TABLEAU_HOME))

    def test_clear_never_raises(self):
        class Broken:
            url = "https://v2.ownerville.com/index.cfm?p=2&rqst=ABC"
            def evaluate(self, *a, **k):
                raise RuntimeError("page closed")
        self.assertFalse(tp._clear_ov_impersonation(Broken()))

    def test_tableaus_own_signin_error_page_is_not_a_landing(self):
        err = "https://us-east-1.online.tableau.com/#/error/signin/16"
        page = FakePage([err, TABLEAU_HOME])
        tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(len(page.hops), 2)

    def test_the_hop_still_rides_the_90s_budget(self):
        page = FakePage([TABLEAU_HOME])
        tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(page.hops[0][1]["timeout"], tp.SSO_NAV_TIMEOUT_MS)
        self.assertGreater(tp.SSO_NAV_TIMEOUT_MS, 30_000)

    # -- what killed the report on 9/7 ----------------------------------

    def test_a_timeout_that_actually_landed_is_not_fatal(self):
        page = FakePage([tp.PWTimeout("Page.goto: Timeout 90000ms exceeded.")],
                        stalled_url=TABLEAU_HOME)
        tp._sso_to_tableau(page, verbose=False)          # no raise
        self.assertEqual(len(page.hops), 1, "and no wasted second hop")

    def test_a_stalled_hop_retries_once_on_a_fresh_token(self):
        page = FakePage([tp.PWTimeout("Page.goto: Timeout 90000ms exceeded."),
                         TABLEAU_HOME])
        tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(len(page.hops), 2)
        self.assertEqual(len(self.tokens), 2, "the retry must fetch a NEW rqst")
        self.assertIn(self.tokens[1], page.hops[1][0])
        self.assertNotIn(self.tokens[0], page.hops[1][0])

    def test_it_gives_up_after_the_budget_and_names_the_usual_cause(self):
        page = FakePage([tp.PWTimeout("Page.goto: Timeout 90000ms exceeded.")
                         for _ in range(tp._SSO_ATTEMPTS)])
        with self.assertRaises(RuntimeError) as caught:
            tp._sso_to_tableau(page, verbose=False)
        self.assertEqual(len(page.hops), tp._SSO_ATTEMPTS)
        self.assertIn("another run on this machine", str(caught.exception))
        self.assertNotIn("per account", str(caught.exception))
        # The patchright timeout stays reachable as __cause__ — the log tail in
        # the incident post is how these get diagnosed.
        self.assertIsInstance(caught.exception.__cause__, tp.PWTimeout)

    def test_a_missing_token_still_raises_the_old_seed_error(self):
        tp._fetch_ownerville_sso_token = lambda page: None
        page = FakePage([])
        with self.assertRaises(RuntimeError) as caught:
            tp._sso_to_tableau(page, verbose=False)
        self.assertIn("rqst=", str(caught.exception))
        self.assertEqual(page.hops, [], "no hop without a token")


if __name__ == "__main__":       # pragma: no cover
    unittest.main()
