"""Raf hears once when his zip numbers are behind Tableau, and once when they're
caught up -- never twice, never an all-clear he wasn't warned about.

    python -m unittest automations.fiber_zip_penetration.test_feed -v
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.fiber_zip_penetration import config, feed
from automations.int_wow_penetration import pull

FRI = dt.date(2026, 12, 4)


class Feed(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "feed_state.json"
        self.sent = []

    def tearDown(self):
        self.tmp.cleanup()

    def send(self, text):
        self.sent.append(text)
        return True

    def run_fill(self, newest, *, ok=True, today=FRI, send=None):
        needs = today - dt.timedelta(days=1)
        v = {"stale": newest < needs, "newest": newest, "needs": needs}
        return feed.after_fill(v, ok, today, send=send or self.send,
                               path=self.state, log=lambda *_: None)

    def fill_office(self, behind):
        v = {"stale": False, "newest": FRI - dt.timedelta(days=1),
             "needs": FRI - dt.timedelta(days=1)}
        return feed.after_fill(v, True, FRI, send=self.send, path=self.state,
                               log=lambda *_: None, office_behind=behind)

    def test_office_level_row_behind_is_refreshed_without_a_dm(self):
        self.fill_office(True)
        self.assertTrue(feed.waiting(FRI, self.state))
        self.fill_office(False)
        self.assertFalse(feed.waiting(FRI, self.state))
        self.assertEqual(self.sent, [])

    def test_office_level_row_does_not_refill_all_day(self):
        for _ in range(feed.OFFICE_TRIES + 1):
            self.fill_office(True)
        self.assertFalse(feed.waiting(FRI, self.state))

    def test_the_12_04_case_warns_then_clears(self):
        """4am: newest Wed 12/2 on Fri 12/4 -> one heads-up. Later the feed
        catches up and the refill lands -> one all-clear."""
        self.assertEqual(self.run_fill(dt.date(2026, 12, 2)), "stale")
        self.assertTrue(feed.waiting(FRI, self.state))
        self.assertIn("Thu 12/3", self.sent[0])
        self.assertIn("through Wed 12/2", self.sent[0])
        self.assertEqual(self.run_fill(dt.date(2026, 12, 3)), "fresh")
        self.assertFalse(feed.waiting(FRI, self.state))
        self.assertIn("through Thu 12/3", self.sent[1])
        self.assertEqual(len(self.sent), 2)

    def test_still_behind_on_the_next_pass_says_nothing_new(self):
        self.run_fill(dt.date(2026, 12, 2))
        self.assertIsNone(self.run_fill(dt.date(2026, 12, 2)))
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(feed.waiting(FRI, self.state))

    def test_a_normal_day_sends_nothing(self):
        self.assertIsNone(self.run_fill(dt.date(2026, 12, 3)))
        self.assertEqual(self.sent, [])
        self.assertFalse(feed.waiting(FRI, self.state))

    def test_no_all_clear_if_the_refill_failed(self):
        self.run_fill(dt.date(2026, 12, 2))
        self.assertIsNone(self.run_fill(dt.date(2026, 12, 3), ok=False))
        self.assertEqual(len(self.sent), 1)
        self.assertTrue(feed.waiting(FRI, self.state))   # the watcher tries again

    def test_yesterdays_wait_does_not_carry_over(self):
        self.run_fill(dt.date(2026, 12, 2))
        sat = FRI + dt.timedelta(days=1)
        self.assertFalse(feed.waiting(sat, self.state))

    def test_dm_switched_off_keeps_waiting_and_sends_no_all_clear(self):
        """NOTIFY_ENABLED off: nothing reaches Raf, but the refresh still runs,
        and with no heads-up there is no 'updated' either."""
        off = lambda _t: False
        self.assertIsNone(self.run_fill(dt.date(2026, 12, 2), send=off))
        self.assertTrue(feed.waiting(FRI, self.state))
        self.assertIsNone(self.run_fill(dt.date(2026, 12, 3), send=self.send))
        self.assertEqual(self.sent, [])
        self.assertFalse(feed.waiting(FRI, self.state))

    def test_bar_matches_the_shared_stale_alert(self):
        """Friday needs Thursday for this view -- what #claudecorrections said."""
        self.assertEqual(feed.needs_for(config.VIEW_URL, pull.WORKSHEET, FRI),
                         dt.date(2026, 12, 3))

    def test_dates_print_without_platform_strftime(self):
        self.assertEqual(feed._day(dt.date(2026, 12, 3)), "Thu 12/3")

    def test_raf_and_eve_are_both_on_the_dm(self):
        self.assertEqual(feed.NOTIFY_USERS, ["U045Z8N0ZQC", "U088E2KJEV8"])


if __name__ == "__main__":
    unittest.main()
