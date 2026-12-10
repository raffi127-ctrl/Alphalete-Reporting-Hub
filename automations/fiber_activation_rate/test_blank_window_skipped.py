"""A window with no rate on any row on any day is never posted (all dashes).

Vincent Dodson's first day (2026-12-10) posted an Activation Rate 30-60 day
board that was dashes from end to end: his office is too new to have one.
Megan: "nothing we post should be blank".

    python -m unittest automations.fiber_activation_rate.test_blank_window_skipped
"""
import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.fiber_activation_rate import run, slack_board

H = ["Captain's Bonus Teams", "ICD Owner Name (rep)", "Rep Name",
     "Rolling 4 Weeks", "30-60 day New Internet activation rate"]
# A new office: 0-30 has rates, 30-60 has none anywhere.
NEW_OFFICE = [H,
              ["Raf's Team", "Vincent Dodson", "Total", "100.0%", ""],
              ["", "", "NOLAN QUIGLEY", "100.0%", ""]]


def _grid(rows):
    return [run.LOG_HEADER] + run.log_rows(dt.date(2026, 12, 10), run.parse(rows))


class BlankWindowTest(unittest.TestCase):
    def test_window_has_data(self):
        _owner, reps = slack_board.load_owner(_grid(NEW_OFFICE), "Vincent Dodson")
        days = slack_board.last_days(reps)
        self.assertTrue(slack_board.window_has_data("0-30", days, reps))
        self.assertFalse(slack_board.window_has_data("30-60", days, reps))

    def test_only_the_window_with_numbers_is_drawn(self):
        drawn = []

        def fake_render(_html, path):
            drawn.append(Path(path).name)
            return path

        with mock.patch.object(slack_board, "render_png", fake_render), \
                mock.patch("automations.focus_office_att.aliases.load_aliases",
                           return_value={}):
            rc = slack_board.run("Vincent Dodson", sandbox=True, dry_run=True,
                                 grid=_grid(NEW_OFFICE), out_dir=Path("/tmp"))
        self.assertEqual(rc, 0)
        self.assertEqual(len(drawn), 1)
        self.assertIn("0-30", drawn[0])

    def test_no_window_with_numbers_draws_nothing(self):
        rows = [H, ["Raf's Team", "Vincent Dodson", "Total", "", ""],
                ["", "", "NOLAN QUIGLEY", "0.0%", ""]]
        drawn = []
        with mock.patch.object(slack_board, "render_png",
                               lambda h, p: drawn.append(p) or p), \
                mock.patch("automations.focus_office_att.aliases.load_aliases",
                           return_value={}):
            slack_board.run("Vincent Dodson", sandbox=True, dry_run=True,
                            grid=_grid(rows), out_dir=Path("/tmp"))
        # 0.0% is a real number (a rep at zero), so 0-30 still draws; 30-60 never
        self.assertEqual(len(drawn), 1)


if __name__ == "__main__":
    unittest.main()
