"""The AT&T comp grid card (Carlos 2026-12-06: make ours as easy to read as Verizon's)."""
import datetime as dt
import re
import unittest
from unittest import mock

from automations.nds_churn import comp
from automations.nds_churn import comp_grid as CG

MON = dt.date(2026, 12, 7)


class Bands(unittest.TestCase):
    def test_labels_match_the_notice_bands(self):
        for labels, bands in ((CG.NB_30, comp.NONBYOD_0_30), (CG.NB_90, comp.NONBYOD_90),
                              (CG.BY_30, comp.BYOD_0_30), (CG.BY_90, comp.BYOD_90)):
            self.assertEqual([t for _l, t in labels], [t for t, _u in bands])          # best tier first
            for (label, _t), (_t2, upper) in zip(labels, bands):
                if upper is None:
                    self.assertTrue(label.endswith("%+"), label)
                else:
                    self.assertAlmostEqual(float(re.findall(r"[\d.]+", label)[-1]), upper)

    def test_every_grid_cell_is_the_schedule_a_amount(self):
        page = CG.page_html(MON, None)
        for code, (oof, _infp) in list(comp.PAYOUT_NONBYOD.items()) + list(comp.PAYOUT_BYOD.items()):
            self.assertIn("$%d</td>" % oof, page, code)
        self.assertIn(">NON-BYODs<", page)
        self.assertIn(">BYODs<", page)
        self.assertNotIn("Port-in phone", page)


class OfficeChurn(unittest.TestCase):
    def test_paying_now_is_the_notice_and_today_lands_in_its_band(self):
        nb = CG.churn_box(False, (24, 224), MON)
        self.assertEqual((nb["now_code"], nb["now_pay"]), (comp.NOTICE["non_byod"], comp.payout(comp.NOTICE["non_byod"], False)[0]))
        self.assertEqual((nb["rate"], nb["today_90"], nb["today_code"], nb["today_pay"]), ("10.7%", "none yet", "1-3", 163))
        by = CG.churn_box(True, (7, 131), MON)
        self.assertEqual((by["rate"], by["today_code"], by["today_pay"]), ("5.3%", "4-3", 203))
        self.assertTrue(by["notice"].startswith("Churn Notice "))

    def test_once_lines_reach_the_90_day_window_the_notice_tier_is_used(self):
        later = CG.NO_90_DAY_LINES_BEFORE
        with mock.patch.dict(comp.NOTICE, {"non_byod": "3-2"}):
            nb = CG.churn_box(False, (24, 224), later)
        self.assertEqual((nb["today_90"], nb["today_code"]), ("per notice", "1-2"))

    def test_no_numbers_no_today_row(self):
        self.assertIsNone(CG.churn_box(False, None, MON)["rate"])
        self.assertIsNone(CG.churn_box(False, (0, 0), MON)["rate"])
        self.assertIn("not available", CG.page_html(MON, None))

    def test_reads_the_nds_churn_box(self):
        ws = mock.MagicMock()
        ws.get.return_value = [["All Orders", "33", "359"], ["All Wireless", "24", "224"], ["BYODs", "7", "131"],
                               ["Air", "2", "4"], ["Internet", "0", "2"]]
        book = mock.MagicMock()
        book.worksheet.return_value = ws
        with mock.patch("automations.recruiting_report.fill.open_by_key", return_value=book):
            self.assertEqual(CG.office_today(log=lambda *_a: None), {"non_byod": (24, 224), "byod": (7, 131)})
            ws.get.return_value = [["All Wireless", "24", "224"]]
            self.assertIsNone(CG.office_today(log=lambda *_a: None))             # BYODs row missing
        with mock.patch("automations.recruiting_report.fill.open_by_key", side_effect=RuntimeError("quota")):
            self.assertIsNone(CG.office_today(log=lambda *_a: None))


if __name__ == "__main__":
    unittest.main()
