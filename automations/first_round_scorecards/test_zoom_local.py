import unittest

from automations.first_round_scorecards import zoom_local as z

VTT = """WEBVTT


00:00:00.696 --> 00:00:01.240
Okay, perfect.

00:00:03.544 --> 00:00:20.544
Our hiring process has two steps.
This is the first one.

00:01:05.000 --> 00:01:06.000
Yes, ma'am.
"""


class VttTest(unittest.TestCase):
    def test_cues_become_unlabeled_lines(self):
        self.assertEqual(z.vtt_lines(VTT), [
            "[00:00:00] ?: Okay, perfect.",
            "[00:00:03] ?: Our hiring process has two steps. This is the first one.",
            "[00:01:05] ?: Yes, ma'am.",
        ])

    def test_empty(self):
        self.assertEqual(z.vtt_lines("WEBVTT\n\n"), [])


class PartTest(unittest.TestCase):
    def test_with_magic(self):
        self.assertEqual(z.part_number("video11619521492.vtt", "619521492"), 11)
        self.assertEqual(z.part_number("video1619521492.vtt", "619521492"), 1)

    def test_not_a_part(self):
        self.assertEqual(z.part_number("chat.txt", "619521492"), 0)


class NaturalTest(unittest.TestCase):
    def test_phone_memos_sort_by_number(self):
        names = ["Potos\u00ed 61.m4a", "Potos\u00ed 9.m4a", "Potos\u00ed 55.m4a"]
        self.assertEqual(sorted(names, key=z._natural),
                         ["Potos\u00ed 9.m4a", "Potos\u00ed 55.m4a", "Potos\u00ed 61.m4a"])


if __name__ == "__main__":
    unittest.main()
