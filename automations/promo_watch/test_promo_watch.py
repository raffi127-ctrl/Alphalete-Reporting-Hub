"""Promo Watch: matching, team math and the never-blank guards. No network, no Slack.

    python -m unittest automations.promo_watch.test_promo_watch
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.promo_watch import render, run
from automations.promo_watch.watches import Watch

W = Watch(key="t", title="Test Watch", owner="OWNER TEST", dm_users=("U1",))
REPS = ["Pat Sample", "Jo Example", "Nobody Here"]       # made-up names: the repo is public

DAY = "12/09/2026"


def _churn(**reps):
    return {"office_total": {}, "reps": reps}


def _cancel(rows, counts):
    return {"days": [DAY], "rows": rows, "grand_total_per_day": {}, "counts": counts}


CHURN = _churn(**{
    "Pat Sample": {"0-30": {"pct": "2.22%", "num": 1.0, "denom": 45.0, "color": "Yellow"},
                             "90": {"pct": "5.26%", "num": 2.0, "denom": 38.0, "color": "Green"}},
    "JO  EXAMPLE": {"0-30": {"pct": "0.00%", "num": 0.0, "denom": 24.0, "color": "Green"}},
    "Someone Else": {"0-30": {"pct": "50.00%", "num": 5.0, "denom": 10.0, "color": "Red"}},
})
WL = _churn(**{
    "Pat Sample": {"30": {"pct": "10.00%", "num": 1.0, "denom": 10.0, "color": "Red"}},
    "Jo Example": {"30": {"pct": "0.00%", "num": 0.0, "denom": 30.0, "color": "Green"}},
})
CANCEL = _cancel(
    [{"owner": "Owner Test", "rep": "Pat Sample", "per_day": {DAY: ("1.6%", "Green")}},
     {"owner": "Owner Test", "rep": "Jo Example", "per_day": {DAY: ("8.8%", "Red")}},
     {"owner": "Owner Test", "rep": "Someone Else", "per_day": {DAY: ("90.0%", "Red")}}],
    {("Owner Test", "Pat Sample"): {DAY: [1.0, 61.0]},
     ("Owner Test", "Jo Example"): {DAY: [3.0, 34.0]},
     ("Owner Test", "Someone Else"): {DAY: [9.0, 10.0]}})


class BuildTest(unittest.TestCase):
    def test_only_watched_reps_in_requested_order(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        self.assertEqual([r["rep"] for r in b["rows"]], REPS)

    def test_names_match_ignoring_case_and_spaces(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        anne = b["rows"][1]
        self.assertEqual(anne["churn"]["0-30"]["denom"], 24.0)

    def test_team_row_sums_counts_never_averages_rates(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        self.assertEqual(b["team"]["cancel"]["pct"], "4.2%")           # 4/95, not avg(1.6, 8.8)
        self.assertEqual(b["team"]["churn"]["0-30"]["pct"], "1.45%")   # 1/69
        self.assertEqual(b["team"]["churn"]["90"]["pct"], "5.26%")     # only Pat has 90
        self.assertNotIn("Someone Else", [r["rep"] for r in b["rows"]])

    def test_wireless_kept_apart_and_summed(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        self.assertEqual(b["rows"][0]["wl"]["30"]["pct"], "10.00%")
        self.assertEqual(b["team"]["wl"]["30"]["pct"], "2.50%")        # 1/40
        self.assertNotIn("30", b["team"]["churn"])                     # NI has no 30 here

    def test_empty_wireless_view_fails(self):
        with self.assertRaises(run.WatchError):
            run.build(W, REPS, CHURN, CANCEL, _churn())

    def test_missing_rep_is_listed_not_fatal(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        self.assertEqual(b["missing"], ["Nobody Here"])
        self.assertIsNone(b["rows"][2]["cancel"])

    def test_no_watched_rep_found_fails(self):
        with self.assertRaises(run.WatchError):
            run.build(W, ["A B", "C D"], CHURN, CANCEL, WL)

    def test_empty_view_fails(self):
        with self.assertRaises(run.WatchError):
            run.build(W, REPS, _churn(), CANCEL, WL)
        with self.assertRaises(run.WatchError):
            run.build(W, REPS, CHURN, _cancel([], {}), WL)

    def test_cancel_rate_from_counts_when_cell_blank(self):
        c = _cancel([{"owner": "T", "rep": "Jo Example", "per_day": {}}],
                    {("T", "Jo Example"): {DAY: [1.0, 4.0]}})
        b = run.build(W, REPS, CHURN, c, WL)
        self.assertEqual(b["rows"][1]["cancel"]["pct"], "25.0%")


class ReadRepsTest(unittest.TestCase):
    def test_names_under_header_in_order_no_blanks_or_repeats(self):
        rows = [["Rep", "", "note"], ["Pat Sample"], [""], ["  Jo   Example "], ["pat sample"], []]
        self.assertEqual(run.read_reps(rows), ["Pat Sample", "Jo Example"])

    def test_header_only_is_an_empty_list(self):
        self.assertEqual(run.read_reps([["Rep"]]), [])

    def test_no_header_is_a_broken_tab(self):
        with self.assertRaises(run.WatchError):
            run.read_reps([["Pat Sample"], ["Jo Example"]])


class RenderTest(unittest.TestCase):
    def test_draws_a_png(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        with tempfile.TemporaryDirectory() as d:
            p = render.render(b, Path(d) / "x.png", dt.date(2026, 12, 9))
            self.assertTrue(p.exists() and p.stat().st_size > 1000)


class SendGuardTest(unittest.TestCase):
    def test_already_sent_today_does_nothing(self):
        import json
        with tempfile.TemporaryDirectory() as d:
            state = Path(d) / "state.json"
            state.write_text(json.dumps({k: dt.date.today().isoformat() for k in run.W.BY_KEY}))
            old = run.STATE
            run.STATE = state
            try:
                self.assertEqual(run.main([]), 0)      # returns before any pull or Slack call
            finally:
                run.STATE = old


class SendLockTest(unittest.TestCase):
    def test_second_holder_is_refused_and_lock_released(self):
        with tempfile.TemporaryDirectory() as d:
            old = run.STATE
            run.STATE = Path(d) / "state.json"
            try:
                with run._send_lock("t") as first:
                    with run._send_lock("t") as second:
                        self.assertTrue(first)
                        self.assertFalse(second)
                with run._send_lock("t") as again:
                    self.assertTrue(again)
            finally:
                run.STATE = old

    def test_stale_lock_is_taken_over(self):
        import os, time
        with tempfile.TemporaryDirectory() as d:
            old = run.STATE
            run.STATE = Path(d) / "state.json"
            try:
                lock = Path(d) / "t.sending"
                lock.write_text("")
                past = time.time() - 4000
                os.utime(lock, (past, past))
                with run._send_lock("t") as got:
                    self.assertTrue(got)
            finally:
                run.STATE = old


if __name__ == "__main__":
    unittest.main()
