"""Out of Bounds's three weeks: pinned by the URL, read off either row markup.

Run: python -m unittest automations.b2b_metrics.test_oob_weeks
"""
import datetime as dt
import unittest
from urllib.parse import parse_qs, urlparse

from automations.b2b_metrics import capture as C

MON = dt.date(2026, 12, 14)


class El:
    def __init__(self, checked=None, **attrs):
        self.attrs, self.checked = attrs, checked
        self.first = self

    def get_attribute(self, k):
        return self.attrs.get(k.replace("-", "_"))

    def locator(self, _sel):
        return self

    def count(self):
        return 0 if self.checked is None else 1

    def is_checked(self):
        return self.checked


class Box:
    def __init__(self, texts):
        self.texts = texts

    def frame_locator(self, _s):
        return self

    locator = frame_locator

    def count(self):
        return len(self.texts)

    def nth(self, i):
        return Box([self.texts[i]])

    def inner_text(self, timeout=0):
        return self.texts[0]


class Weeks(unittest.TestCase):
    def test_monday_window_in_one_param(self):
        u = C._with_week("https://t/x?Owner=A", "Week", MON, "iso", 3)
        self.assertEqual(parse_qs(urlparse(u).query)["Week"],
                         ["2026-12-13,2026-12-06,2026-11-29"])

    def test_single_week_unchanged(self):
        u = C._with_week("https://t/x", "Week", MON, "iso")
        self.assertEqual(parse_qs(urlparse(u).query)["Week"], ["2026-12-13"])

    def test_row_state_either_markup(self):
        self.assertTrue(C.row_is_on(El(aria_checked="true")))
        self.assertFalse(C.row_is_on(El(aria_checked="false")))
        self.assertTrue(C.row_is_on(El(aria_selected="true")))
        self.assertTrue(C.row_is_on(El(checked=True)))
        self.assertFalse(C.row_is_on(El()))

    def test_landed_needs_the_box_not_the_table(self):
        self.assertTrue(C.multi_week_landed(
            Box(["(All)", "JAMIS GARAY", "(Multiple values)"])))
        self.assertFalse(C.multi_week_landed(
            Box(["(Multiple values)", "12/13/2026"])))
        self.assertFalse(C.multi_week_landed(Box(["(All)", "(None)"])))


if __name__ == "__main__":
    unittest.main()
