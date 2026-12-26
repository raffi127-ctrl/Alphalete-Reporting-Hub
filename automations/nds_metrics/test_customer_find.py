"""python -m unittest automations.nds_metrics.test_customer_find"""
import unittest

from automations.nds_metrics import customer_find as CF


class CustomerFind(unittest.TestCase):
    def test_which_box(self):
        self.assertEqual(CF.kind("5550101111"), "Phone Number")
        self.assertEqual(CF.kind("NG123456789"), "SARA Order ID")

    def test_lines_mask_emails_and_drop_blanks(self):
        self.assertEqual(CF.lines_of("  A   B \n\n x jane.doe@example.com y"), ["A B", "x j***@example.com y"])

    def test_line_facts_reads_each_line(self):
        card = ("Tracking Information\n-Line:\n1\nCarrier:\nLine Number:\n555-010-1111\nLine Status:\nShipped\nPhone:\niPhone\n"
                "Ship Date:\n12/21/2026\nTracking Information\n-Line:\n2\nLine Number:\n555-010-2222\nLine Status:\nCancelled\n"
                "Phone:\nGalaxy\nShip Date:\nType:\nport")
        self.assertEqual(CF.line_facts(card), ["Line 1 | 555-010-1111 | Shipped | iPhone | ship date 12/21/2026",
                                               "Line 2 | 555-010-2222 | Cancelled | Galaxy | ship date -"])


if __name__ == "__main__":
    unittest.main()
