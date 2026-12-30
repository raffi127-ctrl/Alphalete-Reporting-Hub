"""Retail NL never counts upgrades, whatever the Tableau custom view saved. Offline."""
import datetime as dt
import unittest
from pathlib import Path
from unittest import mock

from automations.org_sales_board import sara_pull as sp

M, T = dt.date(2026, 12, 28), dt.date(2026, 12, 29)
FULL = {"amjad": {"Wireless Lines": {M: 41, T: 7}, "Internet": {M: 3, T: 1}},
        "only upgrades": {"Wireless Lines": {M: 2}}}
LINES = {"amjad": {"Wireless Lines": {M: 40, T: 7}, "Internet": {M: 0, T: 0}}}


class MergeTest(unittest.TestCase):
    def test_lines_filtered_internet_kept(self):
        out = sp.merge_new_lines(FULL, LINES)
        self.assertEqual(out["amjad"], {"Wireless Lines": {M: 40, T: 7},
                                        "Internet": {M: 3, T: 1}})
        self.assertEqual(out["only upgrades"]["Wireless Lines"], {M: 0})

    def test_filter_that_returns_nothing_is_an_error(self):
        with self.assertRaises(RuntimeError):
            sp.merge_new_lines(FULL, {})

    def test_filter_goes_in_the_url(self):
        seen = []
        with mock.patch("automations.shared.tableau_patchright."
                        "download_crosstab_patchright",
                        side_effect=lambda url, *a, **k: seen.append((url, a[1].name))):
            for tn in ("", sp.NEW_LINE_TN_TYPES):
                sp.pull_retail_crosstab(Path("output"), None, today=dt.date(2026, 12, 30),
                                        logfn=lambda *_: None, tn_types=tn)
        self.assertNotIn("TN%20Type", seen[0][0])
        self.assertTrue(seen[1][0].endswith("&TN%20Type=new,port"))
        self.assertNotEqual(seen[0][1], seen[1][1])


if __name__ == "__main__":
    unittest.main()
