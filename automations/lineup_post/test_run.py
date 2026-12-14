import datetime as dt
import unittest
from unittest import mock

from automations.lineup_post import run as R

GRID = [
    ["", "Saturday"],
    ["#", "Car Ride Leader #1", "Car Ride #2", "Car Ride #3", "Car Ride #4", "Car Ride #5", "New T?"],
    ["1", "Jordan Castillo", "Ivan Munoz", "", "", "", "x"],
    ["2", "", "", "", "", ""],
    ["3", "Rhea McKee ", "Jesus  Galvan", "", "", "Auryn Deter"],
    ["", "", "", "", "", "", "", "Mainly Fiber Doors need updated"],
    ["", "Rep names from \nSales Board", "FFP"],
]


class LineupTest(unittest.TestCase):
    def test_box_found_by_header_and_empty_rows_skipped(self):
        hdr, last_col, rows = R.find_box(GRID)
        self.assertEqual((hdr, last_col), (2, 6))
        self.assertEqual([r for r, _, _ in rows], [3, 5])
        self.assertEqual(rows[1][2], ["Rhea McKee", "Jesus Galvan", "Auryn Deter"])

    def test_text_is_only_the_leaders_one_per_line(self):
        _, _, rows = R.find_box(GRID)
        self.assertEqual(R.names_text(rows), "Jordan Castillo\nRhea McKee")

    def test_crossed_out_leader_gives_way_to_next_name_on_the_row(self):
        _, _, rows = R.find_box(GRID, struck={(3, 2)})
        self.assertEqual(R.names_text(rows), "Ivan Munoz\nRhea McKee")

    def test_row_with_everyone_crossed_out_is_left_out(self):
        _, _, rows = R.find_box(GRID, struck={(3, 2), (3, 3)})
        self.assertEqual(R.names_text(rows), "Rhea McKee")

    def test_message_has_the_reminder_on_top_then_the_leaders(self):
        _, _, rows = R.find_box(GRID)
        msg = R.names_message(rows)
        self.assertTrue(msg.startswith("Please talk to everyone in you car ride"))
        self.assertTrue(msg.endswith("AD = Add doors\n\n\n\nJordan Castillo\nRhea McKee"))

    def test_reminder_uses_real_emojis_for_imessage(self):
        self.assertIn("✅ = You and your car ride", R.NAMES_REMINDER)
        self.assertIn("❌ = You want new territory", R.NAMES_REMINDER)
        self.assertNotIn(":white_check_mark:", R.NAMES_REMINDER)

    def test_reminder_alone_never_goes_out(self):
        _, _, rows = R.find_box(GRID, struck={(3, 2), (3, 3), (5, 2), (5, 3), (5, 6)})
        self.assertEqual(R.names_message(rows), "")

    # -- Raf 2026-12-14: Spectrum has its own chat -------------------------
    PROG = [
        ["#", "Car Ride Leader #1", "Car Ride #5", "Notes", "Program "],
        ["1", "Ana", "", "", ""],
        ["2", "Bill", ""],
        ["3", "", "", "", "Spectrum"],
        ["4", "Jay", "", "", " spectrum "],
        ["5", "Leo", "", "", "Spectrum"],
        ["6", "Macie", "", "", "AT&T"],
    ]

    def _split(self, grid):
        hdr, _, rows = R.find_box(grid)
        return R.split_by_program(grid, hdr, rows)

    def test_program_column_decides_and_blank_is_att(self):
        split, found = self._split(self.PROG)
        self.assertTrue(found)
        self.assertEqual(R.names_text(split[R.ATT]), "Ana\nBill\nMacie")
        self.assertEqual(R.names_text(split[R.SPECTRUM]), "Jay\nLeo")

    def test_no_program_column_is_everyone_att_and_said(self):
        split, found = self._split(GRID)
        self.assertFalse(found)
        self.assertEqual(len(split[R.ATT]), 2)
        self.assertEqual(split[R.SPECTRUM], [])

    def test_blank_program_takes_the_campaign_of_the_sales_board(self):
        board = [["", "", "", "Campaign"], ["", "#", "WE 12/14 - 12/20", ""],
                 ["", "1", "Bill (Wk 2)", "Spectrum"], ["", "2", "Ana", "ATT"],
                 ["", "3", "Jay", "ATT"], ["", "", "Macie", "Spectrum"]]
        hdr, _, rows = R.find_box(self.PROG)
        split, _ = R.split_by_program(self.PROG, hdr, rows, R.board_campaigns(board))
        # Bill: blank, board says Spectrum. Jay: the Line Up wins over the board.
        self.assertEqual(R.names_text(split[R.SPECTRUM]), "Bill\nJay\nLeo")
        self.assertEqual(R.names_text(split[R.ATT]), "Ana\nMacie")

    def _send(self, post, sent=None):
        split, _ = self._split(self.PROG)
        sent = {} if sent is None else sent
        with mock.patch.object(R, "_sent", lambda: sent), \
                mock.patch.object(R, "_mark", lambda k: sent.__setitem__(k, "x")):
            return R.send_names(split, dt.date(2026, 12, 14), True, False, post), sent

    def test_each_chat_gets_only_its_own_people(self):
        post = mock.Mock()
        rc, _ = self._send(post)
        self.assertEqual(rc, 0)
        got = {c.args[0]: c.args[1] for c in post.send_text_to_group.call_args_list}
        self.assertEqual(set(got), {"Car Ride Leaders", "SPECTRUM CAR RIDE"})
        self.assertNotIn("Jay", got["Car Ride Leaders"])
        self.assertTrue(got["SPECTRUM CAR RIDE"].endswith("AD = Add doors\n\n\n\nJay\nLeo"))

    def test_one_chat_failing_does_not_stop_or_double_the_other(self):
        post = mock.Mock()
        post.send_text_to_group.side_effect = [RuntimeError("no group"), mock.MagicMock()]
        rc, sent = self._send(post)
        self.assertEqual(rc, 1)
        self.assertEqual(list(sent), ["2026-12-14|names|Spectrum"])
        again = mock.Mock()
        rc, _ = self._send(again, sent)
        self.assertEqual([c.args[0] for c in again.send_text_to_group.call_args_list],
                         ["Car Ride Leaders"])

    def test_tab_is_this_weeks_sunday(self):
        self.assertEqual(R.tab_name(dt.date(2026, 10, 22)), "Line Up WE 10.25")
        self.assertEqual(R.tab_name(dt.date(2026, 10, 25)), "Line Up WE 10.25")


if __name__ == "__main__":
    unittest.main()
