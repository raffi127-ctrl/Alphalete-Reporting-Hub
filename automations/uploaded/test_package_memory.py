"""Tableau blanks Package once an internet goes Active (JD, 2026-12-11):
the order log remembers it from the pending pull and puts it back."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
import pandas as pd

from automations.uploaded import package_memory as pm
from automations.uploaded.order_log import _display_package


def _frame(rows):
    return pd.DataFrame(rows, columns=["spe.Name", "sp.SPM Number",
                                       "Product Type (Broken Out)",
                                       "Package", "spe.Status"])


class PackageMemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "mem.json"
        self.p = mock.patch.object(pm, "MEMORY_PATH", self.path)
        self.p.start()

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_scheduled_then_active_gets_package_back(self):
        monday = _frame([["SPE-1", "SPM9", "NEW INTERNET",
                          "Internet 1000 (Fiber 1 GIG)", "Scheduled"]])
        self.assertEqual(pm.learn(monday), 3)   # id, spm+type, order digits
        friday = _frame([["SPE-1", "SPM9", "NEW INTERNET", np.nan, "Active"]])
        self.assertEqual(pm.fill_blanks(friday), 1)
        self.assertEqual(
            _display_package("NEW INTERNET", friday.loc[0, "Package"]),
            "NEW INT 1 GIG")

    def test_spm_fallback_when_view_has_no_line_id(self):
        pm.learn(_frame([["SPE-2", "SPM5", "NEW INTERNET",
                          "Internet 500 (Fiber 500)", "Scheduled"]]))
        later = _frame([[None, "SPM5", "NEW INTERNET", "", "Active"]])
        later = later.drop(columns=["spe.Name"])
        self.assertEqual(pm.fill_blanks(later), 1)
        self.assertEqual(later.loc[0, "Package"], "Internet 500 (Fiber 500)")

    def test_unknown_line_stays_blank(self):
        df = _frame([["SPE-3", "SPM7", "NEW INTERNET", np.nan, "Active"]])
        self.assertEqual(pm.fill_blanks(df), 0)
        self.assertTrue(pd.isna(df.loc[0, "Package"]))

    def test_filled_package_never_overwritten(self):
        pm.learn(_frame([["SPE-4", "SPM1", "NEW INTERNET",
                          "Internet 300 (Fiber 300)", "Scheduled"]]))
        df = _frame([["SPE-4", "SPM1", "NEW INTERNET",
                      "Internet 1000 (Fiber 1 GIG)", "Scheduled"]])
        self.assertEqual(pm.fill_blanks(df), 0)
        self.assertEqual(df.loc[0, "Package"], "Internet 1000 (Fiber 1 GIG)")

    def test_memory_only_grows(self):
        pm.learn(_frame([["SPE-5", "SPM2", "NEW INTERNET", "A", "Scheduled"]]))
        pm.learn(_frame([["SPE-6", "SPM3", "NEW INTERNET", "B", "Scheduled"]]))
        mem = pm.load()
        self.assertIn("id:SPE-5", mem)
        self.assertIn("id:SPE-6", mem)

    def test_saraplus_row_fills_tableau_line_by_order_id(self):
        n = pm.learn_sara_rows([{"Order ID": "288531624", "Phone": "",
                                 "Internet Package": "Internet 1000"}])
        self.assertEqual(n, 1)
        df = _frame([["SPE-9", "SPM288531624", "NEW INTERNET", np.nan,
                      "Active"]])
        self.assertEqual(pm.fill_blanks(df), 1)
        self.assertEqual(df.loc[0, "Package"], "Internet 1000")

    def test_saraplus_row_fills_tableau_line_by_phone(self):
        pm.learn_sara_rows([{"Order ID": "NG-77", "Phone": "(409) 673-7821",
                             "Internet Package": "Internet 500"}])
        df = _frame([["SPE-8", "SPM1", "NEW INTERNET", np.nan, "Active"]])
        df["sp.Customer Phone"] = ["409-673-7821"]
        self.assertEqual(pm.fill_blanks(df), 1)
        self.assertEqual(df.loc[0, "Package"], "Internet 500")

    def test_saraplus_row_without_internet_ignored(self):
        self.assertEqual(pm.learn_sara_rows(
            [{"Order ID": "1", "Phone": "4096737821", "Internet Package": ""}]), 0)


def _old_log(folder, day, channel, rows):
    import datetime as dt
    from openpyxl import Workbook
    wb = Workbook()
    wb.active.title = "Pay Period"
    ws = wb.create_sheet("Some Rep")
    ws.append(["SOME REP"])
    ws.append(["Rep", "Order Date", "SPM Number", "Product Type", "Package"])
    for spm, pt, pk in rows:
        ws.append(["r", dt.datetime(2026, 11, 20), spm, pt, pk])
    out = Path(folder) / day / channel / "reps" / "All"
    out.mkdir(parents=True, exist_ok=True)
    wb.save(out / "Some Rep.xlsx")


class OldLogsTest(unittest.TestCase):
    def test_missing_lines_come_back_from_older_logs(self):
        with tempfile.TemporaryDirectory() as d:
            mem = Path(d) / "mem.json"
            hole = "NEW INT (no package in Tableau)"
            _old_log(d, "2026-12-12", "CSOME", [
                ["SPM1", "NEW INTERNET", hole],
                ["SPM2", "UPGRADE INTERNET", "UPG INT (no package in Tableau)"],
                ["SPM3", "NEW INTERNET", hole],
                ["SPM4", "NEW INTERNET", "NEW INT 300"]])
            _old_log(d, "2026-12-10", "CSOME", [
                ["SPM1", "NEW INTERNET", "NEW INT - nan"]])
            _old_log(d, "2026-12-01", "CSOME", [
                ["SPM1", "NEW INTERNET", "NEW INT 1 GIG"],
                ["SPM2", "UPGRADE INTERNET", "UPG INT - Internet 100"]])
            # another office's log never answers for this one
            _old_log(d, "2026-12-11", "COTHER", [
                ["SPM3", "NEW INTERNET", "NEW INT 500"]])
            got = pm.learn_from_old_logs(Path(d), path=mem)
            self.assertEqual(got["CSOME"], (4, 3, 2))
            later = _frame([[None, "SPM1", "NEW INTERNET", np.nan, "Active"],
                            [None, "SPM2", "UPGRADE INTERNET", np.nan, "Active"],
                            [None, "SPM3", "NEW INTERNET", np.nan, "Active"]])
            self.assertEqual(pm.fill_blanks(later, mem), 2)
            self.assertEqual([_display_package(p, k) for p, k in zip(
                later["Product Type (Broken Out)"], later["Package"])],
                ["NEW INT 1 GIG", "UPG INT - Internet 100",
                 "NEW INT (no package in Tableau)"])



class TableauRelapseAlertTest(unittest.TestCase):
    """Tableau fixed Package 12/14; if it blanks again Eve hears it (12/16)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.p = mock.patch.object(pm, "ALERT_MARK_DIR", Path(self.tmp.name))
        self.p.start()
        self.sent = []

    def tearDown(self):
        self.p.stop()
        self.tmp.cleanup()

    def test_clean_log_says_nothing(self):
        self.assertFalse(pm.warn_if_tableau_blanks(
            "Kash", 0, 0, 616, send=self.sent.append))
        self.assertFalse(pm.warn_if_tableau_blanks(
            "Kash", 2, 1, 616, send=self.sent.append))
        self.assertEqual(self.sent, [])

    def test_relapse_warns_once_a_day(self):
        import datetime as dt
        d = dt.date(2026, 12, 20)
        self.assertTrue(pm.warn_if_tableau_blanks(
            "Kash", 300, 10, 600, today=d, send=self.sent.append))
        self.assertFalse(pm.warn_if_tableau_blanks(
            "Aya", 200, 5, 350, today=d, send=self.sent.append))
        self.assertEqual(len(self.sent), 1)
        self.assertIn("Kash: 310 of 600", self.sent[0])
        self.assertIn("filled 300 from memory", self.sent[0])
        self.assertTrue(pm.warn_if_tableau_blanks(
            "Aya", 200, 5, 350, today=dt.date(2026, 12, 21),
            send=self.sent.append))

    def test_failed_send_never_breaks_the_run(self):
        def boom(_):
            raise RuntimeError("slack down")
        self.assertFalse(pm.warn_if_tableau_blanks("Kash", 50, 0, 600,
                                                   send=boom))


if __name__ == "__main__":
    unittest.main()
