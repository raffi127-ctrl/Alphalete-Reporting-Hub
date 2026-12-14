"""An "office is waiting on you" post closes itself once it is approved.

Megan 2026-12-14: Ryan McSpadden's request sat open on the Lucy 4 screen after
both asks were approved -- a plain post with nothing behind it ever ✅'d it.
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.icd_alerts import post as P


class _Client:
    def __init__(self, fail=None):
        self.reacted, self.fail = [], fail

    def reactions_add(self, channel, timestamp, name):
        if self.fail:
            raise RuntimeError(self.fail)
        self.reacted.append((channel, timestamp, name))


class RequestPostCloses(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "posts.json"
        p = mock.patch.object(P, "REQUEST_POSTS_PATH", self.path)
        p.start(); self.addCleanup(p.stop)
        self.client = _Client()
        import automations.shared.slack_metrics_post as smp
        c = mock.patch.object(smp, "_client", lambda: self.client)
        c.start(); self.addCleanup(c.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def _strict(self, still):
        return mock.patch.object(P, "_strict_waiting", lambda book=None: set(still))

    def test_both_asks_approved_gets_a_tick(self):
        P._remember_request_post("111.1", ["ryan-att:alerts", "ryan-att:knocks"])
        with self._strict([]):
            closed = P._close_approved_posts(set(), send=True, log=lambda *_: None)
        self.assertEqual(closed, ["111.1"])
        self.assertEqual(self.client.reacted, [(P.O.OPS_CHANNEL, "111.1", "white_check_mark")])
        self.assertEqual(P._load_request_posts(), {})

    def test_half_approved_stays_open(self):
        P._remember_request_post("111.1", ["ryan-att:alerts", "ryan-att:knocks"])
        closed = P._close_approved_posts({"ryan-att:knocks"}, send=True,
                                         log=lambda *_: None)
        self.assertEqual(closed, [])
        self.assertEqual(self.client.reacted, [])
        self.assertIn("111.1", P._load_request_posts())

    def test_a_failed_read_closes_nothing(self):
        """pending_requests turns a Sheet error into [] -- that must not read
        as every office approved at once."""
        P._remember_request_post("111.1", ["ryan-att:alerts"])

        def boom(book=None):
            raise RuntimeError("quota")
        with mock.patch.object(P, "_strict_waiting", boom):
            closed = P._close_approved_posts(set(), send=True, log=lambda *_: None)
        self.assertEqual(closed, [])
        self.assertEqual(self.client.reacted, [])
        self.assertIn("111.1", P._load_request_posts())

    def test_strict_read_still_pending_wins(self):
        P._remember_request_post("111.1", ["ryan-att:alerts"])
        with self._strict(["ryan-att:alerts"]):
            closed = P._close_approved_posts(set(), send=True, log=lambda *_: None)
        self.assertEqual(closed, [])
        self.assertIn("111.1", P._load_request_posts())

    def test_dry_run_reacts_to_nothing_and_keeps_it(self):
        P._remember_request_post("111.1", ["ryan-att:alerts"])
        with self._strict([]):
            P._close_approved_posts(set(), send=False, log=lambda *_: None)
        self.assertEqual(self.client.reacted, [])
        self.assertIn("111.1", P._load_request_posts())

    def test_already_ticked_by_hand_counts_as_closed(self):
        P._remember_request_post("111.1", ["ryan-att:alerts"])
        self.client.fail = "already_reacted"
        with self._strict([]):
            closed = P._close_approved_posts(set(), send=True, log=lambda *_: None)
        self.assertEqual(closed, ["111.1"])
        self.assertEqual(P._load_request_posts(), {})

    def test_nothing_remembered_costs_no_read(self):
        def boom(book=None):
            raise AssertionError("read the sheet with nothing to close")
        with mock.patch.object(P, "_strict_waiting", boom):
            self.assertEqual(P._close_approved_posts(set(), send=True,
                                                     log=lambda *_: None), [])

    def test_still_waiting_costs_no_second_read(self):
        P._remember_request_post("111.1", ["ryan-att:alerts"])

        def boom(book=None):
            raise AssertionError("second read on a tick nothing was approved")
        with mock.patch.object(P, "_strict_waiting", boom):
            P._close_approved_posts({"ryan-att:alerts"}, send=True, log=lambda *_: None)

    def test_a_month_old_post_is_let_go_untouched(self):
        old = (dt.datetime.now() - dt.timedelta(days=40)).isoformat(timespec="seconds")
        P._save_request_posts({"111.1": {"asks": ["x:alerts"], "at": old}})
        P._close_approved_posts({"x:alerts"}, send=True, log=lambda *_: None)
        self.assertEqual(self.client.reacted, [])
        self.assertEqual(P._load_request_posts(), {})


class NotifyPendingRemembersItsPost(unittest.TestCase):
    def test_the_post_ts_is_remembered_and_closed_when_approved(self):
        with tempfile.TemporaryDirectory() as d:
            posts = Path(d) / "posts.json"
            enrolled = Path(d) / "enrolled.json"
            req = {"office": "ryan-att", "owner": "Ryan McSpadden", "wanted": "C1"}
            with mock.patch.object(P, "REQUEST_POSTS_PATH", posts), \
                 mock.patch.object(P, "ENROLLED_PATH", enrolled), \
                 mock.patch.object(P, "_campaign_has_alerts", lambda k: True), \
                 mock.patch.object(P, "pending_knocks", lambda book=None: []), \
                 mock.patch.object(P, "_slack", lambda ch, text: "222.2"):
                with mock.patch.object(P, "pending_requests", lambda book=None: [req]):
                    P.notify_pending(send=True, book=object(), log=lambda *_: None)
                self.assertEqual(P._load_request_posts()["222.2"]["asks"],
                                 ["ryan-att:alerts"])
                client = _Client()
                import automations.shared.slack_metrics_post as smp
                with mock.patch.object(P, "pending_requests", lambda book=None: []), \
                     mock.patch.object(P, "_strict_waiting", lambda book=None: set()), \
                     mock.patch.object(smp, "_client", lambda: client):
                    P.notify_pending(send=True, book=object(), log=lambda *_: None)
                self.assertEqual([t for _c, t, _n in client.reacted], ["222.2"])
                self.assertEqual(P._load_request_posts(), {})


if __name__ == "__main__":
    unittest.main()
