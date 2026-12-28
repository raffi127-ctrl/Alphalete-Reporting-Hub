import datetime as dt
import unittest

from automations.focus_first_to_second import run as R

HEAD = ["id", "office", "Date 1st Rd", "Qualify", "Answer Call", "Booked to 2nd Rd"]
OFF = [["id", "name"], ["nii-teiko", "Nii Teiko"], ["rashad-reed", "Rashad Reed"],
       ["raf3", "Raf Hidalgo 3rd Funnel"], ["joshua-ghorbani", "Joshua Ghorbani"]]


class T(unittest.TestCase):
    def test_counts_land_on_the_sunday_that_ends_the_week(self):
        c = R.weekly_counts([HEAD,
            ["1", "a", "2026-12-21", "Qualify", "Answered", "Booked"],
            ["2", "a", "2026-12-26", "Disqualify - Declined"],
            ["3", "a", "2026-12-28", "Disqualify"]])["a"]
        wk = c[dt.date(2026, 12, 27)]
        self.assertEqual((wk["qualified"], wk["disqualified"], wk["declined"],
                          wk["answered"], wk["booked"]), (1, 0, 1, 1, 1))
        self.assertEqual(c[dt.date(2027, 1, 3)]["disqualified"], 1)

    def test_tabs_match_their_own_office_only(self):
        self.assertEqual(
            R.match_tabs(["Nii Tagoe", "Rashad Reed", "Raf Hidalgo", "Joshua Ghorbani (Vz)",
                          "Rashad Reed - Test Eve", "Marcellus Butler"], OFF),
            {"Nii Tagoe": "nii-teiko", "Rashad Reed": "rashad-reed",
             "Joshua Ghorbani (Vz)": "joshua-ghorbani"})

    def test_existing_block_found_and_half_block_refused(self):
        self.assertIsNone(R.block_rows(["WE SUNDAY", "NOTES"]))
        self.assertEqual(R.block_rows(["x", "NOTES"] + R.BLOCK)["Qualified"], 5)
        with self.assertRaises(LookupError):
            R.block_rows(["NOTES"] + R.BLOCK[:6])

    def test_open_week_is_not_written(self):
        rows = {l: i for i, l in enumerate(R.BLOCK, 24) if l}
        w = {d: R.Counter(qualified=1) for d in (dt.date(2026, 12, 27), dt.date(2027, 1, 3))}
        cells = R.cells_for(rows, {dt.date(2026, 12, 27): 3, dt.date(2027, 1, 3): 4}, w,
                            dt.date(2026, 12, 27))
        self.assertEqual({c for _, c, _ in cells}, {3})
        self.assertEqual(len(cells), 12)


if __name__ == "__main__":
    unittest.main()
