"""A slow ownerville page costs ONE of the three navigations, not the office.

2026-09-20, #claudecorrections-and-requests: "Colten Wright: weekly pull FAILED
— TimeoutError: Page.goto: Timeout 25000ms exceeded". Both knock pulls already
re-navigated up to three times, but only around a grid that never built: the
`page.goto` sat in front of the try, so a navigation timeout raised past the
loop with every attempt unused and that owner's board came back as a yellow
'could not be captured' box — which holds the captain's whole email (run.py
guard 2).

    python -m unittest automations.weekly_knock_dispositions.test_navigate_retry
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.total_knocks import pull as daily
from automations.weekly_knock_dispositions import pull as weekly


class FakePage:
    """Times out on the first `fail_gotos` navigations, then loads."""

    def __init__(self, fail_gotos=0, grid=True):
        self.fail_gotos = fail_gotos
        self.grid = grid
        self.gotos = 0

    def goto(self, url, **kw):
        self.gotos += 1
        if self.gotos <= self.fail_gotos:
            raise TimeoutError("Page.goto: Timeout 25000ms exceeded")

    def wait_for_selector(self, sel, **kw):
        if not self.grid:
            raise TimeoutError("selector never appeared")

    def locator(self, sel):
        raise RuntimeError("no length picker")      # the caller swallows this

    def wait_for_load_state(self, *a, **kw):
        pass


DAY = dt.date(2026, 9, 19)


class TwoLoadsOfOnePage(unittest.TestCase):
    """Justin Clowdus 2027-01-01: the last try was "interrupted by another
    navigation" to the same page. Stop the old load and pause before asking."""

    def test_the_old_load_is_stopped_before_every_retry(self):
        from automations.shared import ownerville_knocks as office
        for go in (lambda p: daily._navigate(p, "R", "12/31/2026"),
                   lambda p: weekly._navigate_day(p, "R", DAY, verbose=False),
                   lambda p: office.navigate(p, "R", "12/31/2026", log=lambda *_: None)):
            page, seen = FakePage(fail_gotos=2), []
            real = page.goto
            page.goto = lambda url, **kw: (seen.append("goto"), real(url, **kw))
            page.evaluate = lambda js: seen.append("stop")
            page.wait_for_timeout = lambda ms: seen.append("wait")
            go(page)
            self.assertEqual(seen, ["goto", "stop", "wait"] * 2 + ["goto"])


class WeeklyNavigateTests(unittest.TestCase):

    def test_one_slow_load_is_retried_not_fatal(self):
        page = FakePage(fail_gotos=1)
        weekly._navigate_day(page, "RQST", DAY, verbose=False)
        self.assertEqual(page.gotos, 2)

    def test_every_navigation_timing_out_still_raises(self):
        page = FakePage(fail_gotos=3)
        with self.assertRaises(TimeoutError):
            weekly._navigate_day(page, "RQST", DAY, verbose=False)
        self.assertEqual(page.gotos, 3)

    def test_a_stalled_grid_still_falls_through_to_the_scrape(self):
        # Unchanged contract: the page loads, the grid never builds, and the
        # scrape reports it with the live-headers diagnostic.
        page = FakePage(grid=False)
        weekly._navigate_day(page, "RQST", DAY, verbose=False)
        self.assertEqual(page.gotos, 3)


class DailyNavigateTests(unittest.TestCase):

    def test_one_slow_load_is_retried_not_fatal(self):
        page = FakePage(fail_gotos=1)
        daily._navigate(page, "RQST", "09/19/2026")
        self.assertEqual(page.gotos, 2)

    def test_every_navigation_timing_out_still_raises(self):
        page = FakePage(fail_gotos=3)
        with self.assertRaises(TimeoutError):
            daily._navigate(page, "RQST", "09/19/2026")

    def test_a_stalled_grid_still_falls_through_to_the_scrape(self):
        page = FakePage(grid=False)
        daily._navigate(page, "RQST", "09/19/2026")
        self.assertEqual(page.gotos, 3)


class BouncedPage(FakePage):
    """p=89 parked on the Welcome page — Ja Mosley from 2026-10-13."""
    url = "https://v2.ownerville.com/index.cfm?p=2&rqst=R&bounce=990"

    def __init__(self):
        super().__init__(grid=False)


class NotOpenTests(unittest.TestCase):
    """A bounce off Disposition by Rep is a permission, not a stalled grid:
    raise at once with words the captainship capture reads as an access gap."""

    def test_daily_raises_not_open_after_one_navigation(self):
        page = BouncedPage()
        with self.assertRaises(daily.DispositionNotOpen):
            daily._navigate(page, "RQST", "10/17/2026")
        self.assertEqual(page.gotos, 1)

    def test_weekly_raises_not_open_after_one_navigation(self):
        page = BouncedPage()
        with self.assertRaises(daily.DispositionNotOpen):
            weekly._navigate_day(page, "RQST", DAY, verbose=False)
        self.assertEqual(page.gotos, 1)

    def test_not_open_is_still_a_failed_pull_for_other_callers(self):
        self.assertTrue(issubclass(daily.DispositionNotOpen,
                                   daily.KnocksPullFailed))

    def test_captainship_reads_it_as_an_access_gap(self):
        from automations.captainship_drafts import knock_dispo_images as KD
        from automations.captainship_drafts.email_build import NO_DATA_MARK
        e = daily.DispositionNotOpen(daily.NOT_OPEN_MSG)
        self.assertTrue(KD.is_access_gap(e))
        self.assertTrue(KD._owner_error_note(e).startswith(NO_DATA_MARK))

    def test_disposition_page_itself_is_not_a_bounce(self):
        class P:
            url = ("https://v2.ownerville.com/index.cfm?p=89&rqst=R"
                   "&startDate=10/17/2026&endDate=10/17/2026")
        self.assertFalse(daily.bounced_off_dispositions(P()))
        self.assertFalse(daily.bounced_off_dispositions(FakePage()))


if __name__ == "__main__":
    unittest.main()
