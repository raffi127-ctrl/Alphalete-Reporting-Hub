"""spectrum_fill: Slack's Spectrum counts onto Raf's Sales Board (Megan 2026-12-14).

    python -m unittest automations.alphalete_sales_board.test_spectrum_fill
"""
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.alphalete_sales_board import spectrum_fill as SF
from automations.alphalete_sales_board import spectrum_slack as S
from automations.weekly_knock_dispositions import teams as T

MON = dt.date(2026, 12, 14)

# A Monday block the way the real tab lays it out: banner in row 1 over Apps,
# sub-headers in row 3, the roster in col C down to TOTALS, detail columns
# (Campaign, Team) labelled in row 1 on the right.
HEAD = [["", "", "", "MON", "", "", "", "", "", "Campaign", "Team"],
        [""] * 11,
        ["", "#", "WE 12/14 - 12/20", "Apps", "Int", "Int Up", "DTV", "NL",
         "Roll Call", "", ""]]
#            Apps  Int  IntUp DTV  NL  RollCall  Campaign   Team
ROSTER = [
    ("Tori Whetsel (Wk 2)",     ["0.00", "", "", "", "", "Here"], "Spectrum", "Alphaletes"),
    ("Hank Tran",               ["0.00", "", "1", "", "", "Here"], "ATT", "Se7en Sins"),
    ("Ron'Nae Lavender (Wk 3)", ["0.00", "", "", "", "", "Here"], "Spectrum", "Alphaletes"),
    ("Gage Schemet (Wk 2)",     ["X", "x", "", "", "", "Off"], "Spectrum", "Alphaletes"),
    ("Erron Ferrand (Wk 3)",    ["2.00", "2", "", "", "", "Here"], "Spectrum", "Alphaletes"),
    ("Aric Dale (NC)",          ["T", "T", "", "", "", "T"], "Spectrum", "Alphaletes"),
    ("Nick Whitehead (NC)",     ["0.00", "", "", "", "", "Here"], "Spectrum", "Alphaletes"),
]


def grid():
    g = [list(r) for r in HEAD]
    for i, (name, day, camp, team) in enumerate(ROSTER, start=1):
        g.append(["", str(i), name] + day + [camp, team])
    g.append(["", "", "TOTALS"] + [""] * 8)
    return g


def book():
    pairs = [(T._plain(n), t) for n, _d, _c, t in ROSTER]
    pairs += [("michael lowing", "Alphaletes")]
    return T.TeamBook(teams=["Alphaletes", "Se7en Sins"], _exact=dict(pairs),
                      _plain=dict(pairs), _short={})


def line(*names, Int=0, TV=0, NL=0):
    return dict(names=list(names), Int=Int, TV=TV, NL=NL)


def plan(rows, **kw):
    want, notes = SF.wanted(rows, book())
    updates, plan_notes, owned = SF.plan(grid(), MON, want, **kw)
    return {u["range"]: u["values"][0][0] for u in updates}, notes + plan_notes, owned


class WhereItGoes(unittest.TestCase):
    def test_internet_and_lines_land_on_todays_block(self):
        got, _n, owned = plan([line("Tori", Int=1, NL=2)])
        self.assertEqual(got, {"E4": "1", "H4": "2"})       # Int, NL; never Apps
        self.assertEqual(owned, {"Tori Whetsel (Wk 2)|Int": "1",
                                 "Tori Whetsel (Wk 2)|NL": "2"})

    def test_spectrum_tv_is_the_dtv_column(self):
        got, _n, _o = plan([line("Tori", Int=1, TV=1)])
        self.assertEqual(got, {"E4": "1", "G4": "1"})

    def test_a_nickname_finds_the_decorated_row(self):
        # "Ronnae" -> Ron Nae Lavender -> the "Ron'Nae Lavender (Wk 3)" row.
        got, _n, _o = plan([line("Ronnae", Int=1)])
        self.assertEqual(got, {"E6": "1"})

    def test_a_shared_line_goes_to_the_first_name_the_board_places(self):
        got, notes, _o = plan([line("Nik", "Mike", Int=1)])
        self.assertEqual(got, {"E10": "1"})
        self.assertTrue(any("shared line" in n and "Nick Whitehead" in n for n in notes))

    def test_two_lines_for_one_rep_add_up(self):
        got, _n, _o = plan([line("Tori", Int=1), line("Tori", "Zed", NL=1)])
        self.assertEqual(got, {"E4": "1", "H4": "1"})


class WhatItWillNotDo(unittest.TestCase):
    def test_an_att_campaign_row_is_not_written(self):
        got, notes, _o = plan([line("Hank", Int=1)])
        self.assertEqual(got, {})
        self.assertTrue(any("not Spectrum" in n for n in notes))

    def test_a_person_typed_number_is_left_alone(self):
        got, notes, _o = plan([line("Erron", Int=1)])
        self.assertEqual(got, {})
        self.assertTrue(any("a person's number" in n for n in notes))

    def test_its_own_number_is_raised_when_slack_moves(self):
        got, _n, _o = plan([line("Erron", Int=3)],
                           written={"Erron Ferrand (Wk 3)|Int": "2"})
        self.assertEqual(got, {"E8": "3"})

    def test_a_number_is_never_blanked(self):
        got, _n, _o = plan([line("Erron", NL=1)],
                           written={"Erron Ferrand (Wk 3)|Int": "2"})
        self.assertEqual(got, {"H8": "1"})                    # Int's 2 stays

    def test_a_sale_beats_an_x(self):
        got, notes, _o = plan([line("Gage", Int=1)])
        self.assertEqual(got, {"E7": "1"})
        self.assertTrue(any("X cleared" in n for n in notes))

    def test_any_other_roll_call_letter_blocks_the_day(self):
        got, notes, _o = plan([line("Aric", Int=1)])
        self.assertEqual(got, {})
        self.assertTrue(any("left alone" in n for n in notes))

    def test_a_rep_the_att_sweep_wrote_is_left_to_it(self):
        got, notes, _o = plan([line("Tori", Int=1)], skip=["TORI WHETSEL"])
        self.assertEqual(got, {})
        self.assertTrue(any("AT&T sweep" in n for n in notes))

    def test_a_name_not_on_the_board_is_only_noted(self):
        got, notes, _o = plan([line("Charlie", Int=1)])
        self.assertEqual(got, {})
        self.assertTrue(any("Charlie" in n for n in notes))

    def test_no_monday_block_writes_nothing(self):
        want, _n = SF.wanted([line("Tori", Int=1)], book())
        updates, notes, _o = SF.plan(grid(), dt.date(2026, 12, 15), want)
        self.assertEqual(updates, [])
        self.assertTrue(notes)


class FakeWs:
    title = "Sales Board WE 12.20"

    def __init__(self):
        self.batches = []

    def batch_update(self, updates, value_input_option=None):
        self.batches.append([(u["range"], u["values"][0][0]) for u in updates])


class Runs(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "written.json"
        self._fg = T.from_grid
        T.from_grid = lambda g, tab="": book()
        self._fill = SF.FILL
        SF.FILL = True                      # these test the writer itself

    def tearDown(self):
        T.from_grid = self._fg
        SF.FILL = self._fill
        self.tmp.cleanup()

    def run_once(self, g, rows, apply=True):
        ws = FakeWs()
        n = SF.run(ws, g, MON, rows=rows, apply_writes=apply, log=lambda *_: None,
                   path=self.path)
        return n, ws.batches

    def test_a_preview_writes_nothing_and_remembers_nothing(self):
        n, batches = self.run_once(grid(), [line("Tori", Int=1)], apply=False)
        self.assertEqual((n, batches), (0, []))
        self.assertFalse(self.path.exists())

    def test_one_batch_then_quiet_then_follows_slack_until_a_person_steps_in(self):
        g = grid()
        n, batches = self.run_once(g, [line("Tori", Int=1)])
        self.assertEqual((n, batches), (1, [[("E4", "1")]]))
        # The grid in hand now shows it (the headcount reads it next).
        self.assertIn("Tori Whetsel (Wk 2)", S.sold_on_sheet(g, MON))
        # Next sweep, nothing new on Slack: no write at all.
        self.assertEqual(self.run_once(g, [line("Tori", Int=1)]), (0, []))
        # Slack moves: Lucy's own cell follows.
        self.assertEqual(self.run_once(g, [line("Tori", Int=2)])[1], [[("E4", "2")]])
        # Raf corrects it by hand to 1: from then on it is his.
        g[3][4] = "1"
        self.assertEqual(self.run_once(g, [line("Tori", Int=3)]), (0, []))

    def test_slack_unread_leaves_the_sheet(self):
        ws = FakeWs()
        orig = S.read_today
        S.read_today = lambda day, log=print: None
        try:
            self.assertEqual(SF.run(ws, grid(), MON, apply_writes=True,
                                    log=lambda *_: None, path=self.path), 0)
        finally:
            S.read_today = orig
        self.assertEqual(ws.batches, [])

    def test_spectrum_rows_lists_the_spectrum_campaign(self):
        got = SF.spectrum_rows(grid())
        self.assertIn("Tori Whetsel (Wk 2)", got)
        self.assertNotIn("Hank Tran", got)


class HeadcountNotTwice(unittest.TestCase):
    """Once the sheet carries a Spectrum seller, its own headcount counts them."""
    SHEET = [("Total Reps in the Field / Board / Zero", "74"),
             ("Reps that got on the Board", "1"),
             ("Reps that rolled a Zero", "73"),
             ("% of Reps on the Board", "1%")]

    def test_a_seller_already_on_the_sheet_is_not_added_again(self):
        g = grid()
        g[3][4] = "1"                                    # Tori's Int, written
        rows = [line("Tori", Int=1), line("Gage", Int=1)]
        got = dict(S.headcount(self.SHEET, rows, book(),
                               on_sheet=S.sold_on_sheet(g, MON)))
        self.assertEqual(got["Reps that got on the Board"], "2")   # + Gage only

    def test_sold_on_sheet_reads_apps_not_upgrades(self):
        on = S.sold_on_sheet(grid(), MON)
        self.assertIn("Erron Ferrand (Wk 3)", on)
        self.assertNotIn("Hank Tran", on)                # an upgrade alone


if __name__ == "__main__":
    unittest.main()


class SwitchedOff(unittest.TestCase):
    """Raf doesn't want Spectrum written to the sheet (Megan 2026-12-14)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "written.json"
        self._fg = T.from_grid
        T.from_grid = lambda g, tab="": book()
        self._fill = SF.FILL

    def tearDown(self):
        T.from_grid = self._fg
        SF.FILL = self._fill
        self.tmp.cleanup()

    def sweep(self, g, rows, day=MON, apply=True):
        ws = FakeWs()
        n = SF.run(ws, g, day, rows=rows, apply_writes=apply,
                   log=lambda *_: None, path=self.path)
        return n, ws.batches

    def write_as_lucy(self, g, rows):
        SF.FILL = True
        self.sweep(g, rows)
        SF.FILL = False

    def test_it_ships_off(self):
        self.assertFalse(self._fill)

    def test_off_writes_nothing(self):
        SF.FILL = False
        self.assertEqual(self.sweep(grid(), [line("Tori", Int=1, NL=2)]), (0, []))
        self.assertFalse(self.path.exists())

    def test_off_takes_back_lucys_cells_once(self):
        g = grid()
        self.write_as_lucy(g, [line("Tori", Int=1, NL=2), line("Ronnae", Int=1)])
        self.assertEqual((g[3][4], g[3][7], g[5][4]), ("1", "2", "1"))
        n, batches = self.sweep(g, [line("Tori", Int=5)])
        self.assertEqual(n, 3)
        self.assertEqual(sorted(batches[0]), [("E4", ""), ("E6", ""), ("H4", "")])
        self.assertEqual((g[3][4], g[3][7], g[5][4]), ("", "", ""))
        self.assertEqual(self.sweep(g, []), (0, []))         # once, then quiet

    def test_a_cell_a_person_changed_is_left(self):
        g = grid()
        self.write_as_lucy(g, [line("Tori", Int=1, NL=2)])
        g[3][4] = "3"                                        # Raf typed his own
        n, batches = self.sweep(g, [])
        self.assertEqual((n, batches), (1, [[("H4", "")]]))
        self.assertEqual(g[3][4], "3")

    def test_a_number_that_was_there_before_lucy_is_never_touched(self):
        g = grid()                                           # Erron's 2 is a person's
        self.write_as_lucy(g, [line("Tori", Int=1)])
        self.sweep(g, [])
        self.assertEqual(g[7][4], "2")

    def test_a_preview_takes_back_nothing(self):
        g = grid()
        self.write_as_lucy(g, [line("Tori", Int=1)])
        self.assertEqual(self.sweep(g, [], apply=False), (0, []))
        self.assertEqual(g[3][4], "1")
        self.assertEqual(self.sweep(g, [])[0], 1)            # the real sweep still does

    def test_later_that_week_still_finds_mondays_cells(self):
        g = grid()
        self.write_as_lucy(g, [line("Tori", Int=1)])
        n, batches = self.sweep(g, [], day=MON + dt.timedelta(days=1))
        self.assertEqual((n, batches), (1, [[("E4", "")]]))

    def test_a_new_week_leaves_last_weeks_tab_alone(self):
        g = grid()
        self.write_as_lucy(g, [line("Tori", Int=1)])
        self.assertEqual(self.sweep(g, [], day=MON + dt.timedelta(days=7)), (0, []))
        self.assertEqual(SF.load_written(MON, self.path), {})
