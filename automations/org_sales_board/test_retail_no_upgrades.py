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


class LayoutTest(unittest.TestCase):
    """The crosstab with and without the 'ICD Owner Name' column reads the same."""
    WITH = ('\t\t\tOrder Date\tOrder Date\n'
            'Owner & Office \tICD Owner Name\t\tMon (12-28)\tTue (12-29)\n'
            '"AMJAD MALHAS\n[lmg consulting, inc.]"\tAmjad Malhas\tWireless Lines\t40\t7\n')
    WITHOUT = ('\t\tOrder Date\tOrder Date\n'
               'Owner & Office \t\tMon (12-28)\tTue (12-29)\n'
               '"AMJAD MALHAS\n[lmg consulting, inc.]"\tWireless Lines\t40\t7\n')

    # Something sits between the owner and the measure.
    EXTRA = ('\t\t\tOrder Date\tOrder Date\n'
             'Owner & Office \t\t\tMon (12-28)\tTue (12-29)\n'
             '"AMJAD MALHAS\n[lmg consulting, inc.]"\tx\tWireless Lines\t40\t7\n')

    def test_no_measure_column_is_an_error_not_a_zero(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "x.csv"
            f.write_text(self.WITHOUT.replace("Wireless Lines", "x"), encoding="utf-16")
            with self.assertRaises(RuntimeError):
                sp.parse_sara_crosstab_byday(f, today=dt.date(2026, 12, 30))

    def test_both_layouts(self):
        import tempfile
        for text in (self.WITH, self.WITHOUT, self.EXTRA):
            with tempfile.TemporaryDirectory() as d:
                f = Path(d) / "x.csv"
                f.write_text(text, encoding="utf-16")
                self.assertEqual(
                    sp.parse_sara_crosstab_byday(f, today=dt.date(2026, 12, 30)),
                    {"amjad malhas": {"Wireless Lines": {M: 40, T: 7}}})


if __name__ == "__main__":
    unittest.main()
