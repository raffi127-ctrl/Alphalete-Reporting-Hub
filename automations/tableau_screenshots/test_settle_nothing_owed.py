"""A settle pass with nothing left to post finishes without the slow part.

12/8 and twice on 12/14: every channel already had every board, and the 2pm
pass was killed at 45 minutes anyway. Runs main() with everything faked.

    python -m unittest automations.tableau_screenshots.test_settle_nothing_owed
"""
import unittest
from unittest import mock

from automations.shared import run_manifest as rm
from automations.tableau_screenshots import freshness as fr, run as R, \
    slack_post as sp


class NothingOwed(unittest.TestCase):
    def go(self, delivered, behind=None):
        class Reached(Exception):
            pass
        with mock.patch.object(fr, "read_held", return_value={"nds": "x"}), \
             mock.patch.object(fr, "stale_boards",
                               return_value=(behind or {}, {})) as measured, \
             mock.patch("automations.shared.incident_thread.resolve_if_open"), \
             mock.patch.object(R.pages_mod, "mark_late"), \
             mock.patch.object(R, "_select",
                               return_value=[{"id": "nds", "title": "NDS"}]), \
             mock.patch.object(sp, "already_delivered",
                               return_value=delivered), \
             mock.patch.object(R, "_reusable", side_effect=Reached), \
             mock.patch.object(R, "_clear_morning_holds") as clear, \
             mock.patch.object(R, "_queue_headcount_refill") as heads, \
             mock.patch.object(R, "_queue_tracker_texts") as texts, \
             mock.patch.object(rm, "write_manifest") as wrote:
            try:
                rc = R.main(["--settle", "--text-trackers"])
            except Reached:
                rc = "full run"
        self.assertTrue(measured.called)          # never skipped
        return rc, wrote, clear, heads, texts

    def test_all_up_ends_clean_and_still_hands_off(self):
        rc, wrote, clear, heads, texts = self.go(True)
        self.assertEqual(rc, 0)
        self.assertEqual(wrote.call_args.args[0], R.SETTLE_REPORT_ID)
        self.assertTrue(wrote.call_args.kwargs["ok"])
        self.assertTrue(clear.called and heads.called and texts.called)

    def test_anything_missing_takes_the_full_run(self):
        rc, wrote, *_ = self.go(False)
        self.assertEqual(rc, "full run")
        self.assertFalse(wrote.called)

    def test_numbers_that_moved_take_the_full_run(self):
        self.assertEqual(self.go(True, behind={"nds": "grew"})[0], "full run")


if __name__ == "__main__":
    unittest.main()
