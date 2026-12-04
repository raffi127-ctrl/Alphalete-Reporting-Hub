"""The New Starts box's last day block stops at the next header (2026-12-04)."""
import unittest

from automations.terminated_reps import board as BD


class BoxBlocks(unittest.TestCase):
    def test_saturday_stops_before_gender(self):
        days = [(10, 0), (21, 1), (32, 2), (43, 3), (54, 4), (65, 5)]
        got = BD._blocks(days, labels=[3, 4, 9, 66, 67, 68])
        self.assertEqual(got[-1], (5, 65, 65))
        self.assertEqual(got[0], (0, 10, 20))

    def test_no_labels_keeps_the_old_width(self):
        days = [(10, 0), (21, 1), (32, 2)]
        self.assertEqual(BD._blocks(days)[-1], (2, 32, 42))


if __name__ == "__main__":
    unittest.main()
