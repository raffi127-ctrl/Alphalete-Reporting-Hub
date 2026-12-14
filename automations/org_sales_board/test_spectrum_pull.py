"""Spectrum on the ORG board: days Charter has not published stay blank, and a
week that closed short is corrected on both boards by the same amount."""
import datetime as dt
import unittest
from types import SimpleNamespace
from unittest import mock

from automations.org_sales_board import fill_section as fs, spectrum_pull as sp

SUN = dt.date(2026, 12, 13)
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
HDR = DAYS + ["RUNNING WEEK TOTALS", "LAST WEEK'S TOTALS", "PREVIOUS WEEK'S TOTALS", "Org Head"]
WES = ["WE 12.13", "WE 12.06", "WE 11.29", "WE 11.22"]


def boards():
    org = [["", "ALPHALETE ORG"], ["ALPHALETE ORG", ""] + WES,
           ["ALL TOTALS", "", "=x", 100, 90, 80], ["Raf Org", "", "=x", 60, 50, 40],
           ["Spectrum"], [1, sp.ICD, "=x", 5, 0, 0], ["TOTALS", "", "=x", 5, 0, 0],
           ["Retail NL", ""] + HDR,
           ["Spectrum", ""] + HDR, ["", ""] + [str(d) for d in range(7, 14)],
           [1, sp.ICD, "", "", "", "", "", "", "", "=s", 5, 0, "Raf"],
           ["Totals", ""] + ["=s"] * 8 + [5, 0],
           ["Last Week", "", 5, 0, 0, 0, 0, 0, 0, 5, 0, 0],
           ["Prior Week", ""] + [0] * 10, ["2 Weeks Prior", ""] + [0] * 10,
           ["3 Weeks Prior", ""] + [0] * 8]
    delta = ["All Units - All Campaigns", "", "Total for week", "", ""]
    sub = ["", "", "Total this week", "Last week", "Delta"]
    raf = [1, sp.ICD, "=", "=", "="]
    for d in DAYS:
        delta += [d, "", ""]
        sub += ["This week", "Last week", "Delta"]
        raf += ["=", 10, "="]
    ac = [["AT&T FIBER TEAM", ""] + WES, [1, sp.ICD, "=x", 70, 60, 50],
          ["TOTALS", "", "=x", 100, 90, 80],
          ["All Units", ""] + HDR, ["", ""] + [str(d) for d in range(7, 14)],
          [1, sp.ICD] + [""] * 7 + ["=s", 70, 60],
          ["Totals", ""] + ["=s"] * 8 + [100, 90],
          ["WE 12.6", "", 15, 15, 14, 14, 14, 14, 14, 100, 90, 80],
          ["WE 11.29", "", 90, 0, 0, 0, 0, 0, 0, 90, 80, 70],
          ["WE 11.22", "", 80, 0, 0, 0, 0, 0, 0, 80, 70, 60],
          delta, sub, raf]
    return org, ac


class Closed(unittest.TestCase):
    days = {dt.date(2026, 11, 30): 5, dt.date(2026, 12, 5): 7}

    def plan(self, days=None, through=dt.date(2026, 12, 6)):
        org, ac = boards()
        return sp.plan_closed(org, ac, days or self.days, through, SUN, lambda *_: None)

    def test_late_saturday_moves_every_cell_on_both_boards(self):
        c = self.plan()
        want = {("org", 13, 8): 7, ("org", 13, 10): 12, ("org", 6, 4): 12,
                ("org", 7, 4): 12, ("org", 3, 4): 107, ("org", 4, 4): 67,
                ("org", 11, 11): 12, ("org", 12, 11): 12,
                ("ac", 2, 4): 77, ("ac", 3, 4): 107, ("ac", 6, 11): 77,
                ("ac", 7, 11): 107, ("ac", 8, 8): 21, ("ac", 8, 10): 107,
                ("ac", 13, 22): 17}
        for k, v in want.items():
            self.assertEqual(c.get(k), v, k)

    def test_unpublished_day_is_left_alone(self):
        self.assertFalse(self.plan({dt.date(2026, 11, 30): 5}, dt.date(2026, 12, 1)))

    def test_short_pull_writes_nothing(self):
        with self.assertRaises(ValueError):
            self.plan({dt.date(2026, 12, 1): 1})

    def test_source_switch_may_go_down_when_told_to(self):
        org, ac = boards()
        c = sp.plan_closed(org, ac, {dt.date(2026, 12, 1): 1}, dt.date(2026, 12, 6),
                           SUN, lambda *_: None, allow_drop=True)
        self.assertEqual((c["org", 13, 10], c["ac", 3, 4]), (1, 96))

    def test_boards_on_different_weeks(self):
        org, ac = boards()
        ac[0][2] = "WE 12.06"
        self.assertEqual(sp.plan_closed(org, ac, self.days, dt.date(2026, 12, 6),
                                        SUN, lambda *_: None), {})


class Fill(unittest.TestCase):
    def test_unpublished_days_blank_quiet_published_day_zero(self):
        org, _ = boards()
        grid = [[str(x) for x in r] for r in org]
        pull = sp.to_board_pull({dt.date(2026, 12, 7): 29, dt.date(2026, 12, 9): 32},
                                dt.date(2026, 12, 9))
        plan = fs.plan_section_fill(grid, fs.SectionSpec("Spectrum", "Lines"),
                                    pull, raw_aliases={}, today=SUN)
        got = {u["range"]: u["values"][0][0] for u in plan.updates}
        self.assertEqual([got.get(f"{c}11") for c in "CDEFGHI"],
                         [29, 0, 32, "", "", "", ""])

    def test_every_line_counts(self):
        ln = lambda t, s: {"Sale Date": "12/9/2026", "Product Type": t, "Status": s}
        self.assertEqual(sp.count([ln("Internet", "Canceled"), ln("Add-On", "Pending")]),
                         ({dt.date(2026, 12, 9): 2}, dt.date(2026, 12, 9)))


class Board(unittest.TestCase):
    def grids(self, newest):
        from automations.spectrum_form_audit import audit as A
        wk = {SUN: newest, SUN - dt.timedelta(days=7): {"Cy": {dt.date(2026, 12, 6): 4}}}
        return mock.patch.object(A, "read_board",
                                 side_effect=lambda g, we: SimpleNamespace(apps=wk[we]))

    def test_apps_summed_by_day(self):
        d = dt.date(2026, 12, 7)
        with self.grids({"Ann (NC)": {d: 2}, "Bo": {d: 1}}):
            self.assertEqual(sp.count_board({SUN: [], SUN - dt.timedelta(days=7): []}),
                             {d: 3, dt.date(2026, 12, 6): 4})

    def test_no_spectrum_rep_this_week_is_an_error_not_a_zero(self):
        with self.grids({}), self.assertRaises(ValueError):
            sp.count_board({SUN: [], SUN - dt.timedelta(days=7): []})


class Extras(unittest.TestCase):
    def test_only_the_board_email_gets_them(self):
        from automations.org_sales_board import screenshot_email as se
        from automations.shared import contacts_auth
        with mock.patch.object(se, "resolve_distro", return_value=["a@x.com"]), \
                mock.patch.object(contacts_auth, "expand_groups",
                                  return_value=(["A@x.com", "b@x.com"], [])), \
                mock.patch.object(se, "_DISTRO_CACHE", se.Path(self.tmp.name) / "c.json"):
            self.assertEqual(se._recipients(SimpleNamespace(to="", distro=True)),
                             ["a@x.com", "b@x.com"])

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)


if __name__ == "__main__":
    unittest.main()
