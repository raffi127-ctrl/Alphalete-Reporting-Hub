"""The office's own D2D OBCL copy, kept in step until it retires."""
import datetime as dt
import unittest

from automations.icd_onboarding import legacy_mirror as LM


class _WS:
    def __init__(self, title, grid):
        self.title = title
        self._grid = grid
        self.wrote = []

    def get_all_values(self):
        return self._grid

    def batch_update(self, writes, value_input_option=None):
        self.wrote.extend(writes)


class _BK:
    def __init__(self, sheets):
        self._sheets = sheets

    def worksheets(self):
        return self._sheets


HEAD = ["#", "2ND Round Interviewer", "Start Time", "Name", "Last Name",
        "Location", "Final Status", "BG Status", "OV BG Status"]


def _grid():
    return [
        ["12/14/2026"] + [""] * 8,
        list(HEAD),
        ["1", "Sample Interviewer", "1:00 PM", "Ada", "Example",
         "Springfield", "Showed Up To CR", "Passed", "Passed"],
        ["2", "Sample Interviewer", "12:30 PM", "Bea", "Sample",
         "Shelbyville", "Showed Up To CR", "Passed", "Passed"],
    ]


class TabNameTests(unittest.TestCase):
    def test_the_day_is_not_zero_padded_first(self):
        """The live tabs read 'D2D OBCL 12.7', not '12.07'."""
        got = LM.tab_names_for(dt.date(2026, 12, 7))
        self.assertEqual(got[0], "D2D OBCL 12.7")
        self.assertIn("D2D OBCL 12.07", got)

    def test_a_week_with_no_tab_of_its_own_is_simply_not_mirrored(self):
        bk = _BK([_WS("D2D OBCL 12.14", _grid())])
        self.assertIsNone(LM.open_week(bk, dt.date(2026, 11, 2)))


class MirrorTests(unittest.TestCase):
    def test_a_tick_lands_on_the_office_copy_too(self):
        ws = _WS("D2D OBCL 12.14", _grid())
        bk = _BK([ws])
        out = LM.mirror(bk, dt.date(2026, 12, 14),
                        {"BG Status": {"Bea Sample": "Unperformable"}},
                        log=lambda *a: None)
        self.assertEqual(out["written"], 1)
        # row 4 of the sheet (1-based), column H -- found by LABEL, and the
        # header is NOT the first row, which is the whole point.
        self.assertEqual(ws.wrote[0]["range"], "H4")
        self.assertEqual(ws.wrote[0]["values"], [["Unperformable"]])

    def test_a_dated_tick_lands_as_a_checkbox_not_a_date(self):
        """The board ticks with the day; the D2D OBCL's boxes want TRUE.

        D2D OBCL 12.21, 2026-12-21: sixteen Onboarding Quizzes / Blue Ink
        boxes read "12/21/2026" instead of a green check.
        """
        grid = _grid()
        grid[1] = grid[1] + ["Blue Ink"]
        grid[2] = grid[2] + ["FALSE"]
        grid[3] = grid[3] + ["FALSE"]
        ws = _WS("D2D OBCL 12.14", grid)
        out = LM.mirror(_BK([ws]), dt.date(2026, 12, 14),
                        {"Blue Ink": {"Bea Sample": "12/21/2026"}},
                        log=lambda *a: None)
        self.assertEqual(out["written"], 1)
        self.assertEqual(ws.wrote[0]["range"], "J4")
        self.assertIs(ws.wrote[0]["values"][0][0], True)

    def test_a_status_word_is_never_turned_into_a_tick(self):
        for word in ("Passed", "RQ", "Taken - Pending", "Unperformable"):
            self.assertEqual(LM.office_value(word), word)
        self.assertIs(LM.office_value("12/21/2026"), True)
        self.assertIs(LM.office_value("1/4/2027"), True)
        self.assertEqual(LM.office_value(None), "")

    def test_a_name_the_office_copy_has_not_got_is_counted_never_added(self):
        ws = _WS("D2D OBCL 12.14", _grid())
        bk = _BK([ws])
        out = LM.mirror(bk, dt.date(2026, 12, 14),
                        {"BG Status": {"Nobody Here": "Passed"}},
                        log=lambda *a: None)
        self.assertEqual(out["no_row"], 1)
        self.assertEqual(ws.wrote, [], "a mirror must never add a row")

    def test_a_column_the_office_copy_has_not_got_is_counted_never_added(self):
        ws = _WS("D2D OBCL 12.14", _grid())
        bk = _BK([ws])
        out = LM.mirror(bk, dt.date(2026, 12, 14),
                        {"Digi Docs": {"Bea Sample": "TRUE"}},
                        log=lambda *a: None)
        self.assertEqual(out["no_column"], 1)
        self.assertEqual(ws.wrote, [])

    def test_an_unreadable_office_copy_never_raises(self):
        class _Boom(_WS):
            def get_all_values(self):
                raise RuntimeError("no")
        bk = _BK([_Boom("D2D OBCL 12.14", _grid())])
        out = LM.mirror(bk, dt.date(2026, 12, 14),
                        {"BG Status": {"Bea Sample": "Passed"}},
                        log=lambda *a: None)
        self.assertEqual(out["written"], 0)

    def test_the_mirror_never_clears(self):
        """A clear is the half that takes something away."""
        import inspect
        src = inspect.getsource(LM)
        self.assertNotIn("clear_cells", src)


class WiringTests(unittest.TestCase):
    def test_apply_mirrors_after_it_ticks(self):
        import inspect
        from automations.icd_onboarding import fillers as F
        src = inspect.getsource(F.apply)
        self.assertIn("legacy_mirror", src)
        self.assertLess(src.index("write_step"), src.index("legacy_mirror"),
                        "mirror AFTER the real write, never instead of it")


if __name__ == "__main__":
    unittest.main()
