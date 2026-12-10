"""Promo Watch: matching, team math and the never-blank guards. No network, no Slack.

    python -m unittest automations.promo_watch.test_promo_watch
"""
from __future__ import annotations

import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.promo_watch import history, render, run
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
    def test_draws_three_pngs(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        today = dt.date(2026, 12, 9)
        hist = history.merge([], history.snapshot_rows(b, today), today)
        with tempfile.TemporaryDirectory() as d:
            ps = [render.render_cancel("T", history.ongoing_cancel(CANCEL, REPS), today, Path(d) / "c.png"),
                  render.render_churn("T", "New Internet", history.ongoing_churn(hist, REPS, "New Internet"),
                                      today, Path(d) / "n.png"),
                  render.render_churn("T", "Wireless", history.ongoing_churn(hist, REPS, "Wireless"),
                                      today, Path(d) / "w.png")]
            for p in ps:
                self.assertTrue(p.exists() and p.stat().st_size > 1000)


D9, D8 = dt.date(2026, 12, 9), dt.date(2026, 12, 8)


class HistoryTest(unittest.TestCase):
    def test_snapshot_round_trips_through_the_tab(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        rows = history.snapshot_rows(b, D9)
        back = history.parse_rows(history.to_cells(rows))
        self.assertEqual(len(back), len(rows))
        pat = [h for h in back if h["rep"] == "Pat Sample" and h["product"] == "Wireless"]
        self.assertEqual((pat[0]["period"], pat[0]["num"], pat[0]["denom"], pat[0]["color"]),
                         ("30", 1.0, 10.0, "Red"))

    def test_rerun_same_day_replaces_not_duplicates(self):
        b = run.build(W, REPS, CHURN, CANCEL, WL)
        once = history.merge([], history.snapshot_rows(b, D9), D9)
        twice = history.merge(once, history.snapshot_rows(b, D9), D9)
        self.assertEqual(len(once), len(twice))

    def test_old_days_drop_off(self):
        old = [{"date": D9 - dt.timedelta(days=history.KEEP_DAYS + 1), "product": "Wireless",
                "period": "30", "rep": "Pat Sample", "num": 0.0, "denom": 1.0, "pct": "0.00%", "color": ""}]
        self.assertEqual(history.merge(old, [], D9), [])

    def test_ongoing_churn_days_newest_first_and_team_per_day(self):
        h = [{"date": D9, "product": "New Internet", "period": "0-30", "rep": "Pat Sample",
              "num": 1.0, "denom": 10.0, "pct": "10.00%", "color": "Red"},
             {"date": D9, "product": "New Internet", "period": "0-30", "rep": "Jo Example",
              "num": 0.0, "denom": 30.0, "pct": "0.00%", "color": "Green"},
             {"date": D8, "product": "New Internet", "period": "0-30", "rep": "pat  sample",
              "num": 0.0, "denom": 9.0, "pct": "0.00%", "color": "Green"},
             {"date": D9, "product": "New Internet", "period": "0-30", "rep": "Not Watched",
              "num": 9.0, "denom": 9.0, "pct": "100.00%", "color": "Red"}]
        o = history.ongoing_churn(h, REPS, "New Internet")
        self.assertEqual(o["days"], [D9, D8])
        self.assertEqual(o["first_day"], D8)
        blk = o["periods"]["0-30"]
        self.assertEqual(blk["team"][D9]["pct"], "2.50%")              # 1/40, not avg
        self.assertEqual(blk["rows"][0]["cells"][D8]["pct"], "0.00%")  # name matched loosely
        self.assertNotIn(D8, blk["rows"][1]["cells"])                  # Jo had no row on 12/8

    def test_ongoing_cancel_seven_days_team_from_counts(self):
        c = _cancel([{"owner": "O", "rep": "Pat Sample", "per_day": {DAY: ("10.0%", "Red"),
                                                                       "12/08/2026": ("5.0%", "Green")}},
                     {"owner": "O", "rep": "Jo Example", "per_day": {DAY: ("0.0%", "Green")}}],
                    {("O", "Pat Sample"): {DAY: [1.0, 10.0], "12/08/2026": [1.0, 20.0]},
                     ("O", "Jo Example"): {DAY: [0.0, 30.0]}})
        c["days"] = [DAY, "12/08/2026"]
        o = history.ongoing_cancel(c, REPS)
        self.assertEqual(o["days"], [D9, D8])
        self.assertEqual(o["team"][D9]["pct"], "2.5%")                  # 1/40
        self.assertEqual(o["team"][D8]["pct"], "5.0%")                  # 1/20
        self.assertEqual(o["rows"][2]["cells"], {})                     # Nobody Here

    def test_ongoing_cancel_drops_a_newest_day_that_only_repeats_yesterday(self):
        c = _cancel([{"owner": "O", "rep": "Pat Sample", "per_day": {DAY: ("10.0%", ""),
                                                                       "12/08/2026": ("10.0%", "")}}],
                    {("O", "Pat Sample"): {DAY: [1.0, 10.0], "12/08/2026": [1.0, 10.0]}})
        c["days"] = [DAY, "12/08/2026"]
        self.assertEqual(history.ongoing_cancel(c, REPS)["days"], [D8])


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
