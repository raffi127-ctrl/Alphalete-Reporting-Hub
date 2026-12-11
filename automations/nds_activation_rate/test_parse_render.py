"""Parse + render, offline. Rows copied from the custom view's real export
(Lucy 1, 2026-11-10).

    python -m unittest automations.nds_activation_rate.test_parse_render
"""
import datetime as dt
import unittest

from automations.nds_activation_rate import pull, sheet

HEADER = ["Owner Name", "Rep Name. ", "New/Port Trailing Act. Rate (10-19 Days)",
          "New/Port Trailing Act. Rate (20-29 Days)",
          "New/Port Trailing Act. Rate (30-60 Days)", ".", "0-30 Day Churn % ",
          "30 Day Churn %", "60 Day Churn %", "90 Day Churn %"]
ROWS = [HEADER,
        ["Grand Total", "Total", "70.3%", "77.8%", "78.6%", "", "3.9%", "", "", ""],
        ["Abdallah Ghousheh", "Total", "91.5%", "94.9%", "80.7%", "", "", "", "", ""],
        ["Abdallah Ghousheh", "Abdallah Ghousheh", "85.7%", "100.0%", "80.0%", "", "", "", "", ""],
        ["Abdallah Ghousheh", "Abdullah Alshawbaki", "", "", "", "", "", "", "", ""],
        ["Abdallah Ghousheh", "Andrew Couch", "", "", "100.0%", "", "", "", "", ""],
        ["", "Ali Alsarag", "71.4%", "75.0%", "75.0%", "", "", "", "", ""],
        ["Aaron Nimako", "Total", "", "", "", "", "", "", "", ""]]


class OwnersWithNoCaptain(unittest.TestCase):
    """Picked by name out of the whole view (the Owner Name URL filter never
    worked: Aiden Atoori had no row from 2026-11-11 to 12-11)."""

    WHOLE = ROWS + [
        ["Aiden Atoori", "Total", "60.0%", "70.0%", "80.0%", "", "", "", "", ""],
        ["Aiden Atoori", "Sam Rep", "50.0%", "", "", "", "", "", "", ""],
        ["BETHANY/ALEX JUN/HABERLACH\n[Westminster, CA]", "Total", "61.0%", "", "", "", "", "", "", ""],
        ["", "Pat Rep", "40.0%", "", "", "", "", "", "", ""]]

    def test_found_by_its_own_name(self):
        got = pull.pick_owner(pull.parse(self.WHOLE), "Aiden Atoori")
        self.assertEqual(list(got["owners"]), ["Aiden Atoori"])
        self.assertEqual(got["owners"]["Aiden Atoori"]["total"]["10-19"], "60.0%")
        self.assertIn("Sam Rep", got["owners"]["Aiden Atoori"]["reps"])

    def test_found_by_tableaus_spelling_and_logged_under_ours(self):
        got = pull.pick_owner(pull.parse(self.WHOLE), "Alex Haberlach",
                              {"alex haberlach", "bethany/alex jun/haberlach"})
        self.assertEqual(list(got["owners"]), ["Alex Haberlach"])
        self.assertIn("Pat Rep", got["owners"]["Alex Haberlach"]["reps"])
        rows = [r for r in sheet.log_rows(dt.date(2026, 12, 11), sheet.NO_CAPTAIN, got)
                if r[2] != sheet.CAPTAINSHIP]
        self.assertEqual({r[2] for r in rows}, {"Alex Haberlach"})
        self.assertEqual({r[1] for r in rows}, {sheet.NO_CAPTAIN})

    def test_not_in_the_view_is_none_not_someone_else(self):
        self.assertIsNone(pull.pick_owner(pull.parse(self.WHOLE), "Alex Haberlach"))

    def test_two_matches_is_an_error(self):
        with self.assertRaises(RuntimeError):
            pull.pick_owner(pull.parse(self.WHOLE), "Aiden Atoori",
                            {"aiden atoori", "aaron nimako"})

    def test_both_are_on_the_list(self):
        from automations.nds_activation_rate import run
        self.assertIn("Aiden Atoori", run.SOLO_OWNERS)
        self.assertIn("Alex Haberlach", run.SOLO_OWNERS)


class ParseRender(unittest.TestCase):
    def test_parse(self):
        d = pull.parse(ROWS)
        self.assertEqual(d["avg"]["10-19"], "70.3%")
        ag = d["owners"]["Abdallah Ghousheh"]
        self.assertEqual(ag["total"]["30-60"], "80.7%")
        # blank owner cell = same owner as the row above
        self.assertEqual(ag["reps"]["Ali Alsarag"]["10-19"], "71.4%")
        self.assertIn("Aaron Nimako", d["owners"])

    def test_missing_rep_column_is_loud(self):
        bad = [[h for h in HEADER if not h.startswith("Rep")]]
        with self.assertRaises(RuntimeError):
            pull.parse(bad)

    def test_log_and_render(self):
        d = pull.parse(ROWS)
        day = dt.date(2026, 11, 10)
        new = sheet.log_rows(day, "Khalil", d)
        reps = [r[3] for r in new]
        self.assertNotIn("Abdullah Alshawbaki", reps)       # no number anywhere
        grid = [sheet.LOG_HEADER] + new
        rows, kinds, n_days = sheet.render("Khalil", "Khalil Mansour", grid,
                                           list(d["owners"]))
        self.assertEqual(n_days, 1)
        flat = [r[:3] for r in rows]
        self.assertIn(["ACTIVATION 10-19 DAYS", "Rep", "Tue 11/10/26"], flat)
        self.assertIn(["Captainship Avg", "", "70.3%"], flat)
        self.assertIn(["Abdallah Ghousheh", "Owner total", "91.5%"], flat)
        # Andrew Couch only has 30-60: absent from the 10-19 box, present in 30-60
        b1019 = rows[rows.index(["ACTIVATION 10-19 DAYS", "Rep", "Tue 11/10/26"]):
                     rows.index(["ACTIVATION 20-29 DAYS", "Rep", "Tue 11/10/26"])]
        self.assertNotIn("   Andrew Couch", [r[1] for r in b1019 if len(r) > 1])
        self.assertIn(["", "   Andrew Couch", "100.0%"],
                      [r[:3] for r in rows[rows.index(
                          ["ACTIVATION 30-60 DAYS", "Rep", "Tue 11/10/26"]):]])


if __name__ == "__main__":
    unittest.main()
