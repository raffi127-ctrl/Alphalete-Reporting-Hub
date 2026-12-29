"""A finished day that slips a little is not "still loading", and a board that is
up in every channel is not missing.

Run:  python -m unittest automations.tableau_screenshots.test_small_dip

WHY (Megan 2026-12-29). AT&T Monday held 1,311 for over an hour, all ten boards
were out in all 49 offices, then Tableau read 1,300. Two alerts said the trackers
were not sent and five pieces "didn't land".
"""
from __future__ import annotations

import datetime as dt
import unittest
from unittest import mock

from automations.tableau_screenshots import freshness as fr
from automations.tableau_screenshots import run as run_mod

DAY = dt.date(2026, 12, 29)


def at(*pairs):
    return [["2026-12-29T%s:00" % t, float(v)] for t, v in pairs]


class SmallDipTest(unittest.TestCase):

    def test_the_12_29_dips(self):
        self.assertEqual(1311.0, fr.settled_before_dip(
            at(("06:37", 513), ("11:41", 1311), ("12:50", 1311),
               ("13:08", 1300)), 1300)[0])
        self.assertEqual(1158.0, fr.settled_before_dip(
            at(("06:39", 699), ("11:50", 1158), ("12:53", 1158),
               ("13:10", 1156)), 1156)[0])

    def test_two_small_dips_in_a_row(self):
        self.assertIsNotNone(fr.settled_before_dip(
            at(("11:41", 1311), ("12:50", 1311), ("13:08", 1300),
               ("13:20", 1298)), 1298))

    def test_a_rise_is_still_loading(self):
        self.assertIsNone(fr.settled_before_dip(
            at(("06:37", 513), ("11:41", 1311)), 1311))
        self.assertIsNone(fr.settled_before_dip(
            at(("09:00", 1311), ("10:00", 1311), ("10:20", 1320)), 1320))

    def test_a_dip_after_a_rise_is_not_excused_by_the_older_number(self):
        self.assertIsNone(fr.settled_before_dip(
            at(("09:00", 1311), ("10:00", 1311), ("10:10", 1400),
               ("10:20", 1305)), 1305))

    def test_a_big_drop_must_settle_again(self):
        self.assertIsNone(fr.settled_before_dip(
            at(("09:00", 1311), ("10:00", 1311), ("10:20", 1200)), 1200))

    def test_a_dip_from_a_number_that_never_settled(self):
        self.assertIsNone(fr.settled_before_dip(
            at(("06:37", 513), ("11:41", 1311), ("11:45", 1300)), 1300))

    def test_no_samples(self):
        self.assertIsNone(fr.settled_before_dip([], 5))


class DeliveredTest(unittest.TestCase):

    OWED = {"alphalete": ["att_country", "nds"], "domin8": ["nds"]}

    def _boards(self, have, missed=()):
        with mock.patch.object(run_mod.sp, "tracker_ids_for",
                               side_effect=lambda org, pages: self.OWED[org]):
            return run_mod.delivered_boards(have, list(missed))

    def test_an_org_that_never_gets_a_board_does_not_count_against_it(self):
        self.assertEqual({"att_country", "nds"}, self._boards(
            [("alphalete", {"att_country", "nds"}), ("domin8", {"nds"})]))

    def test_a_board_absent_from_one_channel_is_not_delivered(self):
        self.assertEqual({"nds"}, self._boards(
            [("alphalete", {"nds"}), ("domin8", {"nds"})]))

    def test_a_channel_that_failed_counts_as_absent(self):
        self.assertEqual({"nds"} - {"nds"}, self._boards(
            [("domin8", {"nds"})], missed=["alphalete"]))

    def test_a_delivered_board_is_not_reported_missing(self):
        held = {"att_country": "moved", "nds": "moved"}
        for late in (True, False):
            self.assertEqual({"nds": "moved"}, run_mod.owed_holds(
                held, dict(held), late_only=late, delivered={"att_country"}))


class AlertWordingTest(unittest.TestCase):

    def _head(self, delivered):
        with mock.patch("automations.day_orchestrator.notify.post_alert") as p:
            run_mod._alert_not_sent(DAY, {"att_country": "x moved"},
                                    dry_run=True, delivered=delivered)
        return p.call_args[0]

    def test_missing_boards_still_say_not_sent(self):
        self.assertIn("not sent today", self._head(False)[0])

    def test_posted_boards_never_say_not_sent(self):
        head, lines = self._head(True)
        self.assertIn("posted, but", head)
        self.assertNotIn("did NOT go out", "\n".join(lines))


if __name__ == "__main__":
    unittest.main()
