import unittest

from automations.override_bulletin import compare as C
from automations.override_bulletin import fill as F

GRID = [["ALL ORG OVERRIDES", "", "12.20.26"], ["Ana Paz", "YES", "$30.00"],
        ["Total", "", "$30.00"], ["", "", ""],
        ["CAPTAIN/SPECIAL OVERRIDES ONLY", "", "12.20.26"],
        ["Ana Paz", "", "$10.00"], ["Captain Override", "", "$10.00"],
        ["Total", "", "$10.00"], ["", "", ""]]


class WS:
    title = "x"

    def get_all_values(self):
        return GRID


class CaptainTotalRow(unittest.TestCase):
    """Eve 2026-12-25: a Total line under the captain/special table, to check by
    eye. It is not a captain."""

    def test_not_a_captain(self):
        self.assertEqual(F.read_captains(WS()),
                         {"ana paz": {"total": 6, "captain": 7, "special": None}})

    def test_not_compared_and_org_total_kept(self):
        _w, out = C.read_tab(WS(), None)
        self.assertNotIn(("cap", "total"), out)
        self.assertEqual(out[("org", "total")]["cells"]["12.20.26"], 30.0)


if __name__ == "__main__":
    unittest.main()
