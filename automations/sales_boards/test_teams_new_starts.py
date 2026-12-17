"""The Teams box counts this week's new starts as In Training (Carlos 2026-12-17:
"The in-training should also count the new starts that are starting this week,
even though they're not on the sales board"). No Sheets.

  python -m unittest automations.sales_boards.test_teams_new_starts
"""
import unittest
from pathlib import Path
from unittest import mock

from automations.sales_boards import teams_box as T

HEAD = ["Teams — Current Week", "Apps", "Total Head Count", "Leaders", "Entry Level", "In Training", "Sales Avg by Rep"]


def box(total="AT&T NDS", camp="NDS"):
    def row(label, w=""):
        f = lambda tail: '=SUMPRODUCT(%s($L$5:$L$33="%s")*%s)' % (w, camp, tail)      # noqa: E731
        return [label, f("($C$5:$C$33)"), f('($B$5:$B$33<>"")'), f("lead"), f("entry"), f('($P$5:$P$33="In Training")'), "=x"]
    return [HEAD, row(total), row("=rank(1)", "($O$5:$O$33=$B47)*"), [], row("Unaccounted For", '($O$5:$O$33="")*')]


class NewStarts(unittest.TestCase):
    def test_head_count_and_in_training_get_them_and_nothing_else(self):
        w = {x["range"]: x["values"][0][0] for x in T.new_start_writes(box(), 45)}
        self.assertEqual(sorted(w), ["D46", "D47", "D49", "G46", "G47", "G49"])
        self.assertTrue(w["G46"].endswith('+COUNTIF(Stations!$X$5:$X$47,"?*")'))
        self.assertTrue(w["G47"].endswith("=$B47)),0)"))            # on their trainer's team
        self.assertTrue(w["D49"].endswith('="")),0)'))              # no trainer yet
        self.assertIn("$B$5:$B$33,$O$5:$O$33", w["G47"])

    def test_already_in_is_left_alone(self):
        f = box()
        for x in T.new_start_writes(f, 45):
            col, row = ord(x["range"][0]) - 66, int(x["range"][1:]) - 45
            f[row][col] = x["values"][0][0]
        self.assertEqual(T.new_start_writes(f, 45), [])

    def test_the_verizon_box_is_not_changed(self):
        self.assertEqual(T.new_start_writes(box("Verizon", "Verizon"), 42), [])

    def test_taking_them_out_gives_the_scripts_own_formula_back(self):
        before = {("D", 46): box()[1][2], ("G", 47): box()[2][5], ("D", 49): box()[4][2]}
        w = {x["range"]: x["values"][0][0] for x in T.new_start_writes(box(), 45)}
        for (col, row), f in before.items():
            self.assertEqual(T.without_new_starts(w["%s%d" % (col, row)]), f)
            self.assertEqual(T.without_new_starts(f), f)

    def test_the_picture_heals_the_live_board_never_mondays_copy(self):
        ws = mock.Mock(id=7)
        ws.get.side_effect = lambda *a, **k: [[""] + HEAD, ["", "AT&T NDS", "1", "2"], ["", "Unaccounted For"]]
        with mock.patch("automations.recruiting_report.fill.open_by_key") as ob, \
                mock.patch("automations.recruiting_report.fill._retry", lambda f: f()), \
                mock.patch("automations.pnl_office.run._token", return_value="t"), \
                mock.patch("automations.sales_boards.render.export") as ex, \
                mock.patch.object(T, "count_new_starts", side_effect=RuntimeError("quota")) as heal:
            ob.return_value.worksheet.return_value = ws
            T.render_teams_box("_nds_wk_1", Path("/tmp/x.png"), log=lambda _m: None)
            heal.assert_not_called()
            T.render_teams_box(T.LIVE_TAB, Path("/tmp/x.png"), log=lambda _m: None)       # a failed check still ships
        heal.assert_called_once()
        self.assertEqual(ex.call_count, 2)


if __name__ == "__main__":
    unittest.main()
