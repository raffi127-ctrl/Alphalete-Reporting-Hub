"""python -m unittest automations.alphalete_production.test_new_year_week"""
import datetime as dt
import unittest

from automations.energy_slack_fill.run import week_of


def tab(text):
    return [[], [], ["", "#", text]]


class WeekOf(unittest.TestCase):
    def days(self, text, *days):
        return [week_of(tab(text), dt.date(*d)) for d in days]

    def test_week_over_new_year(self):
        self.assertEqual(
            self.days("WE 12/28 - 1/3", (2026, 12, 27), (2026, 12, 28), (2026, 12, 31),
                      (2027, 1, 1), (2027, 1, 3), (2027, 1, 4)),
            [False, True, True, True, True, False])

    def test_ordinary_week(self):
        self.assertEqual(
            self.days("WE 8/3- 8/9", (2026, 8, 2), (2026, 8, 3), (2026, 8, 9), (2026, 8, 10)),
            [False, True, True, False])


if __name__ == "__main__":
    unittest.main()
