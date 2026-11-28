"""icd_alerts.vantura_revenue + the NDS standings text's $ -- no IO.

Carlos 2026-11-28: "i would want it in the text chain in the a players and
leaders text chain. i could be in the () like this - (2NL, $800)".
"""
import datetime as dt
import unittest
from unittest import mock

from automations.icd_alerts import post as P
from automations.icd_alerts import vantura_revenue as VR

SAT = dt.date(2026, 11, 28)
HDR = ["Day", "SaraPlus Name", "Footprint", "Phone Lines", "Revenue", "Orders", "Port Rate", "Air Rate", "Updated"]
TAB = [HDR,
       ["2026-11-28", "ANAIRT TRIANA", "IF", "6", "1248", "1", "193", "93", "2026-11-28T15:05:00"],
       ["2026-11-28", "Stefany Michelle Zaldivar Justiniano", "OOF", "4", "912", "1", "213", "93", "x"],
       ["2026-11-28", "CINTHYA REYES", "IF", "0", "0", "0", "193", "93", "x"],
       ["2026-11-28", "*", "OOF", "0", "0", "0", "213", "93", "x"],
       ["2026-11-27", "OLD REP", "OOF", "9", "9999", "3", "213", "93", "x"],
       ["", "", "", "", "", "", "", "", ""]]


class Money(unittest.TestCase):
    def money(self):
        return VR.money_for(*VR.parse(TAB, SAT))

    def test_priced_lines_are_the_tabs(self):
        m = self.money()
        self.assertEqual(m("ANAIRT TRIANA", 6, 0), 1248)
        self.assertEqual(m("STEFANY MICHELLE ZALDIVAR JUSTINIANO", 4, 0), 912)   # any case

    def test_lines_the_report_has_not_shown_yet_at_the_port_rate(self):
        m = self.money()
        self.assertEqual(m("ANAIRT TRIANA", 8, 0), 1248 + 2 * 193)      # in footprint
        self.assertEqual(m("CINTHYA REYES", 2, 0), 2 * 193)             # first sale, not priced yet
        self.assertEqual(m("SOMEBODY NEW", 2, 0), 2 * 213)              # not on the tab: '*' row
        self.assertEqual(m("ANAIRT TRIANA", 6, 1), 1248 + 93)           # Air is not on the report

    def test_nothing_is_none_and_old_days_are_ignored(self):
        m = self.money()
        self.assertIsNone(m("NOBODY", 0, 0))
        self.assertEqual(m("OLD REP", 1, 0), 213)                       # yesterday's row ignored

    def test_off_until_enabled(self):
        with mock.patch.object(VR, "ENABLED", False):
            self.assertIsNone(VR.for_day(SAT, log=lambda _m: None))


class Text(unittest.TestCase):
    def test_the_dollar_rides_in_the_parentheses(self):
        sales = {"ANAIRT TRIANA": {"Int": 0, "Int Up": 0, "DTV": 0, "NL": 6, "Air": 0},
                 "CINTHYA REYES": {"Int": 0, "Int Up": 1, "DTV": 0, "NL": 2, "Air": 1}}
        m = VR.money_for(*VR.parse(TAB, SAT))
        out = P.scoreboard_text(sales, ["CINTHYA REYES"], campaign="nds", money=m)
        lines = out.split("\n")
        self.assertEqual(lines[0], "Anairt Triana 6 (6 NL, $1,248)")
        self.assertEqual(lines[1], "Cinthya Reyes 3 (1 Air, 2 NL, $479) \U0001F525")   # 2 x 193 + 93
        self.assertIn("\U0001F3C6 TOTALS: 9", out)

    def test_no_money_is_the_text_as_before(self):
        sales = {"ANAIRT TRIANA": {"NL": 6, "Air": 0}}
        self.assertEqual(P.scoreboard_text(sales, [], campaign="nds").split("\n")[0], "Anairt Triana 6 (6 NL)")
        boom = mock.Mock(side_effect=RuntimeError("x"))
        self.assertEqual(P.scoreboard_text(sales, [], campaign="nds", money=boom).split("\n")[0],
                         "Anairt Triana 6 (6 NL)")

    def test_only_carlos_office_asks(self):
        with mock.patch.object(VR, "for_day", return_value="FN") as fd:
            self.assertIsNone(P._text_money("raf", SAT))
            self.assertEqual(P._text_money("carlos-b2batt", SAT), "FN")
        fd.assert_called_once()


if __name__ == "__main__":
    unittest.main()
