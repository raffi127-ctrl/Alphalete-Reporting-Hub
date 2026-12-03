"""python -m unittest automations.spectrum_order_log.test_run"""
import datetime as dt
import unittest
from pathlib import Path

from automations.spectrum_order_log import run


class MergeWeeks(unittest.TestCase):
    def test_columns_matched_by_name_and_duplicates_dropped(self):
        a = (["Unique Id", "Rep Name"], [["1", "Ann"], ["2", "Bo"]])
        b = (["Rep Name", "Unique Id"], [["Cy", "3"], ["Bo", "2"]])
        fields, rows = run.merge_weeks([a, b])
        self.assertEqual(fields, ["Unique Id", "Rep Name"])
        self.assertEqual(rows, [["1", "Ann"], ["2", "Bo"], ["3", "Cy"]])

    def test_field_missing_from_one_week_is_blank(self):
        a = (["Unique Id", "PIA $"], [["1", "5"]])
        b = (["Unique Id"], [["2"]])
        _, rows = run.merge_weeks([a, b])
        self.assertEqual(rows, [["1", "5"], ["2", ""]])


class WeekUrl(unittest.TestCase):
    def test_one_week(self):
        self.assertTrue(run.week_url([dt.date(2026, 12, 5)]).endswith(
            "OrderLog?Sale%20Week=2026-12-05"))

    def test_whole_window_unchanged(self):
        today = dt.date(2026, 12, 1)
        self.assertEqual(run.orderlog_url(today), run.week_url(run.sale_weeks(today)))
        self.assertIn("2026-12-05,2026-11-28", run.orderlog_url(today))


class ProgramStartWindow(unittest.TestCase):
    def test_window_runs_from_program_start_to_yesterday(self):
        first, end = run.window(dt.date(2027, 2, 10))
        self.assertEqual(first, run.PROGRAM_START)
        self.assertEqual(end, dt.date(2027, 2, 9))

    def test_weeks_reach_back_to_first_sale_week(self):
        weeks = run.sale_weeks(dt.date(2027, 2, 10))
        self.assertIn(dt.date(2026, 11, 21), weeks)
        self.assertIn(dt.date(2026, 11, 14), weeks)
        self.assertEqual(min(weeks), dt.date(2026, 11, 14))


class EmptyWeek(unittest.TestCase):
    def test_week_without_data_dictionary_is_none_not_a_crash(self):
        from unittest import mock
        from automations.spectrum_order_log import probe
        with mock.patch.object(probe, "_split_bootstrap", return_value=[{"secondaryInfo": {"x": 1}}]), \
             mock.patch.object(probe, "_tables_from_bootstrap", side_effect=KeyError("dataDictionary")):
            self.assertIsNone(run._table_from(["body"]))



class GigRenameTest(unittest.TestCase):
    def test_gig_type_read_in_place_of_gig_ind(self):
        fields = [f for f, _ in run.COLUMNS]
        fields[fields.index("Gig+ Ind")] = "Gig+ Type"
        fields.append("Blank")
        row = ["x"] * len(fields)
        row[fields.index("Gig+ Type")] = "Gig+ 1G"
        out = run.shape(fields, [row])
        self.assertEqual(out[0]["Gig+"], "Gig+ 1G")

    def test_truly_missing_column_still_fails(self):
        fields = [f for f, _ in run.COLUMNS if f != "Gig+ Ind"]
        with self.assertRaises(RuntimeError):
            run.shape(fields, [])

class InstallWeeks(unittest.TestCase):
    """Raf 12/03: 'The install date should be added' — rep tabs group by INSTALL week."""
    def _rec(self, **kw):
        rec = {h: "" for _, h in run.COLUMNS}
        rec.update({"Rep": "Ann Lee", "Status": "Installed", "Sale Week": "11/28/2026",
                    "Sale Date": "11/24/2026", "Customer Name": "X",
                    "Product Type": "Internet", "Package": "P"})
        rec.update(kw)
        return rec

    def _text(self, recs):
        import tempfile
        from openpyxl import load_workbook
        with tempfile.TemporaryDirectory() as d:
            p = run.to_xlsx(recs, Path(d) / "x.xlsx", dt.date(2026, 12, 3))
            ws = load_workbook(p)["Ann Lee"]
            return " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)

    def test_install_week_is_sun_to_sat(self):
        self.assertEqual(run.install_week(dt.date(2026, 11, 30)), dt.date(2026, 12, 5))
        self.assertEqual(run.install_week(dt.date(2026, 12, 5)), dt.date(2026, 12, 5))
        self.assertEqual(run.install_week(dt.date(2026, 11, 29)), dt.date(2026, 12, 5))

    def test_sold_one_week_installed_the_next_lands_in_install_week(self):
        text = self._text([self._rec(**{"Install Date": "12/1/2026"})])
        self.assertIn("Installed 11/29 to 12/05", text)
        self.assertNotIn("Sold", text)
        self.assertIn("INSTALLED", text)

    def test_installed_without_date_gets_own_section(self):
        text = self._text([self._rec()])
        self.assertIn("no install date", text)

    def test_null_dates_blank_and_old_load_without_columns_still_runs(self):
        fields = [f for f, _ in run.COLUMNS]
        row = ["x"] * len(fields)
        row[fields.index("Install Date")] = "NULL"
        out = run.shape(fields, [row])
        self.assertEqual(out[0]["Install Date"], "")
        old = [f for f in fields if f not in run.OPTIONAL_FIELDS]
        out = run.shape(old, [["x"] * len(old)])
        self.assertEqual(out[0]["Cancel Date"], "")

    def test_iso_dates_parse(self):
        self.assertEqual(run._parse_date("2026-12-01 00:00:00"), dt.date(2026, 12, 1))


if __name__ == "__main__":
    unittest.main()
