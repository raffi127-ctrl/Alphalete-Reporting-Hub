"""Held boards are posted once, not twice (2027-01-01, 4:30 and 4:58).

    python -m unittest automations.tableau_screenshots.test_holds_only
"""
import datetime as dt
import unittest
from unittest import mock

from automations.tableau_screenshots import run as R

DAY = dt.date(2027, 1, 1)


class HoldsOnly(unittest.TestCase):
    def go(self, parts, late=False, passes=()):
        with mock.patch.object(R, "_catch_up_passes", return_value=list(passes)):
            return R.holds_only_until(parts, late, DAY)

    def test_only_holds_wait_for_the_catch_up(self):
        self.assertEqual(self.go(["stale:nds"]), "2027-01-01T08:00:00")
        self.assertEqual(self.go(["stale:nds"], passes=[("08:30", "x")]),
                         "2027-01-01T08:30:00")

    def test_a_real_miss_alerts_now(self):
        self.assertIsNone(self.go(["stale:nds", "tracker:b2b.png"]))
        self.assertIsNone(self.go(["Alphalete"]))
        self.assertIsNone(self.go([]))

    def test_the_catch_up_itself_never_waits(self):
        self.assertIsNone(self.go(["stale:nds"], late=True))


if __name__ == "__main__":
    unittest.main()
