import unittest

from automations.rc_contact_sync import escalation as E

H = ["Order Date", "Rep", "Line", "Line Status", "Customer", "Device", "Phone #", "Email",
     "DSI #", "Wireless Order #", "BAN"]
ROWS = [
    ["10/24/2026", "Rae Seller", "2", "Active", "Pat Example", "Phone B", "214-555-0102", "pat@example.com", "SPM111", "99-1", "177000001"],
    ["10/24/2026", "Rae Seller", "1", "Active", "Pat Example", "Phone A", "214-555-0101", "", "SPM111", "99-1", "177000001"],
    ["08/01/2026", "Old Rep", "1", "Cancelled", "Pat Example", "Phone Z", "214-555-0199", "", "SPM000", "99-0", "177000000"],
    ["12/01/2026", "Sam Rep", "1", "Active", "Sam Sample", "Phone C", "972-555-0103", "", "NG222", "99-2", "177000002"],
]


class Escalation(unittest.TestCase):
    def test_newest_order_by_name_line_1_first(self):
        lines = E.find_order(H, ROWS, "pat example")
        self.assertEqual([l["line"] for l in lines], ["1", "2"])
        v = E.form_values(lines, reason="Trade-In Issue", text="Trade-in refused")
        self.assertEqual(v["SPM Order Number"], "SPM111")
        self.assertEqual(v["Account Number"], "177000001")
        self.assertEqual(v["Primary Phone Number"], "214-555-0101")
        self.assertEqual(v["Customer Email"], "pat@example.com")     # line 2 had it
        self.assertEqual(v["Origin (Issue reported by...)"], "Customer")
        self.assertEqual(v["I would like to receive email notifications"], "Yes")

    def test_by_any_line_phone(self):
        self.assertEqual(E.find_order(H, ROWS, "(214) 555-0102")[0]["dsi #"], "SPM111")
        self.assertEqual(E.find_order(H, ROWS, "2145550199")[0]["dsi #"], "SPM000")
        self.assertEqual(E.find_order(H, ROWS, "Nobody Here"), [])

    def test_reason_must_be_on_the_form(self):
        self.assertEqual(E.pick_reason("trade-in issue"), "Trade-In Issue")
        self.assertEqual(E.pick_reason("lost / stolen in transit"), "Lost / Stolen in transit")
        self.assertIsNone(E.pick_reason("phone broke"))

    def test_rep_names_are_caught(self):
        lines = E.find_order(H, ROWS, "Pat Example")
        self.assertEqual(E.rep_names_in("Rae told him it was fine", lines), ["Rae Seller"])
        self.assertEqual(E.rep_names_in("The customer was told it was fine", lines), [])


if __name__ == "__main__":
    unittest.main()
