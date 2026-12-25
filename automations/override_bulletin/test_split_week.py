import datetime as dt
import unittest
from unittest import mock

from automations.override_bulletin import backtrack as B
from automations.override_bulletin import pulls as P
from automations.override_bulletin import run as R

P13 = [["", "", "Total", "12/13/2026", "12/06/2026"],
       ["ANA PAZ", "X", "$30.00", "$10.00", "$20.00"],
       ["LUIS REY", "X", "$7.00", "$3.00", "$4.00"]]
P12 = [["", "", "Total", "12/06/2026", "11/29/2026"],
       ["ANA PAZ", "X", "$6.50", "$1.50", "$5.00"]]


class SplitWeek(unittest.TestCase):
    """The week on a period change is published half in each one."""

    def test_fill_sums_both_periods(self):
        got = R.org_week_amounts([P13, P12], "12/6/2026")
        self.assertEqual(got, {"ana paz": 21.5, "luis rey": 4.0})
        self.assertEqual(R.org_week_amounts([P13, P12], "12/13/2026")["ana paz"], 10.0)
        with self.assertRaises(ValueError):
            R.org_week_amounts([P13], "1/3/2027")

    def test_backtrack_sums_both_periods(self):
        got, used = B.regular_for_week("12.6.26", period="Period 2026-13", cache={
            "Period 2026-13": P13, "Period 2026-12": P12, "Period 2026-11": None})
        self.assertEqual(got["ana paz"], 21.5)
        self.assertEqual(used, ["Period 2026-13", "Period 2026-12"])

    def test_backtrack_across_the_year(self):
        cache = {"Period 2027-1": [["", "", "T", "12/27/2026"], ["ANA PAZ", "", "", "$8"]],
                 "Period 2026-13": [["", "", "T", "12/27/2026"], ["ANA PAZ", "", "", "$2"]],
                 "Period 2026-12": None, "Period 2026-11": None}
        got, _ = B.regular_for_week("12.27.26", period="Period 2027-1", cache=cache)
        self.assertEqual(got["ana paz"], 10.0)

    def test_period_year(self):
        self.assertEqual(R.period_year("12.27.26", 13), 2026)
        self.assertEqual(R.period_year("12.27.26", 1), 2027)
        self.assertEqual(R.period_year("1.3.27", 13), 2026)
        self.assertEqual(R.period_year("1.3.27", 1), 2027)
        self.assertEqual(R.period_year("7.19.26", 8), 2026)

    def test_first_friday_of_january_reads_last_year(self):
        asked = []

        def dl(url, *a, **k):
            asked.append(url)
            if "2026-13" not in url.replace("%20", " "):
                raise RuntimeError("empty")
        with mock.patch("automations.shared.tableau_patchright."
                        "download_crosstab_patchright", dl), \
                mock.patch.object(P, "read_crosstab", lambda p: P13):
            weeks, per, rows = R._scan_summary(None, __import__("pathlib").Path("."),
                                               today=dt.date(2027, 1, 1))
        self.assertEqual((weeks[0], per["12.13.26"], list(rows)), ("12.13.26", 13, [13]))
        self.assertTrue(any("2026-12" in u for u in asked))


if __name__ == "__main__":
    unittest.main()
