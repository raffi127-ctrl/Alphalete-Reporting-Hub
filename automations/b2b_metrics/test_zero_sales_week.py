"""A week with no sales yet is a proven zero, not a broken picture (Valeria
2026-12-30). Late data or an unknown office must still page."""
import csv
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from automations.b2b_metrics import capture as cap

WED = dt.date(2026, 12, 30)
O = SimpleNamespace(key="valeria", owner="VALERIA TRISTAN")


class ZeroWeek(unittest.TestCase):
    def _run(self, mine, everyone, today=WED):
        col = cap._ORDER_DATE_COL
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "log.csv"
            with open(p, "w", newline="") as fh:
                w = csv.writer(fh)
                w.writerow(["Rep", col])
                w.writerows([["x", v] for v in everyone])
            key = dt.date.today().isoformat()
            with mock.patch.object(cap, "_order_lines",
                                   return_value=[{col: v} for v in mine]), \
                    mock.patch.dict(cap._CSV_ONCE, {key: p}):
                return cap.week_proven_empty(O, Path(d), log=lambda *_: None,
                                             today=today)

    def test_no_sales_this_week_is_proven(self):
        self.assertEqual(self._run(["12/27/2026"], ["12/27/2026", "12/29/2026"]),
                         (dt.date(2026, 12, 28), dt.date(2026, 12, 29)))

    def test_a_sale_this_week_still_pages(self):
        self.assertIsNone(self._run(["12/28/2026"], ["12/29/2026"]))

    def test_late_export_still_pages(self):
        self.assertIsNone(self._run(["12/27/2026"], ["12/28/2026"]))

    def test_office_not_in_the_log_still_pages(self):
        self.assertIsNone(self._run([], ["12/29/2026"]))

    def test_monday_proves_nothing(self):
        self.assertIsNone(self._run(["12/20/2026"], ["12/27/2026"],
                                    today=dt.date(2026, 12, 28)))


if __name__ == "__main__":
    unittest.main()
