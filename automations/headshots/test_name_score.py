"""Who counts as the same person -- caption name vs OwnerVille's.

    python -m unittest automations.headshots.test_name_score
"""
import unittest

from automations.headshots.ov_upload import _MIN_SCORE, _MIN_SCORE_OTHER, _name_score as s


class NicknameInCaption(unittest.TestCase):
    """2026-12-07: "Jesus Jay Ortiz" came back "not found" for OwnerVille's
    "Jesus Ortiz" -- the extra word dragged it to 0.85."""

    def test_extra_word_in_the_caption_matches(self):
        self.assertGreaterEqual(s("Jesus Jay Ortiz", "Jesus Ortiz"), _MIN_SCORE_OTHER)

    def test_the_nickname_alone_is_not_him(self):
        self.assertLess(s("Jesus Jay Ortiz", "Jay Ortiz"), _MIN_SCORE)

    def test_a_different_first_name_is_not_him(self):
        self.assertLess(s("Jesus Jay Ortiz", "Diego Ortiz"), _MIN_SCORE)
        self.assertLess(s("Jesus Jay Ortiz", "Sage Ortiz"), _MIN_SCORE)

    def test_exact_still_wins(self):
        self.assertGreater(s("Jesus Jay Ortiz", "Jesus Jay Ortiz"),
                           s("Jesus Jay Ortiz", "Jesus Ortiz"))

    def test_older_rules_unchanged(self):
        self.assertEqual(s("Raymond Carriere", "Raymond Joseph Carriere Jr"), 0.95)
        self.assertGreaterEqual(s("Kassidy Sedestyen Eaves", "Kassidy Sebestyen-Eaves"), _MIN_SCORE_OTHER)
        self.assertLess(s("Ana Gonzalez", "Ana Griffin"), _MIN_SCORE)


if __name__ == "__main__":
    unittest.main()
