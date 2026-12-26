"""python -m unittest automations.nds_metrics.test_customer_find"""
import unittest

from automations.nds_metrics import customer_find as CF


class CustomerFind(unittest.TestCase):
    def test_which_box(self):
        self.assertEqual(CF.kind("5550101111"), "Phone Number")
        self.assertEqual(CF.kind("NG123456789"), "SARA Order ID")

    def test_lines_mask_emails_and_drop_blanks(self):
        self.assertEqual(CF.lines_of("  A   B \n\n x jane.doe@example.com y"), ["A B", "x j***@example.com y"])


if __name__ == "__main__":
    unittest.main()
