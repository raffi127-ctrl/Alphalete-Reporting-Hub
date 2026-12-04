import datetime as dt
import unittest

from automations.first_to_second_below_mark import web_roster

OFFICES = [["id", "name"], ["nii-teiko", "Nii Teiko"], ["andre-burton", "Andre Burton"],
           ["calvin-ribero", "Calvin Ribero"]]
HEAD = ["id", "office", "Date 1st Rd", "1st Round Interviewer", "Full Name"]


class T(unittest.TestCase):
    def test_offices_with_first_rounds_in_window_old_spelling(self):
        rows = [HEAD,
                ["1", "andre-burton", "2026-12-01", "Agustina Gómez", "x"],
                ["2", "andre-burton", "2026-12-02", "Luciana García", "x"],
                ["3", "andre-burton", "2026-12-02", "Luciana García", "x"],
                ["4", "nii-teiko", "2026-11-30", "Owner", "x"],
                ["5", "calvin-ribero", "2026-10-01", "Sara", "x"]]   # outside: dropped
        got = web_roster.build(OFFICES, rows, dt.date(2026, 11, 22), dt.date(2026, 12, 4),
                               names={"nii teiko": "Nii Tagoe"})
        self.assertEqual(got, {"Andre Burton": ["Luciana García", "Agustina Gómez"],
                               "Nii Tagoe": ["Owner"]})

    def test_missing_column_raises(self):
        with self.assertRaises(RuntimeError):
            web_roster.build(OFFICES, [["id", "office"]], dt.date(2026, 11, 22),
                             dt.date(2026, 12, 4), names={})

    def test_names_file_loads(self):
        names = web_roster.load_names()
        self.assertEqual(names.get("nii teiko"), "Nii Tagoe")
        self.assertNotIn("_note", names)


if __name__ == "__main__":
    unittest.main()
