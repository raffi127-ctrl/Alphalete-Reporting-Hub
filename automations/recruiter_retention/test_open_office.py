"""The office switch gets a second try, and a no is never read past.

    python -m unittest automations.recruiter_retention.test_open_office
"""
import unittest
from unittest import mock

from automations.recruiter_retention import run as R


class OpenOffice(unittest.TestCase):
    def go(self, *answers):
        with mock.patch.object(R.fo, "_switch_office", side_effect=answers) as sw, \
             mock.patch.object(R.fo, "_reload_console") as reload:
            R._open_office(object())
        return sw.call_count, reload.call_count

    def test_first_try_is_enough(self):
        self.assertEqual(self.go(True), (1, 0))

    def test_a_missed_click_is_tried_again(self):
        self.assertEqual(self.go(TimeoutError("would not take a click"), True), (2, 1))

    def test_twice_is_a_failure(self):
        with self.assertRaises(TimeoutError):
            self.go(TimeoutError("a"), TimeoutError("b"))
        with self.assertRaises(RuntimeError):
            self.go(False, False)


if __name__ == "__main__":
    unittest.main()
