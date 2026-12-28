"""Pure rules of the Monday roll (week_roll.py). Run:
python -m unittest automations.alphalete_sales_board.test_week_roll"""
import datetime as dt
import unittest

from automations.alphalete_sales_board import week_roll as W

SPELLED = {2: "2nd Wk", 3: "3rd Wk", 4: "4th Wk", 5: "5th wk+"}


class StatusAndName(unittest.TestCase):
    def test_status_moves_one_week_in_the_boards_spelling(self):
        self.assertEqual(W.next_status("1st Wk", SPELLED), (1, "2nd Wk"))
        self.assertEqual(W.next_status("3rd Wk", SPELLED), (3, "4th Wk"))
        self.assertEqual(W.next_status("4th Wk", SPELLED), (4, "5th wk+"))

    def test_last_bucket_and_others_stay(self):
        for s in ("5th wk+", "RT", "Extra", ""):
            self.assertIsNone(W.next_status(s, SPELLED))

    def test_only_weeks_2_and_3_carry_the_tag(self):
        self.assertEqual(W.next_name("Tony Jones", 1), "Tony Jones (Wk 2)")
        self.assertEqual(W.next_name("Ana (Wk 2)", 2), "Ana (Wk 3)")
        self.assertEqual(W.next_name("Kayla Sprague (Wk 3)", 3), "Kayla Sprague")
        self.assertEqual(W.next_name("Grayson Holly", 4), "Grayson Holly")

    def test_base_name(self):
        self.assertEqual(W.base_name("Gabriel  (Gabe) Caldwell (Wk 2)"), "Gabriel  (Gabe) Caldwell")
        self.assertEqual(W.base_name("Bill Hirwa (NC)"), "Bill Hirwa (NC)")


class Tabs(unittest.TestCase):
    def test_names_and_padded_day(self):
        sun = dt.date(2026, 11, 1)
        self.assertEqual(W.tab_title(W.BOARD_PREFIX, sun), "Sales Board WE 11.1")
        titles = ["Sales Board WE 11.1", "Line Up WE 11.01", "Line Up WE 10.25"]
        self.assertEqual(W.find_tab(titles, W.LINEUP_PREFIX, sun), "Line Up WE 11.01")
        self.assertIsNone(W.find_tab(["SANDBOX — Sales Board WE 11.1"], W.BOARD_PREFIX, sun))

    def test_week_label(self):
        self.assertEqual(W.week_label(dt.date(2026, 10, 26)), "WE 10/26 - 11/1")


class StationsStep(unittest.TestCase):
    """Stations protected for the runners' login: the roll is not a failure."""

    def _run(self, boom):
        from unittest import mock
        with mock.patch.object(W, "point_stations", side_effect=boom) as pt:
            return W.stations_step(object(), "Line Up WE 11.1", "Line Up WE 11.8"), pt

    def test_protected_write_is_one_line_not_a_crash(self):
        notes, _ = self._run(RuntimeError("You are trying to edit a protected cell"))
        self.assertEqual(len(notes), 1)
        self.assertIn("Line Up WE 11.8", notes[0])

    def test_any_other_error_still_stops_the_run(self):
        with self.assertRaises(RuntimeError):
            self._run(RuntimeError("[500] backend"))

    def test_nothing_to_point_touches_nothing(self):
        from unittest import mock
        with mock.patch.object(W, "point_stations") as pt:
            self.assertEqual(W.stations_step(object(), None, "x"), [])
            self.assertEqual(W.stations_step(object(), "x", "x"), [])
        pt.assert_not_called()


class TheLineUpIsNotLucys(unittest.TestCase):
    """A person refreshes the Line Up on Fridays (Eve 2026-11-02)."""

    def _sheet(self, titles):
        from unittest import mock
        sh = mock.MagicMock()
        sh.fetch_sheet_metadata.return_value = {"sheets": [
            {"properties": {"title": t, "index": i}} for i, t in enumerate(titles)]}
        return sh

    def test_a_monday_copy_never_touches_the_line_up(self):
        from unittest import mock
        sh = self._sheet(["Sales Board WE 11.1", "Line Up WE 11.1"])
        board = {"terminated": [], "renames": {}, "missing": [], "history_line": ["WE"]}
        with mock.patch.object(W, "plan"),                 mock.patch.object(W, "roll_board", return_value=board) as rb,                 mock.patch.object(W, "point_stations") as pt:
            rc, notes = W.roll(sh, dt.date(2026, 11, 2), True)
        self.assertEqual((rc, notes), (0, []))
        rb.assert_called_once()
        pt.assert_not_called()
        sh.batch_update.assert_not_called()

    def test_a_board_already_made_points_stations_at_the_hand_made_line_up(self):
        from unittest import mock
        sh = self._sheet(["Line Up WE 11.08", "Sales Board WE 11.08",
                          "Sales Board WE 11.01", "Line Up WE 11.1"])
        with mock.patch.object(W, "point_stations", return_value=3) as pt:
            rc, _ = W.roll(sh, dt.date(2026, 11, 2), True)
        self.assertEqual(rc, 0)
        pt.assert_called_once_with(sh, "Line Up WE 11.1", "Line Up WE 11.08")


class OffBoardMark(unittest.TestCase):
    """'F' in Sunday Apps: off next week's board, not terminated (Raf 2026-11-08)."""

    def _plan(self, *reps):
        """reps = (name, Monday Apps, Sunday Apps[, Sunday Roll Call[, Monday's]])."""
        grid = [["", "", "", "MON", "", "", "SUN", "", ""],
                ["", "#", "WE 11/2 - 11/8", "Apps", "Int", "Roll Call",
                 "Apps", "Int", "Roll Call"]]
        for i, (name, mon, sun, *roll) in enumerate(reps, 1):
            sun_roll, mon_roll = (roll + ["", ""])[:2]
            grid.append(["", i, name, mon, "", mon_roll, sun, sun, sun_roll])
        grid.append(["", "", "TOTALS", "", "", "", "", "", ""])
        return W.plan(grid, grid, grid, dt.date(2026, 11, 9))

    def test_f_comes_off_and_is_not_listed_as_terminated(self):
        p = self._plan(("Ana Stay", "X", ""), ("Bo Fired", "X", "F"), ("Cy Gone", "X", "T"))
        self.assertEqual(p["delete"], [4, 5])
        self.assertEqual(p["off_board"], ["Bo Fired"])
        self.assertEqual(p["terminated"], ["Cy Gone"])

    def test_lowercase_f_counts(self):
        self.assertEqual(self._plan(("Bo Fired", "X", " f "))["off_board"], ["Bo Fired"])

    def test_f_on_another_day_does_nothing(self):
        p = self._plan(("Ana Stay", "F", ""))
        self.assertEqual((p["delete"], p["off_board"]), ([], []))

    def test_ffp_in_sunday_roll_call_comes_off_too(self):
        """Raf 2026-12-11: FFP in Roll Call, Apps left at 0.00."""
        p = self._plan(("Ana Stay", "X", "0.00", "Off"), ("Bo Moved", "X", "0.00", "FFP"))
        self.assertEqual((p["delete"], p["off_board"], p["terminated"]), ([4], ["Bo Moved"], []))

    def test_t_wins_over_ffp(self):
        p = self._plan(("Cy Gone", "X", "T", "FFP"))
        self.assertEqual((p["off_board"], p["terminated"]), ([], ["Cy Gone"]))

    def test_ffp_on_another_day_does_nothing(self):
        p = self._plan(("Ana Stay", "X", "0.00", "", "FFP"))
        self.assertEqual((p["delete"], p["off_board"]), ([], []))

    def test_terminated_reps_does_not_read_f_as_a_termination(self):
        from automations.terminated_reps import board
        self.assertNotIn("f", board.TERM_MARKS)
        self.assertIn("t", board.TERM_MARKS)


class LineUpNamesFollowTheBoard(unittest.TestCase):
    """Eve 2026-11-09: a rep gone '(Wk 2)' takes the dropdown's own name."""
    BOARD = ["Ana Griffin", "Bryson Knowles (Wk 2)", "Travis Smith (Wk 3)", "Alyssa Moreno ",
             "Sam Twin", "Sam Twin (Wk 2)", ""]

    def _grid(self, a="Bryson Knowles", b="Travis Smith (Wk 2)"):
        return [["", "Saturday", "", "", ""],
                ["#", "Car Ride Leader #1", "Car Ride #2", "New T?", "Notes"],
                ["1", a, b, "Bryson Knowles", "Bryson Knowles"],
                ["2", "Alyssa Moreno", "Sean (Kash's RT)", "", ""],
                ["3", "Sam Twin", "", "", ""],
                ["", "Rep names from Sales Board", "FFP", "", ""],
                ["", "Ana Griffin", "", "", ""]]

    def _all(self, grid):
        return {(r, c) for r in range(1, len(grid) + 1) for c in range(1, 6)}

    def test_names_take_the_boards_spelling(self):
        g = self._grid()
        cells = W.plan_lineup_names(g, self._all(g), self.BOARD)
        self.assertEqual(cells["B3"], "Bryson Knowles (Wk 2)")
        self.assertEqual(cells["C3"], "Travis Smith (Wk 3)")
        self.assertEqual(cells["B4"], "Alyssa Moreno ")   # the option's own space

    def test_only_car_ride_columns(self):
        g = self._grid()
        cells = W.plan_lineup_names(g, self._all(g), self.BOARD)
        self.assertNotIn("D3", cells)
        self.assertNotIn("E3", cells)

    def test_road_trips_and_blanks_stay(self):
        g = self._grid()
        cells = W.plan_lineup_names(g, self._all(g), self.BOARD)
        self.assertNotIn("C4", cells)
        self.assertNotIn("C5", cells)

    def test_a_right_name_is_not_rewritten(self):
        g = self._grid("Bryson Knowles (Wk 2)", "Travis Smith (Wk 3)")
        cells = W.plan_lineup_names(g, self._all(g), self.BOARD)
        self.assertNotIn("B3", cells)
        self.assertNotIn("C3", cells)

    def test_two_people_on_one_name_are_left_alone(self):
        g = self._grid()
        self.assertNotIn("B5", W.plan_lineup_names(g, self._all(g), self.BOARD))

    def test_a_cell_without_a_dropdown_is_left_alone(self):
        self.assertEqual(W.plan_lineup_names(self._grid(), set(), self.BOARD), {})

    def test_the_list_follows_the_new_board(self):
        f = self._grid()
        f[6][1] = "={'Sales Board WE 11.08'!$C4:$C77}"
        self.assertEqual(W.plan_pool_repoint(f, 6, "Sales Board WE 11.08", "Sales Board WE 11.15"),
                         {"B7": "={'Sales Board WE 11.15'!$C4:$C77}"})
        self.assertEqual(W.plan_pool_repoint(f, 6, "Sales Board WE 11.01", "Sales Board WE 11.15"), {})

    def test_the_list_ends_on_the_new_boards_last_rep(self):
        f = self._grid()
        f[6][1] = "={'Sales Board WE 12.20'!$C4:$C131}"
        self.assertEqual(
            W.plan_pool_repoint(f, 6, "Sales Board WE 12.20", "Sales Board WE 12.27", 115),
            {"B7": "={'Sales Board WE 12.27'!$C4:$C115}"})
        # already on this week's board (rerun / morning fixer): only the end row
        f[6][1] = "={'Sales Board WE 12.27'!$C4:$C131}"
        self.assertEqual(W.plan_pool_repoint(f, 6, None, "Sales Board WE 12.27", 115),
                         {"B7": "={'Sales Board WE 12.27'!$C4:$C115}"})
        f[6][1] = "={'Sales Board WE 12.27'!$C4:$C115}"
        self.assertEqual(W.plan_pool_repoint(f, 6, None, "Sales Board WE 12.27", 115), {})

    def test_doubts_name_the_cell(self):
        g = self._grid()
        doubts = W.lineup_doubts(g, self._all(g), self.BOARD)
        self.assertEqual(len(doubts), 1)
        self.assertIn("B5", doubts[0])
        self.assertIn("two people", doubts[0])

    def test_no_dropdown_is_a_doubt_only_when_the_name_differs(self):
        g = self._grid("Bryson Knowles (Wk 2)", "Travis Smith (Wk 2)")
        doubts = W.lineup_doubts(g, set(), self.BOARD)
        self.assertTrue(any(d.startswith("C3") for d in doubts))
        self.assertFalse(any(d.startswith("B3") for d in doubts))

    def _step(self, after_write):
        from unittest import mock
        g = self._grid("Bryson Knowles (Wk 2)", "Travis Smith (Wk 2)")
        g[3][1] = "Alyssa Moreno "
        g[4][1] = ""
        ws, board, sh = mock.Mock(), mock.Mock(), mock.Mock()
        board.get_all_values.return_value = [[self.BOARD[0]]]
        reads = {"n": 0}

        def values(value_render_option=None):
            if value_render_option:
                return g
            reads["n"] += 1
            return g if reads["n"] == 1 else after_write(g)
        ws.get_all_values.side_effect = values
        sh.worksheet.side_effect = lambda t: ws if t == "LU" else board
        names = ["Travis Smith (Wk 3)", "Bryson Knowles (Wk 2)", "Alyssa Moreno "]
        with mock.patch.object(W, "_dropdown_cells", return_value=self._all(g)), \
                mock.patch.object(W.K, "block_rows", return_value=(1, 3)), \
                mock.patch.object(W.K, "layout", return_value=mock.Mock(name_col=1)), \
                mock.patch.object(W, "_cell", side_effect=lambda v, r, c: (
                    names[r - 1] if v is board.get_all_values.return_value else
                    (v[r - 1][c - 1] if 0 < r <= len(v) and 0 < c <= len(v[r - 1]) else ""))):
            return W.lineup_step(sh, "LU", None, "BOARD", True), ws

    def test_a_write_that_did_not_take_is_reported(self):
        notes, ws = self._step(lambda g: g)
        ws.batch_update.assert_called_once()
        self.assertIn("still differ", notes[0])

    def test_a_write_that_took_says_nothing(self):
        def fixed(g):
            out = [list(r) for r in g]
            out[2][2] = "Travis Smith (Wk 3)"
            return out
        notes, _ = self._step(fixed)
        self.assertEqual(notes, [])

    def test_a_broken_step_does_not_fail_the_roll(self):
        from unittest import mock
        sh = mock.Mock()
        sh.worksheet.side_effect = RuntimeError("protected")
        notes = W.lineup_step(sh, "Line Up WE 11.15", "a", "b", True)
        self.assertIn("not updated", notes[0])


class LineUpPoolNamesFollowTheBoard(unittest.TestCase):
    """Eve 2026-12-07: the lists under the car rides (New Starts, OFF, ...)
    take the board's spelling too -- only the text, never Terminated."""
    BOARD = ["Maddock Truelsen (Wk 2)", "Oscar Luna (Wk 3)", "Cristian Cisneros",
             "Cesar Hurtado (Wk 2)", "Sam Twin", "Sam Twin (Wk 2)"]

    def _grid(self):
        return [["#", "Car Ride Leader #1", "Car Ride #2", "", "", "", ""],
                ["1", "Ana Griffin", "", "", "", "", ""],
                ["", "Rep names from Sales Board", "FFP", "New Starts", "OFF", "Terminated", "Anna Yetter"],
                ["", "Maddock Truelsen", "", "Maddock Truelsen", "Oscar Luna (Wk 2)", "Cesar Hurtado", "Maddock Truelsen"],
                ["", "Oscar Luna", "", "Sam Twin", "Cristian Cisneros (Wk 3)", "", ""],
                ["", "", "", "Oscar Luna (Wk 3)", "Maddock Truelsen", "", ""]]

    def _plan(self, formulas=None):
        g = self._grid()
        return W.plan_pool_names(g, formulas or g, self.BOARD)

    def test_lists_take_the_boards_spelling(self):
        cells = self._plan()
        self.assertEqual(cells["D4"], "Maddock Truelsen (Wk 2)")
        self.assertEqual(cells["E4"], "Oscar Luna (Wk 3)")
        self.assertEqual(cells["E5"], "Cristian Cisneros")
        self.assertEqual(cells["E6"], "Maddock Truelsen (Wk 2)")

    def test_terminated_and_the_formula_list_stay(self):
        cells = self._plan()
        self.assertNotIn("F4", cells)
        self.assertNotIn("B4", cells)
        self.assertNotIn("B5", cells)
        self.assertNotIn("G4", cells)          # side table: a name, not a list label

    def test_right_names_and_two_people_on_one_name_stay(self):
        cells = self._plan()
        self.assertNotIn("D6", cells)
        self.assertNotIn("D5", cells)

    def test_a_formula_cell_is_not_overwritten(self):
        f = [list(r) for r in self._grid()]
        f[3][3] = "='Sales Board WE 12.13'!C9"
        self.assertNotIn("D4", self._plan(f))

    def test_no_pool_row_no_cells(self):
        self.assertEqual(W.plan_pool_names([["a"], ["b"]], [["a"], ["b"]], self.BOARD), {})


class SundaysTerminatedLeaveTheLineUp(unittest.TestCase):
    """Eve 2026-12-14: a T on Sunday left people in Friday's car rides and OFF."""
    GRID = [["#", "Car Ride Leader #1", "Car Ride #2", "", "", "", "Side"],
            ["1", "Ana Stay", "Cy Gone", "", "", "", "Cy Gone"],
            ["", "Rep names from Sales Board", "FFP", "New Starts", "OFF", "Terminated", ""],
            ["", "Ana Stay", "", "", "Di Gone (Wk 3)", "Old One", ""],
            ["", "", "", "", "Road Trip", "", ""],
            ["", "", "", "", "Old One", "", ""]]
    GONE = ["Cy Gone", "Di Gone (Wk 3)", "Old One"]

    def _plan(self, grid=None, formulas=None, gone=None, board=("Ana Stay",)):
        g = grid or self.GRID
        return W.plan_terminated(g, formulas or g, self.GONE if gone is None else gone, list(board))

    def test_car_ride_and_off_move_and_nothing_else(self):
        cells, moved = self._plan()
        self.assertEqual(cells, {"F5": "Cy Gone", "C2": "", "F6": "Di Gone (Wk 3)", "E4": "",
                                 "E6": ""})   # Old One was already listed
        self.assertEqual(moved, ["Cy Gone", "Di Gone (Wk 3)", "Old One"])

    def test_back_on_the_board_stays(self):
        cells, _ = self._plan(gone=["Cy Gone"], board=["Ana Stay", "Cy Gone (Wk 2)"])
        self.assertEqual(cells, {})

    def test_no_terminated_column_or_no_room_clears_nothing(self):
        g = [[("" if x == "Terminated" else x) for x in r] for r in self.GRID]
        self.assertEqual(self._plan(g), ({}, []))
        full = [list(r) for r in self.GRID]
        full[4][5] = full[5][5] = "Someone"
        self.assertEqual(self._plan(full, gone=["Cy Gone"]), ({}, []))

    def test_a_formula_cell_stays(self):
        f = [list(r) for r in self.GRID]
        f[1][2] = "=Z9"
        self.assertEqual(self._plan(formulas=f, gone=["Cy Gone"]), ({}, []))

    def test_second_run_does_nothing(self):
        g = [list(r) for r in self.GRID]
        for a1, v in self._plan()[0].items():
            r, c = W._a1_rc(a1)
            g[r - 1][c - 1] = v
        self.assertEqual(self._plan(g), ({}, []))

    def test_a_broken_step_does_not_fail_the_roll(self):
        from unittest import mock
        sh = mock.Mock()
        sh.worksheet.side_effect = RuntimeError("protected")
        self.assertIn("not moved", W.terminated_step(sh, "LU", "a", "b", True)[0])


class CityGoesWithTheRefresh(unittest.TestCase):
    """Maud 2026-11-09: names + City lock in the same run."""

    def test_city_step_runs_on_the_line_up(self):
        from unittest import mock
        with mock.patch("automations.sales_board_fixer.lineup_city.do_tab",
                        return_value=["x"]) as d:
            self.assertEqual(W.city_step("SH", "Line Up WE 11.15", True), ["x"])
        d.assert_called_once_with("SH", "Line Up WE 11.15", True)

    def test_no_line_up_yet_does_nothing(self):
        self.assertEqual(W.city_step("SH", None, True), [])


class ClosedWeekSync(unittest.TestCase):
    """Eve 2026-11-09: transfers landed after the roll, 380 vs 375."""

    def _tabs(self):
        import copy
        banner = ["", "", "", "RUNNING WEEK TOTALS", "", "LAST WEEK'S TOTALS", ""]
        sub = ["", "#", "WE x", "Apps", "Int", "Apps", "Int"]
        old = [banner, sub, ["", 1, "Amjad (MJ) Malhas", 15, 10, 0, 0],
               ["", 2, "Ana (Wk 2)", 5, 3, 0, 0], ["", 3, "Gone", 1, 1, 0, 0],
               ["", "", "TOTALS", 21, 14, 9, 9], ["", "", "", "", "", "", ""]]
        new = [banner, sub, ["", 1, "Amjad (MJ) Malhas", 0, 0, 12, 6],
               ["", 2, "Ana (Wk 3)", 0, 0, 5, 3], ["", 3, "New Rep", 0, 0, 0, 0],
               ["", "", "TOTALS", 0, 0, 18, 10], ["", "", "", "", "", "", ""],
               ["", "", "WE 11/2 - 11/8", 18, 10, 9, 9],
               ["", "", "WE 10/26 - 11/1", 9, 9, 7, 7]]
        return old, new, copy.deepcopy(new)

    def _plan(self, old, new, formulas):
        from unittest import mock
        lay = mock.Mock(name_col=3, day_row=1, sub_row=2, last=5)
        with mock.patch.object(W.K, "layout", lambda v: lay), \
                mock.patch.object(W.K, "block_rows", lambda v: (3, 5)):
            return W.plan_closed_week_sync(old, old, new, formulas, new, dt.date(2026, 11, 2))

    def test_changed_numbers_only(self):
        cells, apps = self._plan(*self._tabs())
        self.assertEqual(cells["F3"], 15)      # Amjad's Last Week apps
        self.assertEqual(cells["G3"], 10)
        self.assertNotIn("F4", cells)          # Ana already agrees, tag ignored
        self.assertEqual(cells["F6"], 21)      # TOTALS
        self.assertEqual(cells["D8"], 21)      # history line
        self.assertEqual(apps, (18, 21))

    def test_att_and_spectrum_rows_follow_totals(self):
        """Raf/Eve 2026-11-30: the campaign rows under TOTALS carry last week too."""
        old, new, formulas = self._tabs()
        old.insert(6, ["", "", "ATT TOTALS", 16, 11, 0, 0])
        old.insert(7, ["", "", "SPECTRUM TOTALS", 5, 3, 0, 0])
        for t in (new, formulas):
            t.insert(6, ["", "", "ATT TOTALS", 0, 0, "", ""])
            t.insert(7, ["", "", "SPECTRUM TOTALS", 0, 0, "", ""])
        cells, _ = self._plan(old, new, formulas)
        self.assertEqual((cells["F7"], cells["G7"]), (16, 11))
        self.assertEqual((cells["F8"], cells["G8"]), (5, 3))

    def test_split_rows_found_by_label(self):
        from unittest import mock
        lay = mock.Mock(name_col=3)
        grid = [[""] * 3] * 5 + [["", "", "TOTALS"], ["", "", " ATT  TOTALS"],
                                 ["", "", "SPECTRUM TOTALS"], ["", "", "Total Reps"]]
        with mock.patch.object(W.K, "layout", lambda v: lay):
            self.assertEqual(W.split_rows(grid, 6), {"ATT TOTALS": 7, "SPECTRUM TOTALS": 8})
            self.assertEqual(W.split_rows(grid[:6] + [["", "", ""]], 6), {})

    def test_older_history_and_formulas_stay(self):
        old, new, formulas = self._tabs()
        formulas[2][5] = "=SUM(y)"
        cells, _ = self._plan(old, new, formulas)
        self.assertNotIn("F3", cells)
        self.assertFalse([a for a in cells if a.endswith("9")])

    def test_a_rep_on_one_tab_only_is_left_alone(self):
        cells, _ = self._plan(*self._tabs())
        self.assertNotIn("F5", cells)

    def test_a_name_twice_is_left_alone(self):
        old, new, formulas = self._tabs()
        old[3][2] = "Amjad (MJ) Malhas"
        cells, _ = self._plan(old, new, formulas)
        self.assertNotIn("F3", cells)

    def test_agreeing_tabs_write_nothing(self):
        old, new, formulas = self._tabs()
        for r in (2, 3):
            new[r][5:7] = old[r][3:5]
        new[5][5:7] = old[5][3:5]
        new[7][3:] = old[5][3:]
        cells, apps = self._plan(old, new, list(new))
        self.assertEqual(cells, {})
        self.assertIsNone(apps)


class OwnerBoardNewStarts(unittest.TestCase):
    """Eve 2026-12-14: an owner's box sits in col B, and whoever is still in it
    on Monday goes up as a 2nd week -- part of the roll."""

    def _grid(self):
        w = 14
        def row(*x):
            return list(x) + [""] * (w - len(x))
        d = ["", "", "", "", "", ""]
        return [row("x", "", "MON", "", "", "SUN", "", "", "Trainer", "Direct Deposit",
                    "Field Status", "Team", "Leadership Status", "Location"),
                row(),
                row("", "WE 12/7 - 12/13", "Apps", "Int", "Roll Call", "Apps", "Int", "Roll Call"),
                row(1, "Gary Full", *d, "Own", "Completed", "5th Wk+", "Blue", "Leader", "Tyler"),
                row(2, "Dana Reed", *d, "Omar", "", "3rd Wk", "Red", "Entry Level", "Tyler"),
                row(3, "Lee Gone", "", "", "", "T", "", "T", "Gary", "", "2nd Wk", "Blue"),
                row(4, "", "=D7", "", "", "", "", "", "", "FALSE", "Extra"),
                row(5, "", "=D8", "", "", "", "", "", "", "FALSE", "Extra"),
                row("", "TOTALS"),
                row("", "New Starts"),
                row("", "Classroom", "Trainers", "Team", "Monday", "", "Saturday", "", "Location"),
                row("", "", "", "", "Roll Call", "", "Roll Call"),
                row("", "Ann New", "Gary", "", "CR", "", "Here", "", "Arp"),
                row("", "Bob New", "Omar", "", "CR", "", "Off", "", "Flint"),
                row("", "Cal Later", "12/14", "", "Rescheduled", "Rescheduled", "Rescheduled"),
                row("", "Eve Quit", "Gary", "", "CR", "", "Terminated"),
                row("", "Lee Gone", "Gary", "", "CR", "", "Here"),
                row("", "Dana Red", "Gary", "", "CR", "", "Here")]

    def _plan(self, g, **kw):
        return W.plan(g, g, g, dt.date(2026, 12, 14), held={}, adds=[], **kw)

    def test_box_in_column_b_is_found(self):
        self.assertEqual(W.new_starts_box(self._grid(), 9, 2), (10, 13, 18))

    def test_moves_up_as_second_weeks(self):
        p = self._plan(self._grid(), promote=True)
        c = p["cells"]
        self.assertEqual(p["promoted"], ["Ann New", "Bob New"])
        self.assertEqual([c.get(x) for x in ("B7", "I7", "J7", "K7", "L7", "M7", "N7")],
                         ["Ann New (Wk 2)", "Gary", "", "2nd Wk", "Blue", "Entry Level", "Arp"])
        # Omar has no row: the team of the reps he trains
        self.assertEqual((c.get("B8"), c.get("L8")), ("Bob New (Wk 2)", "Red"))
        self.assertEqual((c.get("B13"), c.get("B16")), ("", ""))     # box emptied

    def test_quit_counts_as_terminated(self):
        g = self._grid()
        g[15][6] = "Quit"
        p = self._plan(g, promote=True)
        self.assertEqual(p["promoted"], ["Ann New", "Bob New"])
        self.assertEqual(p["cells"].get("B16"), "")

    def test_who_never_came_or_is_unclear_stays_in_the_box(self):
        p = self._plan(self._grid(), promote=True)
        self.assertEqual(p["kept_new_starts"], ["Cal Later", "Dana Red"])
        for a1 in ("B15", "C15", "B18"):
            self.assertNotIn(a1, p["cells"])
        self.assertEqual([p["cells"].get(x) for x in ("E15", "F15", "G15")], ["", "", ""])
        self.assertNotIn("Lee Gone", p["promoted"])                  # T on the board

    def test_no_spare_row_keeps_them_in_the_box(self):
        g = self._grid()
        del g[6:8]
        p = self._plan(g, promote=True)
        self.assertEqual(p["promoted"], [])
        self.assertIn("Ann New", p["kept_new_starts"])

    def test_our_own_board_only_reports(self):
        p = self._plan(self._grid())
        self.assertEqual(p["promoted"], [])
        self.assertIn("Ann New", p["missing"])
        self.assertNotIn("B7", p["cells"])


class HeldNewStart(unittest.TestCase):
    """Raf 2026-11-28: Zyon Wells starts Monday -- stays a New Start one more week."""

    def _grid(self):
        grid = [["", "", "", "MON", "", "", "SUN", "", "", "FIELD STATUS"],
                ["", "#", "WE 11/23 - 11/29", "Apps", "Int", "Roll Call",
                 "Apps", "Int", "Roll Call", ""],
                ["", 1, "Zyon Wells", "1", "", "", "", "", "", "1st Wk"],
                ["", 2, "Ana Other", "1", "", "", "", "", "", "1st Wk"],
                ["", "", "TOTALS", "", "", "", "", "", "", ""],
                ["", "", "New Starts/Raf", "", "", "", "", "", "", ""],
                ["", "", "Zyon Wells", "Willie", "", "", "", "", "", ""],
                ["", "", "Ana Other", "Willie", "", "", "", "", "", ""]]
        return grid

    def test_held_rep_keeps_box_row_and_first_week(self):
        g = self._grid()
        p = W.plan(g, g, g, dt.date(2026, 11, 30), held={"ZYON WELLS": "Zyon Wells"})
        self.assertEqual(p["kept_new_starts"], ["Zyon Wells"])
        self.assertNotIn("Zyon Wells", p["renames"])
        self.assertNotIn("J3", p["cells"])          # Field Status stays 1st Wk
        self.assertEqual(p["cells"].get("J4"), "2nd Wk")
        self.assertNotIn("D7", p["cells"])          # his box row is not emptied
        self.assertEqual(p["cells"].get("D8"), "")  # the others still are

    def _grid_checkbox(self):
        # Eve 2026-12-02: 'Week 1 again?' checkbox column in each New Starts box
        return [["", "", "", "MON", "", "", "SUN", "", "", "FIELD STATUS", ""],
                ["", "#", "WE 11/30 - 12/6", "Apps", "Int", "Roll Call",
                 "Apps", "Int", "Roll Call", "", ""],
                ["", 1, "Ana Other", "1", "", "", "", "", "", "1st Wk", ""],
                ["", "", "TOTALS", "", "", "", "", "", "", "", ""],
                ["", "", "New Starts/Raf", "", "", "", "", "", "", "", ""],
                ["", "", "Classroom", "Trainers", "Monday", "", "Saturday", "", "", "Notes", "Week 1 again?"],
                ["", "", "", "", "Roll Call", "", "Roll Call", "", "", "", ""],
                ["", "", "Zyon Wells", "Willie", "CR", "", "Here", "", "", "no field", "TRUE"],
                ["", "", "Ana Other", "Willie", "CR", "", "Here", "", "", "", "FALSE"],
                ["", "", "New Starts - El Paso", "", "", "", "", "", "", "", ""],
                ["", "", "Classroom", "Trainers", "Monday", "", "Saturday", "", "", "Notes", "Week 1 again?"],
                ["", "", "", "", "Roll Call", "", "Roll Call", "", "", "", ""],
                ["", "", "Hilario Pena", "", "Hwk1C", "", "Here", "", "", "", "TRUE"]]

    def test_checkbox_keeps_row_and_wipes_only_roll_call(self):
        g = self._grid_checkbox()
        p = W.plan(g, g, g, dt.date(2026, 12, 7), held={}, adds=[])
        c = p["cells"]
        self.assertEqual(sorted(p["kept_new_starts"]), ["Hilario Pena", "Zyon Wells"])
        self.assertEqual((c.get("E8"), c.get("G8")), ("", ""))   # roll call wiped
        for a1 in ("C8", "D8", "J8"):                             # rest untouched
            self.assertNotIn(a1, c)
        self.assertIs(c.get("K8"), False)                         # tick comes off
        self.assertIs(c.get("K13"), False)
        self.assertEqual((c.get("E13"), c.get("G13")), ("", ""))  # El Paso box too
        self.assertNotIn("C13", c)
        self.assertEqual(c.get("C9"), "")                         # unticked: emptied
        self.assertEqual(c.get("J3"), "2nd Wk")
        for a1 in ("C10", "C11", "K11", "E12"):                   # 2nd box headers stay
            self.assertNotIn(a1, c)
        self.assertEqual(p["missing"], [])   # ticked people not on the board: no DM

    def test_checkbox_rep_already_on_board_stays_first_week(self):
        g = self._grid_checkbox()
        g[2][2] = "Zyon Wells"
        p = W.plan(g, g, g, dt.date(2026, 12, 7), held={}, adds=[])
        self.assertNotIn("J3", p["cells"])
        self.assertNotIn("Zyon Wells", p["renames"])

    def test_hold_counts_only_on_its_monday(self):
        import json, tempfile, os
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "h.json"
            f.write_text(json.dumps({"holds": [{"name": "Zyon Wells",
                                                "roll_monday": "2026-11-30"}]}))
            self.assertEqual(W.held_names(dt.date(2026, 11, 30), f), {"ZYON WELLS": "Zyon Wells"})
            self.assertEqual(W.held_names(dt.date(2026, 12, 7), f), {})

    def test_adds_fill_free_raf_box_rows_not_held_not_el_paso(self):
        g = self._grid_checkbox()
        g[8][2] = ""                      # a blank row in the Raf box
        p = W.plan(g, g, g, dt.date(2026, 12, 7), held={},
                   adds=["Troy Cogdell", "Gage Schemet", "Zyon Wells"])
        c = p["cells"]
        self.assertNotIn("C8", c)                       # ticked Zyon keeps his row
        self.assertEqual(c.get("C9"), "Troy Cogdell")   # first free row
        self.assertEqual(p["added_new_starts"], ["Troy Cogdell"])
        # no more free rows before the El Paso title; Zyon is already in the box
        self.assertEqual(sorted(p["not_added"]), ["Gage Schemet", "Zyon Wells"])
        for a1 in ("C10", "C11", "C12", "C13"):
            self.assertNotIn(a1, c)

    def test_adds_count_only_on_their_monday(self):
        import json, tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "h.json"
            f.write_text(json.dumps({"adds": [{"name": " Troy Cogdell ",
                                               "roll_monday": "2026-12-07"}]}))
            self.assertEqual(W.added_names(dt.date(2026, 12, 7), f), ["Troy Cogdell"])
            self.assertEqual(W.added_names(dt.date(2026, 12, 14), f), [])

    def test_real_hold_file_has_the_linkedin_adds(self):
        self.assertEqual(len(W.added_names(dt.date(2026, 12, 7))), 4)

    def test_real_hold_file_reads(self):
        self.assertIn("ZYON WELLS", W.held_names(dt.date(2026, 11, 30)))

class Renumber(unittest.TestCase):
    """'#' sits just left of the names: B on Raf's board, A on the Fiber
    template. 12/7 Cy's WE 12.13 kept =#REF!+1 in A (only B was fixed)."""

    class WS:
        def __init__(self, col):
            self.col, self.writes, self.asked = col, [], None

        def get(self, range_name, value_render_option=None):
            self.asked = range_name
            return [["1"], ["=A4+1"], ["=#REF!+1"], ["=A6+1"]]

        def batch_update(self, data, value_input_option=None):
            self.writes += data

    def test_column_a(self):
        ws = self.WS("A")
        W._renumber(ws, 4, 7, 1)
        self.assertEqual(ws.asked, "A4:A7")
        self.assertEqual(ws.writes, [{"range": "A6", "values": [["=A5+1"]]}])

    def test_default_is_b(self):
        ws = self.WS("B")
        W._renumber(ws, 4, 7)
        self.assertEqual(ws.asked, "B4:B7")
        self.assertEqual(ws.writes, [{"range": "B6", "values": [["=B5+1"]]}])


class TestOwnerSideTabs(unittest.TestCase):
    """Cy's Line Up / Exit Lanes follow the new week's tab (Eve 2026-12-14)."""

    def test_any_older_week_moves_and_ranges_end_on_the_last_rep(self):
        f = "=FILTER('Sales Board WE 12.6'!B4:B138,'Sales Board WE 12.6'!BK4:BK138<>\"T\")"
        self.assertEqual(W.side_formula(f, "Sales Board WE 12.20", 123),
                         "=FILTER('Sales Board WE 12.20'!B4:B123,'Sales Board WE 12.20'!BK4:BK123<>\"T\")")

    def test_this_week_and_other_tabs_stay(self):
        for f in ("={'Sales Board WE 12.20'!B4:B129}", "='Line Up '!B49"):
            self.assertEqual(W.side_formula(f, "Sales Board WE 12.20", 123), f)


class RenumberFirstRowTest(unittest.TestCase):
    """WE 12.27: row 4 (the typed 1) was deleted, B4 read =#REF!+1 and the
    whole '#' column went #REF!. The first row goes back to 1."""

    def test_deleted_first_row_gets_its_one_back(self):
        from automations.alphalete_sales_board import week_roll as W

        class _WS:
            def __init__(self):
                self.sent = None

            def get(self, range_name, value_render_option):
                return [["=#REF!+1"], ["=B4+1"], ["=#REF!+1"]]

            def batch_update(self, fix, value_input_option):
                self.sent = fix

        ws = _WS()
        W._renumber(ws, 4, 6)
        self.assertEqual(ws.sent, [{"range": "B4", "values": [[1]]},
                                   {"range": "B6", "values": [["=B5+1"]]}])


if __name__ == "__main__":
    unittest.main()
