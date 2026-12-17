"""Daily Focus leaves ICDs Megan marked gone out of its alert (2026-12-16)."""
import logging
import unittest

from automations.recruiting_report import daily_focus as DF
from automations.recruiting_report import marked_gone as MG

LOG = logging.getLogger("test_marked_gone")


class MarkedGoneTest(unittest.TestCase):
    def test_spelling_and_case_do_not_matter(self):
        self.assertTrue(MG.is_gone("Lj Brown"))
        self.assertTrue(MG.is_gone("  LJ   BROWN "))
        self.assertFalse(MG.is_gone("Lj Browning"))
        self.assertFalse(MG.is_gone(""))

    def test_refused_and_marked_gone_is_dropped(self):
        skipped, denied = DF.drop_marked_gone(
            ["Lj Brown", "Joseph Delgado"], ["Lj Brown", "Joseph Delgado"], LOG)
        self.assertEqual(skipped, ["Joseph Delgado"])
        self.assertEqual(denied, ["Joseph Delgado"])

    def test_a_timeout_still_alerts_even_for_a_gone_name(self):
        # Lj Brown skipped for a pull ERROR, not an AppStream refusal: keep it.
        skipped, denied = DF.drop_marked_gone(["Lj Brown"], [], LOG)
        self.assertEqual(skipped, ["Lj Brown"])
        self.assertEqual(denied, [])

    def test_only_gone_names_makes_the_lists_empty(self):
        skipped, denied = DF.drop_marked_gone(
            ["Lj Brown", "Kyle Campas"], ["Lj Brown", "Kyle Campas"], LOG)
        self.assertEqual((skipped, denied), ([], []))

    def test_nothing_gone_leaves_lists_untouched(self):
        s, d = ["A"], ["A"]
        self.assertEqual(DF.drop_marked_gone(s, d, LOG), (s, d))


if __name__ == "__main__":
    unittest.main()
