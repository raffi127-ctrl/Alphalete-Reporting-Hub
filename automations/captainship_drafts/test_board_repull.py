"""Half-loaded board = Lucy re-pulls it herself (Megan 2027-01-01).
Offline: the queue, Slack, Sheets and the rebuild are all mocked.

    python -m unittest automations.captainship_drafts.test_board_repull
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.captainship_drafts import auto_send as A
from automations.captainship_drafts import board_repull as R
from automations.captainship_drafts import config
from automations.captainship_drafts import review_gate as rg

DAY = dt.date(2026, 12, 30)
FIBER = next(c for c in config.BY_KEY if config.BY_KEY[c].flavor == "fiber")
B2B = next(c for c in config.BY_KEY if config.BY_KEY[c].flavor == "b2b")
HALF = ["ATT Fiber Team looks half-loaded: 8 on Tuesday vs 220 the Tuesday "
        "before"]


def at(h, m=0):
    return dt.datetime.combine(DAY, dt.time(h, m))


class Request(unittest.TestCase):
    def test_an_hour_apart_and_three_a_day(self):
        q, st = mock.Mock(), {}
        got = [R.request(st, at(h, m), enqueue=q) for h, m in
               ((8, 0), (8, 15), (9, 0), (10, 0), (11, 0))]
        self.assertEqual(got, [True, False, True, True, False])
        self.assertEqual(q.call_count, 3)
        self.assertTrue(q.call_args.kwargs["skip_if_waiting"])
        self.assertEqual(q.call_args.kwargs["machine"], "Lucy 1")

    def test_it_never_gives_the_boards_verdict(self):
        self.assertIn("--no-manifest", R.ARGS)

    def test_a_dead_queue_changes_nothing(self):
        st = {}
        self.assertFalse(R.request(st, at(8),
                                   enqueue=mock.Mock(side_effect=OSError)))
        self.assertEqual(st, {})


class Running(unittest.TestCase):
    ST = {"board_repulls": ["2026-12-30T09:00:00"]}

    def _rows(self, status):
        return lambda: [["2026-12-30T09:00:02-06:00", "rerun", R.ARGS, "x",
                         status]]

    def test_queue_status(self):
        for s, want in (("queued", True), ("running", True), ("done", False),
                        ("failed", False)):
            self.assertEqual(R.running(self.ST, at(9, 10), rows=self._rows(s)),
                             want, s)

    def test_a_pull_the_org_email_asked_for_counts_too(self):
        row = ["2026-12-30T09:00:02-06:00", "rerun",
               R.args_for(["Retail NL"]), "x", "running"]
        self.assertTrue(R.running({}, at(9, 10), rows=lambda: [row]))
        self.assertFalse(R.running({}, at(11), rows=lambda: [row]))  # stuck
        self.assertFalse(R.running({}, at(9), rows=mock.Mock(
            side_effect=OSError)))

    def test_finished_is_the_last_one_we_asked_for(self):
        st = {}
        R.request(st, at(9), args=R.args_for(["Retail NL"]), enqueue=mock.Mock())
        row = ["2026-12-30T09:00:02-06:00", "rerun",
               "org_sales_board --no-manifest --sections "
               "'Retail NL,Retail Internet'", "x", "done"]
        self.assertTrue(R.finished(st, rows=lambda: [row]))
        self.assertFalse(R.finished(st, rows=lambda: [row[:4] + ["failed"]]))
        self.assertFalse(R.finished(
            st, rows=lambda: [["2026-12-30T07:00:00-06:00"] + row[1:]]))

    def test_unknown_waits_but_not_forever(self):
        bad = mock.Mock(side_effect=OSError)
        self.assertTrue(R.running(self.ST, at(9, 10), rows=bad))
        self.assertFalse(R.running(self.ST, at(10, 1), rows=bad))


class Judge(unittest.TestCase):
    def _judge(self, state, short, pulling, keys=(FIBER,)):
        ask = mock.Mock(return_value=pulling)
        with mock.patch.object(A, "_ct_now", lambda: at(9)):
            out = A.judge(DAY, list(keys), state=state,
                          visual=lambda *a, **k: {"issues": []},
                          tableau=lambda d: ({}, {}, []),
                          short=lambda d: short, repulling=ask, verbose=False)
        return out, ask

    def test_no_rebuild_while_the_pull_is_still_writing(self):
        st = {}
        keys = [c for c in config.BY_KEY if config.BY_KEY[c].flavor == "fiber"]
        self._judge(st, HALF, False, keys)
        out, ask = self._judge(st, [], True, keys)
        self.assertEqual(ask.call_count, 1)
        for v in out.values():
            self.assertFalse(v.send)
            self.assertEqual(v.held_reasons(), [A.TABLEAU_WAIT])   # silent
        out, _ = self._judge(st, [], False, keys)
        self.assertIn(A.BOARD_CAUGHT_UP, out[FIBER].fixable)


class Gate(unittest.TestCase):
    """auto_check is where the re-pull is asked for."""

    def _check(self, hour=9, act=True, rebuild=True, stale=None, short=HALF,
               key=FIBER):
        req = mock.Mock(return_value=True)
        with mock.patch.object(A, "_ct_now", lambda: at(hour)), \
                mock.patch.object(A, "load_state", lambda d: {}), \
                mock.patch.object(A, "save_state", lambda *a: None), \
                mock.patch.object(A, "rebuild", lambda *a, **k: 0), \
                mock.patch.object(A, "structural_issues", lambda *a: []), \
                mock.patch.object(A, "eml_sha", lambda *a: "x"), \
                mock.patch.object(rg, "scope_today", lambda *a, **k: (set(), "")), \
                mock.patch.object(rg.wr, "blocking_reports", lambda *a, **k: []), \
                mock.patch.object(rg, "newcomer_check",
                                  lambda *a, **k: ({}, {})), \
                mock.patch.object(R, "request", req), \
                mock.patch.dict(A.judge.__kwdefaults__, {
                    "visual": lambda *a, **k: {"issues": []},
                    "tableau": lambda d: (stale or {}, {}, []),
                    "short": lambda d: short}):
            rg.auto_check(DAY, [config.block_of(key)], set(), act=act,
                          rebuild=rebuild, verbose=False)
        return req.call_count

    def test_short_board_asks(self):
        self.assertEqual(self._check(), 1)

    def test_when_it_must_not(self):
        late = {A.TRACKER_FOR_FLAVOR["fiber"]: "1 day behind"}
        for why, kw in (("complete", {"short": []}),
                        ("other program", {"key": B2B}),
                        ("audit", {"act": False}),
                        ("a build is running", {"rebuild": False}),
                        ("past noon", {"hour": 13}),
                        ("tableau itself is late", {"stale": late})):
            self.assertEqual(self._check(**kw), 0, why)


class Wording(unittest.TestCase):
    MORNING = ["Tableau numbers incomplete: ATT Fiber Team on the board is "
               "under half of the same day last week"]

    def test_heals_itself(self):
        self.assertTrue(A.heals_itself(self.MORNING))
        self.assertFalse(A.heals_itself(
            [self.MORNING[0] + " — still incomplete at 12:00 CT"]))
        self.assertFalse(A.heals_itself(self.MORNING + ["missing section: x"]))
        self.assertFalse(A.heals_itself([]))

    def _alert(self, reasons):
        from automations.shared import incident_thread as it
        with mock.patch.object(it, "open_or_followup") as post, \
                mock.patch.object(A, "_mark_alerted"):
            A.alert_corrections(DAY, {FIBER: ("Fiber — X", reasons,
                                              not A.heals_itself(reasons))})
        return post.call_args.kwargs

    def test_it_still_alerts_at_once_but_asks_for_nobody(self):
        kw = self._alert(self.MORNING)
        self.assertFalse(kw["needs_human"])
        self.assertIn("Nothing to do yet", " ".join(kw["body"]))

    def test_noon_asks_for_a_person(self):
        kw = self._alert([self.MORNING[0] + " — still incomplete at 12:00 CT"])
        self.assertTrue(kw["needs_human"])


if __name__ == "__main__":
    unittest.main()
