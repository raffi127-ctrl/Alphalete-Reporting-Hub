"""A paused owner is a quiet blank until their sales come back."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.captainship_cancel_rate import captains as C, paused_watch as W

MON = dt.date(2026, 12, 21)
HEAD = ["", "Monday", "RUNNING WEEK TOTALS", "LAST WEEK'S TOTALS"]


def grid(new_internet):
    return [["Fiber - All Units"] + HEAD, ["14", "Nigel Gilbert", "9", "99", "99"],
            ["Fiber - New Internet"] + HEAD,
            ["13", "Someone Else", "8", "80", "80"],
            ["14", "Nigel Gilbert ", "1", str(new_internet), "9"]]


class PausedWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.posts, self.ts = [], "1.0"
        for p in (mock.patch.object(W, "STATE", Path(tmp.name) / "s.json"),
                  mock.patch.object(C, "PAUSED_ICDS", {"nigel gilbert": 5}),
                  mock.patch("builtins.print"),
                  mock.patch("automations.day_orchestrator.notify.post_alert",
                             lambda *a, **k: self.posts.append((a, k)) or self.ts)):
            p.start()
            self.addCleanup(p.stop)

    def test_the_blank_is_expected(self):
        self.assertTrue(C.is_inactive("Nigel Gilbert"))
        self.assertFalse(C.is_inactive("Nigel Marshall"))

    def test_reads_new_internet_not_all_units_or_last_week(self):
        self.assertEqual(W.week_sales(grid(1), "Nigel Gilbert"), 1)
        self.assertIsNone(W.week_sales(grid(1), "Nobody Here"))

    def test_a_slow_week_is_quiet(self):
        self.assertEqual(W.check(MON, grid=grid(4)), [])
        self.assertFalse(self.posts)

    def test_back_posts_once_a_week(self):
        self.assertEqual(W.check(MON, grid=grid(5)), [("Nigel Gilbert", 5)])
        W.check(MON, grid=grid(7))
        self.assertEqual(len(self.posts), 1)
        W.check(MON + dt.timedelta(days=7), grid=grid(6))
        self.assertEqual(len(self.posts), 2)

    def test_a_post_that_failed_is_tried_again(self):
        self.ts = None
        W.check(MON, grid=grid(5))
        W.check(MON, grid=grid(5))
        self.assertEqual(len(self.posts), 2)

    def test_monday_still_reads_the_week_that_closed(self):
        self.assertEqual(W.week_ending(MON), dt.date(2026, 12, 20))
        self.assertEqual(W.week_ending(MON + dt.timedelta(days=1)),
                         dt.date(2026, 12, 27))

    def test_dry_run_never_posts(self):
        W.check(MON, grid=grid(9), dry_run=True)
        self.assertFalse(self.posts)


if __name__ == "__main__":
    unittest.main()
