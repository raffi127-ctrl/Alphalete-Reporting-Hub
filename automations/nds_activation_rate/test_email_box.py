"""python -m unittest automations.nds_activation_rate.test_email_box"""
import tempfile
import unittest
from pathlib import Path

from automations.nds_activation_rate import email_box, sheet

H = sheet.LOG_HEADER
GRID = [H,
        ["2026-12-07", "Khalil", "(Captainship)", "Total", "80.00%", "81.00%", "84.00%"],
        ["2026-12-07", "Khalil", "Ann Owner", "Total", "90.00%", "", "70.00%"],
        ["2026-12-07", "Khalil", "Ann Owner", "Rep One", "99.00%", "", ""],
        ["2026-12-08", "Khalil", "(Captainship)", "Total", "82.50%", "81.00%", "85.00%"],
        ["2026-12-08", "Khalil", "Ann Owner", "Total", "75.00%", "", "88.00%"],
        ["2026-12-08", "Khalil", "Bob Owner", "Total", "95.00%", "60.00%", ""],
        ["2026-12-08", "Colten", "Cy Owner", "Total", "10.00%", "", ""]]


class BoxesFor(unittest.TestCase):
    def test_owner_rows_only_newest_first(self):
        b = email_box.boxes_for(GRID, "Khalil")
        self.assertEqual(sorted(b), ["10-19", "20-29", "30-60"])
        d = b["10-19"]["data"]
        self.assertEqual(d["dates"], ["Tue 12/8/26", "Mon 12/7/26"])
        self.assertEqual(d["avg"], ["82.5%", "80.0%"])
        # owners only (no 'Rep One'), best today first; other captains out
        self.assertEqual([r[0] for r in d["reps"]], ["Bob Owner", "Ann Owner"])
        self.assertEqual(d["reps"][1][2], ["75.0%", "90.0%"])

    def test_fiber_cutoff_colours(self):
        color = email_box.boxes_for(GRID, "Khalil")["30-60"]["color"]
        self.assertEqual(color("85.0%"), email_box._rgb(sheet.GREEN))
        self.assertEqual(color("80.0%"), email_box._rgb(sheet.RED))
        self.assertIsNone(color(""))

    def test_unknown_captain_is_empty(self):
        self.assertEqual(email_box.boxes_for(GRID, "Nobody"), {})

    def test_renders_png(self):
        from automations.captainship_drafts import daily_box_render
        sec = email_box.boxes_for(GRID, "Khalil")["10-19"]
        with tempfile.TemporaryDirectory() as tmp:
            out = daily_box_render.render_box(
                None, sec, "10-19 DAY ACTIVATION RATE", Path(tmp) / "x.png")
            self.assertTrue(out.exists())


if __name__ == "__main__":
    unittest.main()
