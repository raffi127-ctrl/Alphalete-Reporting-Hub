"""The daily Lucy load check adds up each Lucy's minutes and flags a 2x gap.

  python -m automations.day_orchestrator.test_load_check

3.9-safe. No network: Hub Activity rows are built here.
"""
from __future__ import annotations

import datetime as dt
import unittest

from automations.day_orchestrator import load_check as L

DAY = dt.date(2026, 12, 2)


def _run(rid, machine, start, end, report="r"):
    return [{"RunID": rid, "Report ID": report, "Machine": machine,
             "Started At": "2026-12-02T%s" % start, "Ended At": ""},
            {"RunID": rid, "Report ID": report, "Machine": machine,
             "Started At": "2026-12-02T%s" % start,
             "Ended At": "2026-12-02T%s" % end if end else ""}]


class WhichLucy(unittest.TestCase):
    def test_profile_tag_wins(self):
        self.assertEqual(L.lucy_of("Mac.attlocal.net [Lucy 1]"), "Lucy 1")

    def test_exact_hostname(self):
        self.assertEqual(L.lucy_of("Lucys-Mac-mini.local"), "Lucy 3")
        self.assertEqual(L.lucy_of("Lucys-Mac-mini-2.local"), "Lucy 4")

    def test_never_guessed_from_the_word_lucy(self):
        self.assertIsNone(L.lucy_of("Lucys-Mac-mini-9.local"))
        self.assertIsNone(L.lucy_of("MacBook-Pro-3.local"))   # Megan's laptop


class Minutes(unittest.TestCase):
    def test_sums_finished_runs_per_lucy(self):
        rows = (_run("a", "Lucy 1 x [Lucy 1]", "04:00:00", "04:30:00")
                + _run("b", "Lucys-Mac-mini.local", "05:00:00", "05:10:00")
                + _run("c", "Lucys-Mac-mini.local", "06:00:00", None))   # unfinished
        load = L.minutes_by_lucy(rows, DAY)
        self.assertEqual(load["Lucy 1"], {"minutes": 30.0, "runs": 1})
        self.assertEqual(load["Lucy 3"], {"minutes": 10.0, "runs": 1})

    def test_other_days_and_unknown_boxes_ignored(self):
        rows = _run("a", "MacBook-Pro-3.local", "04:00:00", "05:00:00")
        rows[1]["Started At"] = "2026-12-01T04:00:00"
        self.assertEqual(L.minutes_by_lucy(rows, DAY), {})

    def test_a_hung_run_counts_three_hours_at_most(self):
        rows = _run("a", "Lucys-Mac-mini-2.local", "04:00:00", "23:00:00")
        self.assertEqual(L.minutes_by_lucy(rows, DAY)["Lucy 4"]["minutes"], 180.0)


class Verdict(unittest.TestCase):
    def test_twice_the_work_is_flagged(self):
        v = L.verdict({"Lucy 1": {"minutes": 400.0, "runs": 9},
                       "Lucy 2": {"minutes": 100.0, "runs": 3}})
        self.assertIn("Lucy 1 did 4.0x the work of Lucy 2", v)

    def test_balanced_is_quiet(self):
        self.assertIsNone(L.verdict({"Lucy 1": {"minutes": 150.0, "runs": 1},
                                     "Lucy 2": {"minutes": 100.0, "runs": 1}}))

    def test_a_box_that_ran_nothing_is_not_the_lightest(self):
        lines = L.message({"Lucy 1": {"minutes": 100.0, "runs": 2},
                           "Lucy 2": {"minutes": 90.0, "runs": 2}}, DAY,
                          ["Lucy 1", "Lucy 2", "Lucy 3"])
        self.assertIn("  Lucy 3: nothing ran (down or idle?)", lines)
        self.assertIn("Balanced", lines[-1])


if __name__ == "__main__":
    unittest.main(verbosity=2)
