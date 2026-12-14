"""NDS offices' sales on the Sunday/Monday weekly board (Megan 2026-12-14,
after Dana Iverson's board posted "INCOMPLETE: apps not wired (NDS)": "we
shouldn't be posting blank stuff for them").

    python -m unittest automations.weekly_knock_dispositions.test_nds_apps
"""
from __future__ import annotations

import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path

from automations.weekly_knock_dispositions import apps as A
from automations.weekly_knock_dispositions import offices as O

WE = dt.date(2026, 12, 13)          # week ending Sunday 12/13 (Mon 12/7–Sat 12/12)


def _write_d2d(path: Path) -> None:
    rows = [
        ["Owner Name", "Rep", "Product Type", "Monday", "Tuesday",
         "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"],
        ["Dana Iverson", "Ana Fiber", "INTERNET", "1", "", "1", "", "", "", "4"],
        ["Rafael Hidalgo", "Raf Rep", "INTERNET", "2", "", "", "", "", "1", ""],
    ]
    path.write_text("\n".join("\t".join(r) for r in rows), encoding="utf-16")


def _write_nds(path: Path) -> None:
    # 'Thisweekandlast' shape (apps.py): row 0 = week per column, row 1 =
    # headers, owner cell only on its block's first row, with a line break.
    rows = [
        ["", "", "", "12/13/2026", "12/13/2026", "12/13/2026", "12/20/2026",
         "Grand Total"],
        ["Owner & Office ", "Rep Name", "Product Type (Broken Out)",
         "Monday", "Saturday", "Total", "Monday", "Total"],
        ["DANA IVERSON\r[third coast events inc (tx)]", "Total", "Total",
         "6", "3", "9", "5", "14"],
        ["", "Bo Wireless", "WIRELESS", "4", "1", "5", "5", "10"],
        ["", "Bo Wireless", "AIR", "1", "", "1", "", "1"],
        ["", "ana fiber", "AIR", "1", "2", "3", "", "3"],
        ["KHALIL MANSOUR\r[alphalete management group]", "Total", "Total",
         "2", "", "2", "", "2"],
        ["", "Rep K", "WIRELESS", "2", "", "2", "", "2"],
    ]
    with open(path, "w", encoding="utf-16", newline="") as fh:
        csv.writer(fh, delimiter="\t", quotechar='"').writerows(rows)


class Files(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.d2d = Path(self._tmp.name) / "d2d.csv"
        self.nds = Path(self._tmp.name) / "nds.csv"
        _write_d2d(self.d2d)
        _write_nds(self.nds)

    def tearDown(self):
        self._tmp.cleanup()


class OfficeApps(Files):
    NDS_CFG = {"name": "Dana Iverson", "pss_owner": None,
               "nds_owner": "Dana Iverson"}

    def test_an_nds_office_reads_both_workbooks_summed(self):
        apps, status = A.office_apps(self.NDS_CFG, self.d2d, self.nds, {}, WE)
        self.assertEqual(status, A.APPS_OK)
        # NDS Mon–Sat for 12/13 only (next week's 5 is ignored); the D2D
        # fiber sale is added to the same rep, case told apart from nothing.
        self.assertEqual(apps, {"Bo Wireless": 6, "Ana Fiber": 5})

    def test_nds_workbook_down_is_incomplete_but_keeps_what_came_down(self):
        apps, status = A.office_apps(self.NDS_CFG, self.d2d, None, {}, WE)
        self.assertEqual(status, A.APPS_UNAVAILABLE)
        self.assertEqual(apps, {"Ana Fiber": 2})

    def test_d2d_down_is_incomplete_too(self):
        apps, status = A.office_apps(self.NDS_CFG, None, self.nds, {}, WE)
        self.assertEqual(status, A.APPS_UNAVAILABLE)
        self.assertEqual(apps, {"Bo Wireless": 6, "ana fiber": 3})

    def test_both_down_is_blank_never_zero(self):
        self.assertEqual(A.office_apps(self.NDS_CFG, None, None, {}, WE),
                         (None, A.APPS_UNAVAILABLE))

    def test_a_week_the_nds_file_does_not_carry_is_unavailable_not_zero(self):
        apps, status = A.office_apps(self.NDS_CFG, self.d2d, self.nds, {},
                                     dt.date(2026, 11, 29))
        self.assertEqual(status, A.APPS_UNAVAILABLE)

    def test_an_nds_owner_with_no_sales_that_week_is_a_real_zero(self):
        cfg = {"name": "Jose", "pss_owner": None, "nds_owner": "Jose Nobody"}
        self.assertEqual(A.office_apps(cfg, self.d2d, self.nds, {}, WE),
                         ({}, A.APPS_OK))

    def test_d2d_offices_are_unchanged(self):
        cfg = {"name": "Rafael Hidalgo", "pss_owner": "Rafael Hidalgo"}
        self.assertEqual(A.office_apps(cfg, self.d2d, self.nds, {}, WE),
                         ({"Raf Rep": 3}, A.APPS_OK))
        self.assertEqual(A.office_apps(cfg, None, self.nds, {}, WE),
                         (None, A.APPS_UNAVAILABLE))

    def test_b2b_has_no_sales_source_by_design(self):
        cfg = {"name": "Carlos Hidalgo", "pss_owner": None, "b2b": True}
        self.assertEqual(A.office_apps(cfg, self.d2d, self.nds, {}, WE),
                         (None, A.APPS_NONE))

    def test_no_owner_at_all_is_flagged_not_wired(self):
        cfg = {"name": "X", "pss_owner": None, "nds_owner": None}
        self.assertEqual(A.office_apps(cfg, self.d2d, self.nds, {}, WE),
                         (None, A.APPS_UNWIRED))


class MergeApps(unittest.TestCase):
    def test_none_only_when_every_source_is_none(self):
        self.assertIsNone(A.merge_apps(None, None))
        self.assertEqual(A.merge_apps({}, None), {})
        self.assertEqual(A.merge_apps({"A b": 1}, {"a  B": 2}), {"A b": 3})


class Offices(unittest.TestCase):
    def test_every_nds_office_gets_an_nds_owner_and_no_d2d_pss_owner(self):
        from automations.office_metrics import offices as OM
        rows = O.enrolled_offices()
        by_name = {r["name"]: r for r in rows}
        seen_nds = 0
        for key, o in OM.OFFICES.items():
            name = o.knocks_office or o.owner
            if name not in by_name:
                continue
            row = by_name[name]
            nds = bool(getattr(o, "nds", False)) or key in OM.NDS_OFFICES
            if nds:
                seen_nds += 1
                self.assertEqual(row["nds_owner"], o.owner, key)
                # pss_owner stays None: weekly_knocks_focus's tab fallback and
                # run.py's no-data SKIP branch both key on it.
                self.assertIsNone(row["pss_owner"], key)
            else:
                self.assertIsNone(row["nds_owner"], key)
                self.assertEqual(row["pss_owner"], o.owner, key)
        self.assertGreater(seen_nds, 0, "no NDS office on the weekly board?")

    def test_no_enrolled_office_is_left_with_no_sales_source(self):
        for r in O.enrolled_offices():
            self.assertTrue(r.get("pss_owner") or r.get("nds_owner"),
                            r["name"])


if __name__ == "__main__":
    unittest.main()
