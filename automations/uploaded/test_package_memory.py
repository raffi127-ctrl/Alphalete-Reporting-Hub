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
        self.assertEqual(pm.learn(monday), 2)            # id + spm keys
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


if __name__ == "__main__":
    unittest.main()
