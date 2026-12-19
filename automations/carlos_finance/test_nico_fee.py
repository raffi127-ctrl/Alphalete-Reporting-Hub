import unittest

from automations.carlos_finance.nico_fee import GROUP, check

GOOD = [["Nico's management fee"], [], ["Indeed", "$8,021.51", "$4,010.76"], ["Week ending", "Indeed charged"],
        ["Dec 12, 2026", "$8,021.51"], ["", ""], []]


class NicoFeeTests(unittest.TestCase):
    def test_good_tab(self):
        self.assertEqual(check(GOOD), (5, ""))

    def test_errors_block_the_send(self):
        self.assertTrue(check(GOOD + [["#REF!"]])[1])
        self.assertTrue(check([["Indeed", "$0.00"], ["Week ending"]])[1])
        self.assertTrue(check([["Week ending"]])[1])
        self.assertTrue(check([["Indeed", "$5.00"]])[1])
        self.assertTrue(check([])[1])

    def test_only_carlos_and_nico(self):
        self.assertEqual(GROUP, ["U046G04P5LG", "U047D64M0RW"])


if __name__ == "__main__":
    unittest.main()
