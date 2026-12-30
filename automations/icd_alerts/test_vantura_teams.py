"""Carlos's sales text carries team totals off the Vantura NDS Sales Board
(2026-11-19: "raf has team sales ... can we get the same thing")."""
import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import post as P
from automations.icd_alerts import vantura_teams as VT


def _grid():
    hdr = ["#", "REP", "Current Week", "Last Wk", "Monday", "Tuesday", "Wednesday",
           "Thursday", "Friday", "Saturday", "Sunday", "Campaign", "Trainer",
           "Field Status", "Team", "Leadership Status", "Secondary Status"]

    def rep(i, name, team):
        return [str(i), name, "0", "0"] + [""] * 7 + ["NDS", "", "", team, "Level 1", ""]
    g = [[""], ["WE", "11.22"], [""], hdr,
         rep(1, "Stefany Zaldivar", "Diego"),
         rep(2, "Nick Smedra", "Direct Hit"),
         rep(3, "Nathaly Benitez", "Cinthya"),
         rep(4, "Carlos Hidalgo", "Akatsuki"),
         rep(5, "No Team Yet", ""),
         ["", "AT&T NDS", "50", "133"] + [""] * 7 + ["NDS"],
         [""],
         ["", "Teams — Current Week", "Apps", "Total Head Count"],
         ["", "AT&T NDS", "47", "19"],
         ["", "Cinthya", "14", "5"],
         ["", "Direct Hit", "10", "4"],
         ["", "Diego", "9", "3"],
         ["", "Unaccounted For", "0", "0"]]
    return g


class Book(unittest.TestCase):
    def test_teams_come_from_the_boards_own_box_and_names_match_like_the_fill(self):
        book = VT.from_grid(_grid(), "NDS Sales Board")
        self.assertEqual(book.teams, ["Cinthya", "Direct Hit", "Diego"])
        self.assertEqual(book.team_for("STEFANY MICHELLE ZALDIVAR JUSTINIANO"), "Diego")
        self.assertEqual(book.team_for("Nicholas Paul Smedra"), "Direct Hit")
        self.assertEqual(book.team_for("Nathaly Elizabeth Molina Benitez"), "Cinthya")
        self.assertEqual(book.team_for("No Team Yet"), "")
        self.assertEqual(book.team_for("Somebody Else"), "")

    def test_no_box_falls_back_to_the_team_column(self):
        g = [r for r in _grid() if "Teams" not in " ".join(r)]
        self.assertEqual(VT.box_teams(g), [])
        self.assertEqual(VT.from_grid(g).teams, ["Akatsuki", "Cinthya", "Diego", "Direct Hit"])

    def test_the_nds_text_gets_one_line_per_team_that_adds_up_to_totals(self):
        book = VT.from_grid(_grid(), "NDS Sales Board")
        sales = {"NATHALY BENITEZ": {"NL": 4},
                 "NICHOLAS SMEDRA": {"NL": 1, "Int Up": 2, "Air": 1},
                 "NEW GUY": {"NL": 1}}
        text = P.scoreboard_text(sales, [], "nds", None, teams=book)
        tail = text.split("TOTALS: 7")[1].strip().splitlines()
        self.assertEqual(tail, ["Cinthya: 4 \U0001F947", "Direct Hit: 2", "Diego: 0",
                                "Unassigned: 1"])
        # no book, no block -- every other NDS office reads as before
        self.assertTrue(P.scoreboard_text(sales, [], "nds", None).endswith("TOTALS: 7"))

    def test_only_carloss_key_reads_the_vantura_board_and_a_failure_is_no_block(self):
        office = mock.Mock(owner="Somebody")
        with mock.patch.object(VT, "for_day", side_effect=AssertionError("read")), \
             mock.patch("automations.icd_alerts.knocks_post._teams_for", return_value="RAF"):
            self.assertEqual(P._text_teams("raf", office, dt.date(2026, 11, 19)), "RAF")
        with mock.patch.object(VT, "for_day", side_effect=RuntimeError("sheets")):
            self.assertIsNone(P._text_teams("carlos-b2batt", office, dt.date(2026, 11, 19)))
        VT._CACHE.clear()
        with mock.patch("automations.recruiting_report.fill.open_by_key",
                        side_effect=RuntimeError("429")):
            self.assertIsNone(VT.for_day(dt.date(2026, 11, 19), log=lambda m: None))
        VT._CACHE.clear()


class WeekBlock(unittest.TestCase):
    """Carlos 2026-11-19: from 8:30pm the text adds each team's week."""

    def _grid_with_days(self):
        g = _grid()
        # Stefany (Diego): Mon 3, Tue 2, Wed 1, Thu 9 (today's cell is ignored)
        g[4][4:8] = ["3", "2", "1", "9"]
        # Nathaly (Cinthya): Mon T, Tue 4
        g[6][4:6] = ["T", "4"]
        return g

    def test_board_days_before_today_plus_todays_live_numbers(self):
        thu = dt.date(2026, 11, 19)
        book = VT.from_grid(self._grid_with_days(), "NDS Sales Board", thu)
        self.assertEqual(book.week_before, {"Diego": 6, "Cinthya": 4})
        lines = VT.week_lines(book, [("Nathaly Benitez", 3), ("Nick Smedra", 1),
                                     ("New Guy", 2)], thu)
        self.assertEqual(lines, ["", "Week (Mon-Thu):", "Cinthya: 7 \U0001F947",
                                 "Diego: 6", "Direct Hit: 1", "Unassigned: 2",
                                 "Office total: 16"])

    def test_only_from_830pm_central(self):
        from zoneinfo import ZoneInfo
        ct = ZoneInfo("America/Chicago")
        self.assertFalse(VT.week_due(dt.datetime(2026, 11, 19, 20, 29, tzinfo=ct)))
        self.assertTrue(VT.week_due(dt.datetime(2026, 11, 19, 20, 30, tzinfo=ct)))
        self.assertTrue(VT.week_due(dt.datetime(2026, 11, 19, 23, 50, tzinfo=ct)))
        self.assertFalse(VT.week_due(dt.datetime(2026, 11, 19, 14, 0, tzinfo=ct)))

    def test_the_text_gets_it_only_for_carlos_and_only_when_due(self):
        thu = dt.date(2026, 11, 19)
        book = VT.from_grid(self._grid_with_days(), "NDS Sales Board", thu)
        office = mock.Mock(campaign="nds")
        sales = {"NATHALY BENITEZ": {"NL": 2, "Air": 1, "Int Up": 3}}
        with mock.patch.object(VT, "week_due", return_value=True):
            block = P._week_team_block("carlos-b2batt", thu, office, sales, None, book)
            self.assertIn("Cinthya: 7", block)            # 4 board + 3 live (no upgrades)
            self.assertEqual(P._week_team_block("raf", thu, office, sales, None, book), "")
        with mock.patch.object(VT, "week_due", return_value=False):
            # Carlos 2026-12-11: every post now, not only from 8:30pm
            self.assertIn("Cinthya: 7", P._week_team_block(
                "carlos-b2batt", thu, office, sales, None, book))
            with mock.patch.object(VT, "WEEK_EVERY_POST", frozenset()):
                self.assertEqual(P._week_team_block(
                    "carlos-b2batt", thu, office, sales, None, book), "")

    def test_carlos_text_has_week_block_but_no_today_teams_or_headcount(self):
        thu = dt.date(2026, 11, 19)
        book = VT.from_grid(self._grid_with_days(), "NDS Sales Board", thu)
        office = mock.Mock(campaign="nds")
        sales = {"NATHALY BENITEZ": {"NL": 2, "Air": 1, "Int Up": 3}}
        with mock.patch.object(P, "_text_teams", return_value=book), \
             mock.patch.object(P, "_text_money", return_value=None), \
             mock.patch.object(P, "_knocks_today") as kt, \
             mock.patch.object(VT, "week_due", return_value=False):
            board, _ = P._standings_board("carlos-b2batt", thu, office, sales,
                                          [], None, mock.Mock(), None)
        kt.assert_not_called()
        self.assertNotIn("Total Reps in the Field", board)
        self.assertNotIn("App per Rep AVG", board)
        before_week = board.split("Week (")[0]
        self.assertNotIn("Cinthya", before_week)        # no today-team lines
        self.assertIn("TOTALS: 3", before_week)
        self.assertTrue(board.rstrip().endswith("Office total: 13"), board)


def _verizon_grid():
    """The Verizon Sales Board tab: same geometry, its own teams (the live
    tab on 2026-12-30: Chacon's, Bautista's, Gary's, Jayden's, Jair's, Edgar's)."""
    hdr = ["#", "REP", "Current Week", "Last Wk", "Monday", "Tuesday", "Wednesday",
           "Thursday", "Friday", "Saturday", "Sunday", "Campaign", "Trainer",
           "Field Status", "Team", "Leadership Status"]

    def rep(i, name, team, days):
        return [str(i), name, "0", "0"] + days + [""] * (7 - len(days)) + \
            ["Verizon", "", "", team, "Level 1"]
    return [["", "", "Verizon Sales Board"], ["WE", "1.3"], [""], hdr,
            rep(1, "Will Bautista", "Bautista's", ["4", "6", "6"]),
            rep(2, "Eric Dylan Reese", "Gary's", ["2", "1", "4"]),
            rep(3, "Robert Lee Nichols", "Chacon's", ["4", "10", ""]),
            rep(4, "Edgar Camunez", "Edgar's", ["", "X", "0"]),
            rep(5, "Cesar Augusto Barco Montalvo", "", ["", "0", "1"]),
            ["", "Verizon", "38", "0"] + [""] * 7 + ["Verizon"],
            [""],
            ["", "Teams \u2014 Current Week", "Apps", "Total Head Count"],
            ["", "Verizon", "38", "5"],
            ["", "Chacon's", "14", "1"],
            ["", "Bautista's", "16", "1"],
            ["", "Gary's", "7", "1"],
            ["", "Edgar's", "0", "1"],
            ["", "Unaccounted For", "1", "1"]]


class VerizonText(unittest.TestCase):
    """Carlos 2026-12-30: Nico's Verizon text gets the AT&T text's week-by-team
    block, off the Verizon Sales Board tab, in place of the headcount block."""

    def test_nicos_key_reads_the_verizon_tab_of_the_same_workbook(self):
        self.assertEqual(VT.campaign_for("nicolas"), "Verizon")
        self.assertEqual(VT.campaign_for("carlos-b2batt"), "NDS")
        self.assertIn("nicolas", VT.WEEK_EVERY_POST)
        office = mock.Mock(owner="Nicolas Murrugarra")
        with mock.patch.object(VT, "for_day", return_value="BOOK") as fd:
            self.assertEqual(P._text_teams("nicolas", office, dt.date(2026, 12, 30)), "BOOK")
        self.assertEqual(fd.call_args.kwargs["campaign"], "Verizon")
        self.assertEqual(fd.call_args.kwargs["office"], "nicolas")
        # the live read opens the Verizon board, and each tab has its own cache
        VT._CACHE.clear()
        ws = mock.Mock(title="Verizon Sales Board")
        ws.get.return_value = _verizon_grid()
        with mock.patch("automations.recruiting_report.fill.open_by_key"), \
             mock.patch("automations.vantura_boards.board_ws", return_value=ws) as bw:
            book = VT.for_day(dt.date(2026, 12, 30), log=lambda m: None,
                              campaign="Verizon", office="nicolas")
        self.assertEqual(bw.call_args.args[1], "Verizon")
        self.assertEqual(book.teams, ["Chacon's", "Bautista's", "Gary's", "Edgar's"])
        self.assertNotIn("book:NDS", VT._CACHE)
        VT._CACHE.clear()

    def test_week_block_counts_lines_and_the_board_days_before_today(self):
        wed = dt.date(2026, 12, 30)
        book = VT.from_grid(_verizon_grid(), "Verizon Sales Board", wed, office="nicolas")
        # Cesar's 1 is in today's cell, so it is not a board day before today
        self.assertEqual(book.week_before, {"Bautista's": 10, "Gary's": 3, "Chacon's": 14})
        office = mock.Mock(campaign="verizon")
        # the relay's names, as the text shows them; Cesar has no team row
        sales = {"WILLIAM BAUTISTA": {"Lines": 6, "Sales": 2},
                 "ERIC REESE": {"Lines": 4, "Sales": 1},
                 "CESAR": {"Lines": 1, "Sales": 1}}
        with mock.patch.object(VT, "week_due", return_value=False):
            block = P._week_team_block("nicolas", wed, office, sales, None, book)
        self.assertEqual(block.strip().splitlines(), [
            "Week (Mon-Wed):", "Bautista's: 16 \U0001F947", "Chacon's: 14", "Gary's: 7",
            "Edgar's: 0", "Unassigned: 1", "Office total: 38"])

    def test_nicos_text_ends_with_the_week_block_and_has_no_headcount(self):
        wed = dt.date(2026, 12, 30)
        book = VT.from_grid(_verizon_grid(), "Verizon Sales Board", wed, office="nicolas")
        office = mock.Mock(campaign="verizon")
        sales = {"WILLIAM BAUTISTA": {"Lines": 6, "Sales": 2},
                 "ERIC REESE": {"Lines": 4, "Sales": 1}}
        with mock.patch.object(P, "_text_teams", return_value=book), \
             mock.patch.object(P, "_text_money", return_value=None), \
             mock.patch.object(P, "_knocks_today") as kt:
            board, _ = P._standings_board("nicolas", wed, office, sales,
                                          ["WILLIAM BAUTISTA"], None, mock.Mock(), None)
        kt.assert_not_called()
        for gone in ("Total Reps in the Field", "Reps that got on the Board",
                     "Reps that rolled a Zero", "% of Reps on the Board", "App per Rep AVG"):
            self.assertNotIn(gone, board)
        head, week = board.split("Week (Mon-Wed):")
        self.assertIn("Apps: 10", head)
        self.assertIn("TOTALS: 10", head)
        self.assertTrue(board.rstrip().endswith("Office total: 37"), board)


class SoldUnderWeek(unittest.TestCase):
    @mock.patch.dict("automations.icd_alerts.rep_names.SOLD_UNDER_FROM", {}, clear=True)
    def test_a_login_carrying_someone_elses_week_counts_for_the_real_seller(self):
        from automations.icd_alerts import rep_names as RN
        g = _grid()
        g.insert(9, ["9", "Esmeralda Gonzalez", "0", "0", "X", "2", "5", "8", "", "", "",
                     "NDS", "", "", "Cinthya", "Level 1", ""])
        g.insert(10, ["10", "Jacob Ortega", "0", "0", "", "", "", "", "", "", "",
                      "NDS", "", "", "Jacob", "Level 1", ""])
        with mock.patch.dict(RN.SOLD_UNDER, {("carlos-b2batt", "2026-11-18"):
                                             {"ESMERALDA": "Jacob Ortega"}}, clear=True):
            book = VT.from_grid(g, "NDS Sales Board", dt.date(2026, 11, 19))
        # Tue 2 stays Esmeralda's (Cinthya); Wed 5 was Jacob's; Thu = today, unread
        self.assertEqual(book.week_before, {"Cinthya": 2, "Jacob": 5})


if __name__ == "__main__":
    unittest.main()
