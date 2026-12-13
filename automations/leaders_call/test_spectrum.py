"""python -m unittest automations.leaders_call.test_spectrum"""
import datetime as dt
import unittest

from automations.leaders_call import spectrum as S
from automations.leaders_call.org_apps import OrgApps

DAYS = ["MON", "TUES", "WED", "THU", "FRI", "SAT", "SUN"]


def _grid(reps):
    """Minimal Sales Board week tab: row 1 day names + Campaign, row 3 '#'
    header with an Apps col per day, rep rows, TOTALS row."""
    top = ["", "", ""]
    hdr = ["", "#", "Rep"]
    for d in DAYS:
        top += [d, ""]
        hdr += ["Apps", "Int"]
    top.append("Campaign")
    hdr.append("")
    g = [top, [""] * len(top), hdr]
    for i, (name, camp, apps) in enumerate(reps, 1):
        row = ["", str(i), name]
        for a in apps:
            row += [str(a), ""]
        row.append(camp)
        g.append(row)
    g.append(["", "", "TOTALS"])
    return g


SUN = dt.date(2026, 11, 29)


class SpectrumTest(unittest.TestCase):
    def setUp(self):
        self.grid = _grid([
            ("Jordan Ruiz", "Spectrum", [2, 2, 2, 2, 2, 1, 0]),          # 11
            ("Nick Whitehead (NC) (Wk 2)", "Spectrum", [1, 1, 2, 2, 2, "X", 0]),  # 8
            ("Ian Rodriguez", "Spectrum", [1, 1, 1, 1, 1, 0, 0]),        # 5
            ("Fiber Guy", "Fiber", [5, 5, 5, 5, 5, 5, 5]),               # not Spectrum
        ])
        self.prev = _grid([("Jordan Ruiz", "Spectrum", [1, 1, 1, 1, 1, 1, 0])])

    def test_threshold_names_owner(self):
        sw = S.from_grids(self.grid, SUN, self.prev)
        self.assertEqual(sw.total, 24)
        self.assertEqual(sw.prev, 6)
        self.assertEqual(sw.rows, [("Jordan Ruiz", "Rafael Hidalgo", 11),
                                   ("Nick Whitehead", "Rafael Hidalgo", 8)])

    def test_cover_gets_spectrum(self):
        oa = OrgApps(week_end=SUN, total=4108, prev=4438,
                     breakdown=[("ATT NDS TEAM", 1963, 2000)])
        S.add_to_org(oa, S.from_grids(self.grid, SUN, self.prev))
        self.assertEqual((oa.total, oa.prev), (4132, 4444))
        self.assertEqual(oa.breakdown[-1], ("Spectrum", 24, 6))
        S.add_to_org(oa, S.from_grids(self.grid, SUN, self.prev))   # idempotent
        self.assertEqual(oa.total, 4132)

    def test_org_board_group_is_swapped_not_added(self):
        oa = OrgApps(week_end=SUN, total=110, prev=95)
        oa.breakdown.append(("Spectrum", 10, 5))
        S.add_to_org(oa, S.from_grids(self.grid, SUN, self.prev))
        self.assertEqual((oa.total, oa.prev), (124, 96))
        self.assertEqual(oa.breakdown, [("Spectrum", 24, 6)])

    def test_no_prior_week(self):
        sw = S.from_grids(self.grid, SUN, None)
        oa = OrgApps(week_end=SUN, total=100, prev=90)
        S.add_to_org(oa, sw)
        self.assertEqual((oa.total, oa.prev), (124, 90))


if __name__ == "__main__":
    unittest.main()
