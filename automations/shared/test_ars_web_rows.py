import datetime as dt
import unittest

from automations.shared import ars_web_rows as W


def ars(who, name, day):
    return {"who": who, "name": name, "date": day}


def web(who, name, day, office="x"):
    return {W.WHO: who, W.NAME: name, W.DATE: day, "office": office}


class LearnNames(unittest.TestCase):
    def test_full_name_maps_to_ars_short_name(self):
        a = [ars("Maru", f"Cand {i}", "11/2%d/2026" % i) for i in range(3, 8)]
        w = [web("Maru Soler", f"cand {i}", "2026-11-2%d" % i) for i in range(3, 8)]
        self.assertEqual(W.learn_names(a, w), {"maru soler": "Maru"})

    def test_accent_variants_vote_together(self):
        a = ([ars("Belen", f"C{i}", "11/2%d/2026" % i) for i in range(3, 6)]
             + [ars("Belén", f"C{i}", "11/2%d/2026" % i) for i in range(6, 8)]
             + [ars("Jessica", "C9", "11/29/2026"), ars("Dayra", "C8", "11/28/2026")])
        w = [web("Belen Vazques", f"C{i}", "2026-11-2%d" % i) for i in range(3, 10)]
        self.assertEqual(W.learn_names(a, w), {"belen vazques": "Belen"})

    def test_too_few_matches_keeps_web_name(self):
        a = [ars("Ana", "C1", "11/23/2026")]
        w = [web("Ana Perez", "C1", "2026-11-23")]
        self.assertEqual(W.learn_names(a, w), {})


class Split(unittest.TestCase):
    def test_cutoff(self):
        rows = [{"d": "11/29/2026"}, {"d": "2026-11-30"}, {"d": "46363"}]
        self.assertEqual(W.split(rows, "d", before=True), [rows[0]])
        self.assertEqual(W.split(rows, "d", before=False), [rows[1]])

    def test_rows_from_values_drops_bad_dates(self):
        v = [["id", "office", W.DATE, W.WHO, W.NAME],
             ["1", "a", "2026-12-08", "P F", "M S"], ["2", "a", "46363", "P F", "x"]]
        self.assertEqual([r["id"] for r in W.rows_from_values(v)], ["1"])


class SecondRounds(unittest.TestCase):
    def test_counts_on_2nd_round_date_booked_and_showed(self):
        rows = [
            {W.WHO: "Maru Soler", "office": "nii-teiko", W.DATE2: "2026-12-02",
             W.BOOKED: "Booked", W.SHOWED: "Showed"},
            {W.WHO: "Maru Soler", "office": "nii-teiko", W.DATE2: "2026-12-02",
             W.BOOKED: "Booked", W.SHOWED: "No Show"},
            {W.WHO: "Maru Soler", "office": "nii-teiko", W.DATE2: "2026-12-02",
             W.BOOKED: "Not Booked", W.SHOWED: ""},
            {W.WHO: "Maru Soler", "office": "nii-teiko", W.DATE2: "2026-11-27",
             W.BOOKED: "Booked", W.SHOWED: "Showed"},          # before the cutoff
        ]
        got = W.second_rounds(rows, {"nii-teiko": "Nii Tagoe"}, {"maru soler": "Maru"})
        self.assertEqual(got, {"Nii Tagoe": {dt.date(2026, 12, 2): {"Maru": [2, 1]}}})


class PatchGrid(unittest.TestCase):
    def test_web_rows_keep_the_tabs_date_format(self):
        grid = [[W.DATE, W.WHO, W.NAME],
                ["11/27/2026", "Ana", "Old"],
                ["12/1/2026", "Ana", "Typed"]]
        w = [web("Maru Soler", "Cand", "2026-12-08", office="x")]
        got = W.patch_grid(grid, ["x"], web=w)
        self.assertEqual(got, [grid[0], ["11/27/2026", "Ana", "Old"],
                               ["12/8/2026", "Maru Soler", "Cand"]])


if __name__ == "__main__":
    unittest.main()
