"""A rep with two last names is found by the first one, not mixed up with
somebody else who ends in it (Rayner Ramirez, form row 467, 2026-12-24)."""
import unittest

from automations.alphalete_sales_board import calc

BOARD = ["Yuliza Ramirez (Wk 2)", "Rayner Ramirez Delgado (NC)", "Alec Bereza (Wk 2)"]


class TwoLastNames(unittest.TestCase):
    def test_first_last_name_finds_the_right_rep(self):
        self.assertEqual(calc.match_name("Rayner Ramirez ", BOARD)[0], BOARD[1])

    def test_exact_name_still_wins(self):
        self.assertEqual(calc.match_name("Yuliza Ramirez", BOARD)[0], BOARD[0])

    def test_last_name_only_match_is_unchanged(self):
        self.assertEqual(calc.match_name("Alexander Bereza", BOARD)[0], BOARD[2])

    def test_two_whole_matches_do_not_pick_one(self):
        board = ["Ana Ruiz Lopez", "Ana Ruiz Diaz"]
        self.assertIsNone(calc.match_name("Ana Ruiz", board)[0])


if __name__ == "__main__":
    unittest.main()
