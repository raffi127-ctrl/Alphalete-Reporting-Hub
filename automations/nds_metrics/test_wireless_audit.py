"""wireless_pull.audit_rows: SaraPlus line statuses vs the NDS Order Log (12/13)."""
import unittest

from automations.nds_metrics import wireless_pull as W

HDR = ["Customer", "Wireless Order #", "Line", "Phone #", "Line Status", "Order Date", "Rep"]


def ln(order, no, status, phone="214-555-0001"):
    return {"customer": "Test One", "wireless_order": order, "line_no": no, "line_status": status,
            "device": phone, "order_date": "10/30/2026", "rep": "Rep A"}


class Audit(unittest.TestCase):
    def test_kinds(self):
        rows = [["Test One", "99-1", "1", "214-555-0001", "Active", "10/30/2026", "Rep A"],
                ["Test One", "99-1", "2", "214-555-0002", "Active", "10/30/2026", "Rep A"],
                ["Test One", "99-1", "3", "214-555-0003", "Shipped", "10/30/2026", "Rep A"],
                ["Test One", "99-1", "4", "214-555-0004", "Cancelled", "10/30/2026", "Rep A"]]
        got = W.audit_rows([ln("99-1", "1", "Active", "214-555-0001"),
                            ln("99-1", "2", "Disconnected", "214-555-0002"),
                            ln("99-1", "3", "Delivered", "214-555-0003"),
                            ln("99-1", "4", "Cancelled", "214-555-0004"),
                            ln("99-9", "1", "Disconnected", "214-555-0009")], HDR, rows)
        self.assertEqual([(r[0], r[3]) for r in got], [("missed", "2"), ("changed", "3"), ("not on tab", "1")])

    def test_phone_fallback(self):
        rows = [["Test One", "", "1", "(214) 555-0001", "Active", "10/30/2026", "Rep A"]]
        got = W.audit_rows([ln("99-1", "1", "Disconnected", "214-555-0001")], HDR, rows)
        self.assertEqual(got[0][0], "missed")


if __name__ == "__main__":
    unittest.main()
