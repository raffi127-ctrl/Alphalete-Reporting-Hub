"""Held boards are posted once, not twice, at 4:30 AM or at noon.

    python -m unittest automations.tableau_screenshots.test_holds_only
"""
import datetime as dt
import unittest
from unittest import mock

from automations.tableau_screenshots import run as R

DAY = dt.date(2027, 1, 1)


class HoldsOnly(unittest.TestCase):
    def go(self, parts, only=False, passes=()):
        with mock.patch.object(R, "_catch_up_passes", return_value=list(passes)):
            return R.holds_only_until(parts, DAY, only=only)

    def test_only_holds_wait_for_the_last_pass(self):
        self.assertEqual(self.go(["stale:nds"]), "2027-01-01T08:00:00")
        self.assertEqual(self.go(["stale:nds"], passes=[
            ("08:00", "box"), ("08:30", "x"), ("14:00", "y")]),
            "2027-01-01T14:00:00")

    def test_the_last_pass_itself_alerts(self):
        from automations.shared import run_manifest as rm
        until = {"alert_after": self.go(["stale:nds"], passes=[("14:00", "y")])}
        at = lambda h, m: dt.datetime(2027, 1, 1, h, m)
        self.assertTrue(rm.alert_held(until, at(13, 11)))
        self.assertFalse(rm.alert_held(until, at(14, 6)))

    def test_a_real_miss_alerts_now(self):
        self.assertIsNone(self.go(["stale:nds", "tracker:b2b.png"]))
        self.assertIsNone(self.go(["Alphalete"]))
        self.assertIsNone(self.go([]))

    def test_an_only_run_posts_no_hold_so_it_never_waits(self):
        self.assertIsNone(self.go(["stale:nds"], only=True))


class ClosingTheMorningHold(unittest.TestCase):
    def go(self, failed, up, day="2027-01-01"):
        m = {"failed": failed, "run_ts": day + "T04:58:00", "succeeded": ["a"]}
        with mock.patch("automations.shared.run_manifest.read_manifest",
                        return_value=m), \
             mock.patch("automations.shared.run_manifest.write_manifest") as w:
            done = R.close_morning_holds(up, DAY)
        self.assertEqual(done, w.called)
        if done:
            self.assertEqual(w.call_args.args[0], R.REPORT_ID)
            self.assertEqual(w.call_args.kwargs["failed"], [])
        return done

    def test_closed_only_when_every_held_board_is_up(self):
        held = ["stale:nds", "stale:b2b_att_country"]
        self.assertTrue(self.go(held, {"nds", "b2b_att_country", "x"}))
        self.assertFalse(self.go(held, {"nds"}))

    def test_runs_on_a_normal_settle_pass_only(self):
        """--orgs defaults to "all", not to nothing."""
        from types import SimpleNamespace as NS
        for orgs, late, want in (("all", True, True), ("elevate", True, False),
                                 ("all", False, False)):
            with mock.patch.object(R, "close_morning_holds") as c:
                R._clear_morning_holds(NS(orgs=orgs, late_only=late), {"nds"}, DAY)
            self.assertEqual(c.called, want, (orgs, late))

    def test_a_real_miss_or_another_day_is_left_alone(self):
        self.assertFalse(self.go(["stale:nds", "tracker:x"], {"nds", "x"}))
        self.assertFalse(self.go(["stale:nds"], {"nds"}, day="2026-12-31"))
        self.assertFalse(self.go([], {"nds"}))


if __name__ == "__main__":
    unittest.main()
