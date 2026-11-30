import datetime as dt
import unittest

from automations.spectrum_form_audit import tab_fill as T

D = dt.date


def _grid():
    head = ["", "New INT Sales", "Submissions", "Tableau New INT Sales",
            "Sales Missing", "Notes"]
    rows = [[T._serial(D(2026, 11, 23) + dt.timedelta(days=i)), "", "", "",
             0] for i in range(3)]
    return [head] + rows


class TabFillTest(unittest.TestCase):
    def test_window_never_before_start_and_ends_yesterday(self):
        self.assertEqual(T.window(D(2026, 11, 25)),
                         [D(2026, 11, 23), D(2026, 11, 24)])
        w = T.window(D(2026, 12, 20))
        self.assertEqual((w[0], w[-1], len(w)),
                         (D(2026, 12, 6), D(2026, 12, 19), 14))

    def test_tableau_internet_only_and_owner(self):
        fields = ["Sale Date", "Sup Category Code", "Owner_Name"]
        rows = [["11/23/2026", "Internet", "Rafael Hidalgo"],
                ["11/23/2026", "Mobile", "Rafael Hidalgo"],
                ["11/23/2026", "Internet", "Someone Else"],
                ["11/24/2026", "Mobile", "Rafael Hidalgo"]]
        per, through = T.tableau_by_day(fields, rows)
        self.assertEqual(per, {D(2026, 11, 23): 1})
        self.assertEqual(through, D(2026, 11, 24))

    def test_plan_fills_rows_and_holds_unloaded_tableau_days(self):
        days = [D(2026, 11, 23), D(2026, 11, 24), D(2026, 11, 25)]
        up, app, _ = T.plan(_grid(), days,
                            board={D(2026, 11, 23): 14, D(2026, 11, 24): 9},
                            forms={D(2026, 11, 23): 12},
                            tableau={D(2026, 11, 23): 7},
                            tableau_through=D(2026, 11, 24))
        got = {u["range"]: u["values"][0][0] for u in up}
        self.assertEqual(got["'Spectrum audit'!B2"], 14)
        self.assertEqual(got["'Spectrum audit'!C2"], 12)
        self.assertEqual(got["'Spectrum audit'!D2"], 7)
        self.assertEqual(got["'Spectrum audit'!D3"], 0)      # loaded, none sold
        self.assertNotIn("'Spectrum audit'!D4", got)        # not loaded yet
        self.assertNotIn("'Spectrum audit'!B4", got)        # no board count
        # Sales Missing stays blank until Tableau has the day (Eve 11/30)
        self.assertEqual(got["'Spectrum audit'!E4"],
                         '=IF(ISNUMBER(D4),D4-B4,"")')
        self.assertEqual(app, [])

    def test_plan_appends_missing_day_with_formula_and_format(self):
        days = [D(2026, 11, 30)]
        grid = _grid() + [[T._serial(D(2026, 11, 23) + dt.timedelta(days=i)),
                           "", "", "", 0] for i in range(3, 7)]
        _up, app, _ = T.plan(grid, days, {D(2026, 11, 30): 5}, {}, None, None)
        self.assertEqual(len(app), 1)
        a = app[0]
        self.assertEqual(a["row"], 9)
        self.assertEqual(a["values"][0], T._serial(D(2026, 11, 30)))
        self.assertEqual(a["values"][1], 5)
        self.assertEqual(a["values"][4], '=IF(ISNUMBER(D9),D9-B9,"")')
        self.assertEqual(a["format_from"], 2)               # Monday 11/23

    def test_plan_refuses_a_renamed_header(self):
        g = _grid()
        g[0][3] = "Tableau"
        with self.assertRaises(RuntimeError):
            T.plan(g, [D(2026, 11, 23)], {}, {}, None, None)

    def test_red_rule_added_once(self):
        req = T._red_rule_request(5, [])
        self.assertIsNotNone(req)
        self.assertIsNone(T._red_rule_request(
            5, [req["addConditionalFormatRule"]["rule"]]))


if __name__ == "__main__":
    unittest.main()
