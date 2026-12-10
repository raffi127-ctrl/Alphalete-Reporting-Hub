"""orderlog_lines: read-only, nothing private leaves the machine (Carlos 2026-12-10: "go through the order
log again ... see if you find a correlation with the payout and the activation")."""
import datetime as dt
import unittest

from automations.nds_metrics import orderlog_lines as OL
from automations.nds_metrics.run import Cols

HDR = ["Owner & Office", "Rep", "Customer Name", "CX Address", "Customer Zip Simple", "sp.Generic SSN", "spe.TN",
       "sp.SPM Number", "spe.Name", "sp.Order Date (copy)", "DTR Status", "DTR Active Date", "spe.dtr Posted Date",
       "spe.Status", "Order Status", "Status Date", "cl.DD Date", "Product Type (Broken Out)"]


def row(own="CARLOS HIDALGO TX", dtr="", act="", spe="Active", osx="Pending", dd="", line="SPE-1"):
    return [own, "Rep A", "Jane  Doe", "1 Main St", "75001", "123", "(214) 555-0199", "SPM9", line, "12/3/2026",
            dtr, act, act, spe, osx, "12/4/2026", dd, "WIRELESS"]


class Private(unittest.TestCase):
    def test_nothing_private_goes_out(self):
        got = {h: OL.safe_cell(h, v) for h, v in zip(HDR, row())}
        self.assertEqual((got["CX Address"], got["Customer Zip Simple"], got["sp.Generic SSN"]), ("", "", ""))
        self.assertEqual(got["spe.TN"], "0199")
        self.assertNotIn("DOE", got["Customer Name"].upper())
        self.assertEqual(got["Customer Name"], OL.cust_key("JANE DOE"))        # joins the deposit's spelling
        self.assertNotEqual(got["sp.SPM Number"], "SPM9")
        self.assertEqual(got["DTR Status"], "")
        self.assertEqual(OL.cust_key(""), "")


class History(unittest.TestCase):
    def test_only_changes_are_kept(self):
        h = {}
        cols = Cols(HDR)
        OL.fold(h, dt.date(2026, 12, 4), cols, [row()])
        OL.fold(h, dt.date(2026, 12, 5), cols, [row()])
        OL.fold(h, dt.date(2026, 12, 9), cols, [row(osx="Approved", dd="12/6/2026")])
        self.assertEqual(OL.hist_text(h["SPE-1"]["Order Status"]), "12/04 Pending > 12/09 Approved")
        self.assertEqual(OL.hist_text(h["SPE-1"]["cl.DD Date"]), "12/04 - > 12/09 12/6/2026")
        self.assertEqual(OL.hist_text(h["SPE-1"]["DTR Status"]), "12/04 -")


class Days(unittest.TestCase):
    def test_paid_against_posted(self):
        logs = []
        rows = [row(dtr="Posted", act="12/2/2026", osx="Approved", dd="12/6/2026", line="SPE-1"),
                row(osx="Approved", dd="12/6/2026", line="SPE-2"),
                row(own="SOMEONE ELSE", osx="Approved", dd="12/6/2026", line="SPE-3"),
                row(line="SPE-4")]
        got = OL.day_report("NDS", Cols(HDR), rows, dt.date(2026, 12, 10), log=logs.append)
        self.assertEqual(got["paid_not_posted"], 2)
        text = "\n".join(logs)
        self.assertIn("Wed 12/02=1; newest 2026-12-02", text)
        self.assertIn("12/06: 3 / 1 / 2", text)
        self.assertIn("owners with any: 2 of 2", text)
        self.assertIn("Approved + not posted + paid=2", text)
        self.assertNotIn("Doe", text)


if __name__ == "__main__":
    unittest.main()
