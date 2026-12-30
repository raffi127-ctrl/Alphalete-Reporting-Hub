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

    def test_no_data_dictionary_is_flagged_as_no_sales(self):
        from unittest import mock
        from automations.spectrum_order_log import probe
        flag = []
        with mock.patch.object(probe, "_split_bootstrap", return_value=[{"secondaryInfo": {"x": 1}}]), \
             mock.patch.object(probe, "_tables_from_bootstrap", side_effect=KeyError("dataDictionary")):
            run._table_from(["body"], flag)
        self.assertTrue(flag)

    def test_rows_kept_on_server_is_not_flagged(self):
        # 12/09: week 12/05 came back with a table-less bootstrap, no KeyError.
        from unittest import mock
        from automations.spectrum_order_log import probe
        flag = []
        with mock.patch.object(probe, "_split_bootstrap", return_value=[{"secondaryInfo": {"x": 1}}]), \
             mock.patch.object(probe, "_tables_from_bootstrap", return_value={}):
            self.assertIsNone(run._table_from(["body"], flag))
        self.assertFalse(flag)


class ByDay(unittest.TestCase):
    def test_day_url_both_formats(self):
        w, d = dt.date(2026, 12, 5), dt.date(2026, 11, 29)
        self.assertTrue(run.day_url(w, d).endswith(
            "Sale%20Week=2026-12-05&Sale%20Date=2026-11-29"))
        self.assertTrue(run.day_url(w, d, iso=False).endswith(
            "&Sale%20Date=11%2F29%2F2026"))

    def test_week_days_sun_to_sat_inside_window(self):
        days = run.week_days(dt.date(2026, 12, 5), dt.date(2026, 12, 9))
        self.assertEqual(days[0], dt.date(2026, 11, 29))
        self.assertEqual(days[-1], dt.date(2026, 12, 5))
        self.assertEqual(len(days), 7)
        # the current week stops at yesterday
        self.assertEqual(run.week_days(dt.date(2026, 12, 12), dt.date(2026, 12, 9))[-1],
                         dt.date(2026, 12, 8))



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

class RepTabs(unittest.TestCase):
    """Rep tabs: install date shown (Raf 12/03), sections = pay buckets (SCI call 12/21)."""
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

    def test_rep_tab_sections_are_pay_buckets(self):
        recs = [self._rec(**{"Customer Name": "A", "_pay": ("pay", dt.date(2026, 12, 23))}),
                self._rec(**{"Customer Name": "B", "_pay": ("paid", dt.date(2026, 12, 16))}),
                self._rec(**{"Customer Name": "C", "Status": "Pending", "_pay": ("waiting", None)}),
                self._rec(**{"Customer Name": "D", "Status": "Canceled", "_pay": ("canceled", None)})]
        text = self._text(recs)
        order = [text.index(t) for t in ("To be paid on DD Wed 12/23", "Waiting for usage",
                                         "Paid on DD Wed 12/16", "disconnected (not paid)")]
        self.assertEqual(order, sorted(order))
        self.assertIn("SALE week", text)
        self.assertNotIn("INSTALLED", text)

    def test_usage_and_pending_are_two_sections_on_both_tabs(self):    # Eve 12/22
        import tempfile
        from openpyxl import load_workbook
        recs = [self._rec(**{"Customer Name": "A", "Status": "Pending Usage", "_pay": ("waiting", None)}),
                self._rec(**{"Customer Name": "B", "Usage": "No Usage", "_pay": ("waiting", None)}),
                self._rec(**{"Rep": "Bo Roe", "Customer Name": "C", "Status": "Submitted",
                             "Sale Date": "11/20/2026",
                             "_pay": ("pending", None)}),
                self._rec(**{"Customer Name": "D", "Status": "Pending", "_pay": ("pending", None)})]
        with tempfile.TemporaryDirectory() as d:
            wb = load_workbook(run.to_xlsx(recs, Path(d) / "x.xlsx", dt.date(2026, 12, 22)))
        for tab, n in (("Order Log", 2), ("Ann Lee", 1)):
            cells = [c for row in wb[tab].iter_rows() for c in row if c.value]
            bands = [c for c in cells if "line(s)" in str(c.value)]
            self.assertEqual([str(c.value)[0] for c in bands], ["⏳", "🕐"], tab)
            self.assertEqual(bands[0].fill.fgColor.rgb, "FF7E57C2")
            self.assertIn(f"{n} line(s)", bands[1].value)
            lilac = sorted(c.value for c in cells if c.fill.fgColor.rgb == run.USAGE_FILL)
            self.assertEqual(lilac, ["No Usage", "Pending Usage"], tab)
        # Pending above Submitted, though the Submitted line sold earlier
        names = [c.value for row in wb["Order Log"].iter_rows() for c in row
                 if c.value in ("C", "D")]
        self.assertEqual(names, ["D", "C"])

    def test_no_green_triangles_on_full_and_rep_files(self):    # Eve 12/22
        import tempfile
        import zipfile
        from openpyxl import load_workbook
        from automations.uploaded import order_log_split as ols
        acct = "10007918641340121"
        with tempfile.TemporaryDirectory() as d:
            for pay in (True, False):
                full = run.to_xlsx([self._rec(**{"Account Number": acct})], Path(d) / f"{pay}.xlsx",
                                   dt.date(2026, 12, 22), pay_sections=pay)
                (_, rep), = ols.rep_files(full, Path(d) / str(pay), run.NON_REP_TABS)
                run.hide_text_number_flags(rep)
                for f in (full, rep):
                    with zipfile.ZipFile(f) as z:
                        for n in z.namelist():
                            if n.startswith("xl/worksheets/sheet"):
                                self.assertEqual(z.read(n).count(b"<ignoredErrors>"), 1, n)
                    vals = [c.value for row in load_workbook(f)["Ann Lee"].iter_rows() for c in row]
                    self.assertIn(acct, vals)
            import gc
            gc.collect()     # rep_files leaves a read-only handle; Windows won't delete it

    def test_pay_sections_live_and_install_weeks_still_build(self):
        import tempfile
        from openpyxl import load_workbook
        self.assertTrue(run.PAY_SECTIONS_LIVE)
        with tempfile.TemporaryDirectory() as d:
            p = run.to_xlsx([self._rec(**{"Install Date": "12/1/2026"})], Path(d) / "x.xlsx",
                            dt.date(2026, 12, 3), pay_sections=False)
            ws = load_workbook(p)["Ann Lee"]
            text = " ".join(str(c.value) for row in ws.iter_rows() for c in row if c.value)
        self.assertIn("Installed 11/29 to 12/05", text)

    def test_line_without_pay_section_waits(self):
        self.assertIn("Waiting for usage", self._text([self._rec()]))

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



class FindLines(unittest.TestCase):
    RECS = [{"Rep": "Pat  Doe", "Customer Name": "SAM ROE", "Account Number": "1234567890"},
            {"Rep": "Kim Poe", "Customer Name": "Lee Moe", "Account Number": "999"}]

    def test_account_customer_rep_case_and_spaces(self):
        for n in ("1234567890", "sam roe", "Pat Doe"):
            self.assertEqual([r["Rep"] for r in run.find_lines(self.RECS, [n])], ["Pat  Doe"])

    def test_no_match_and_blank_needle(self):
        self.assertEqual(run.find_lines(self.RECS, ["nobody", "  "]), [])

if __name__ == "__main__":
    unittest.main()


class Crosstab(unittest.TestCase):
    def test_utf16_tab_file_parses(self):
        text = "Index 1\tSale Week\tRep Name\tApp ID\t\n1\t12/5/2026\tIan Rodriguez\t30532212\t\n\n"
        f, rows = run.parse_crosstab(b"\xff\xfe" + text.encode("utf-16-le"))
        self.assertEqual(f[:3], ["Index 1", "Sale Week", "Rep Name"])
        self.assertEqual(rows, [["1", "12/5/2026", "Ian Rodriguez", "30532212", ""]])

    def test_failed_download_falls_back(self):
        from unittest import mock
        with mock.patch("automations.recruiting_report.opt_phase.drive_crosstab_dialog",
                        side_effect=RuntimeError("no dialog")):
            self.assertIsNone(run.crosstab(object(), "u"))
