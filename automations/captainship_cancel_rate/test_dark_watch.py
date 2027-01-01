"""python -m unittest automations.captainship_cancel_rate.test_dark_watch"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from automations.captainship_cancel_rate import captains as C
from automations.captainship_cancel_rate import dark_watch as W

D = [dt.date(2027, 1, d) for d in range(4, 12)]


def dark(*names, tab="Pat"):
    return {tab: {"0-30": list(names), "30-60": list(names)}}


class DarkWatch(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p = mock.patch.object(W, "STATE", Path(tmp.name) / "s" / "w.json")
        p.start()
        self.addCleanup(p.stop)

    def test_one_owner_posts_once_on_the_third_day(self):
        got = [W.worth_a_post(dark("Ana Lopez"), d) for d in D[:5]]
        self.assertEqual(got, [set(), set(), {("Pat", "Ana Lopez")}, set(), set()])

    def test_a_rerun_the_same_day_says_the_same(self):
        for d in D[:2]:
            W.worth_a_post(dark("Ana Lopez"), d)
            self.assertEqual(W.worth_a_post(dark("Ana Lopez"), d), set())
        for _ in range(2):
            self.assertEqual(len(W.worth_a_post(dark("Ana Lopez"), D[2])), 1)

    def test_three_gone_at_once_posts_that_morning_and_only_then(self):
        self.assertEqual(len(W.worth_a_post(dark("A B", "C D", "E F"), D[0])), 3)
        self.assertEqual(W.worth_a_post(dark("A B", "C D", "E F"), D[1]), set())
        self.assertEqual(W.worth_a_post(dark("A B", "C D", "E F"), D[2]), set())

    def test_filling_again_starts_the_count_over(self):
        for d in D[:2]:
            W.worth_a_post(dark("Ana Lopez"), d)
        W.worth_a_post({}, D[2])
        self.assertEqual(W.worth_a_post(dark("Ana Lopez"), D[3]), set())

    def test_a_tab_that_failed_keeps_its_count(self):
        for d in D[:2]:
            W.worth_a_post(dark("Ana Lopez"), d)
        W.worth_a_post({}, D[2], unread=("Pat",))
        self.assertEqual(len(W.worth_a_post(dark("Ana Lopez"), D[3])), 1)


class OffTheCaptainship(unittest.TestCase):
    def test_the_removal_list_is_enough_on_its_own(self):
        with mock.patch.object(C, "INACTIVE_ICDS", {}), \
                mock.patch.object(C, "PAUSED_ICDS", {}), \
                mock.patch("automations.shared.terminated_icds.terminated_lookup",
                           return_value=lambda n: False):
            self.assertTrue(C.blank_is_expected("FRANCISCO CASTILLO", "pat"))
            self.assertTrue(C.blank_is_expected("Jc Pascual", "starr"))
            # off Pat's says nothing about a blank on somebody else's tab
            self.assertFalse(C.blank_is_expected("Francisco Castillo", "wayne"))
            self.assertFalse(C.blank_is_expected("Ana Lopez", "pat"))

    def test_a_terminated_owner_is_expected_anywhere(self):
        with mock.patch("automations.shared.terminated_icds.terminated_lookup",
                        return_value=lambda n: n == "Ana Lopez"):
            self.assertTrue(C.blank_is_expected("Ana Lopez", "pat"))


if __name__ == "__main__":
    unittest.main()
