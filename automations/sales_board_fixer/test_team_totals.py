"""'... TOTALS' under the Teams block has to add up every team (Eve 2026-12-19)."""
import unittest

from automations.sales_board_fixer import checks as K


def tab(teams, total_row):
    """Reps on row 4-5, TOTALS on 6, 'Teams' on 8, sub-header 9, teams from 10."""
    rows = [["", "", "", "", "MON", "", ""], [""] * 7,
            ["", "#", "Name", "Total Apps", "Apps", "Int", "Roll Call"],
            ["", "1", "Ana", "1", "1", "1", ""], ["", "2", "Beto", "1", "1", "1", ""],
            ["", "", "TOTALS", "2", "2", "2", ""], [""] * 7,
            ["", "", "Teams", "CURRENT WEEK", "", "", ""],
            ["", "", "", "Total Units", "INT", "", ""]]
    rows += [["", "", n, "1", "1", "1", ""] for n in teams]
    vals = rows + [["", "", "Alphaletes TOTALS", "2", "2", "2", ""]]
    return vals, rows + [["", "", "Alphaletes TOTALS"] + total_row]


TEAMS = ["Alphaletes", "Se7en Sins", "Ceaseless", "", ""]        # rows 10-14, total on 15


class TeamTotals(unittest.TestCase):
    def fixes(self, total_row, teams=TEAMS):
        return {x.where: x.value for x in K.check_team_totals("t", *tab(teams, total_row))}

    def test_a_left_out_team_comes_back(self):
        self.assertEqual(
            self.fixes(["=SUM($D$11:$D$14)", "=SUM($E12:$E13)", '=IF(N(E15)=0,"",SUM(F11:F14))']),
            {"D15": "=SUM($D$10:$D$14)", "E15": "=SUM($E10:$E13)",
             "F15": '=IF(N(E15)=0,"",SUM(F10:F14))'})

    def test_a_team_below_the_range_comes_back(self):
        self.assertEqual(self.fixes(["=SUM(D10:D11)"]), {"D15": "=SUM(D10:D12)"})

    def test_a_good_total_is_left_alone(self):
        self.assertEqual(self.fixes(["=SUM($D$10:$D$14)", "=SUM(E10:E12)", "90.2"]), {})

    def test_other_ranges_are_left_alone(self):
        # across the row, over the reps, over another column
        self.assertEqual(self.fixes(["=SUM($E15:$H15)", '=SUMPRODUCT(($E$4:$E$5<>"X")*1)',
                                     "=SUM(E11:E14)"]), {})

    def test_no_teams_block_finds_nothing(self):
        vals, fx = tab(TEAMS, ["=SUM(D11:D14)"])
        vals[7][2] = "Squads"
        self.assertEqual(K.check_team_totals("t", vals, fx), [])


if __name__ == "__main__":
    unittest.main()
