"""Raf's knocks board stand-in: Lucy 1 posts it only while his own computer
is dark, to his two Slack rooms and nothing else (Megan 2026-12-21).

    python -m unittest automations.gap_alerts.test_eco_cover_standin
"""
import unittest
from unittest import mock

from automations.gap_alerts import config as C


def _keys(offices):
    return [o["key"] for o in offices]


class TheSwitch(unittest.TestCase):
    def test_it_is_on(self):
        self.assertIs(C.ECO_COVER_LIVE, True)


class StandIn(unittest.TestCase):

    def setUp(self):
        C._ECO_DARK.clear()
        self.addCleanup(C._ECO_DARK.clear)
        p = mock.patch.object(C, "this_machine", return_value="Lucy 1")
        p.start()
        self.addCleanup(p.stop)

    def _dark(self, value):
        C._ECO_DARK["v"] = value

    def test_the_real_row_still_says_off(self):
        self.assertIs(C.RAF["enabled"], False)
        self.assertEqual(C.RAF["destinations"], [])

    def test_nothing_runs_for_him_while_the_switch_is_off(self):
        with mock.patch.object(C, "ECO_COVER_LIVE", False):
            self._dark(True)
            self.assertNotIn("rafael", _keys(C.enabled()))

    def test_nothing_runs_for_him_while_his_computer_is_up(self):
        with mock.patch.object(C, "ECO_COVER_LIVE", True):
            self._dark(False)
            self.assertNotIn("rafael", _keys(C.enabled()))

    def test_live_and_dark_posts_the_board_to_his_two_slack_rooms_only(self):
        with mock.patch.object(C, "ECO_COVER_LIVE", True):
            self._dark(True)
            got = [o for o in C.enabled() if o["key"] == "rafael"]
        self.assertEqual(len(got), 1)
        cfg = got[0]
        dests = C.destinations(cfg)
        self.assertEqual([d["kind"] for d in dests], ["slack", "slack"])
        self.assertEqual({d["channel_id"] for d in dests},
                         {"C09JG28CD27", "C068PH3RFSM"})
        self.assertNotIn("floor_text", cfg)        # no under-125 text
        self.assertFalse(cfg.get("leader_tags"))   # no @-tags
        self.assertFalse(C.compares(cfg))          # no Chan line, like his own board
        # a copy: the registry row is untouched
        self.assertIs(C.RAF["enabled"], False)
        self.assertIn("floor_text", C.RAF)

    def test_a_hand_run_naming_him_builds_it_even_with_the_switch_off(self):
        with mock.patch.object(C, "ECO_COVER_LIVE", False):
            self._dark(False)
            self.assertIn("rafael", _keys(C.enabled("rafael")))
            self.assertNotIn("rafael", _keys(C.enabled("calvin")))

    def test_an_unreadable_check_means_his_computer_is_fine(self):
        from automations.alphalete_sales_board import eco_cover
        with mock.patch.object(C, "ECO_COVER_LIVE", True), \
                mock.patch.object(eco_cover, "dark_cached",
                                  side_effect=RuntimeError("quota")):
            self.assertNotIn("rafael", _keys(C.enabled()))


if __name__ == "__main__":
    unittest.main()
