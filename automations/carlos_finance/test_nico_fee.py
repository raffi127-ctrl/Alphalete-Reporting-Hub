import datetime as dt
import unittest

from automations.carlos_finance.nico_fee import GROUP, all_from_atef, check, nico_weeks

GOOD = [["Nico's management fee"], [], ["Indeed", "$8,021.51", "$4,010.76"], ["Week ending", "Indeed charged"],
        ["Dec 12, 2026", "$8,021.51"], ["", ""], []]


class NicoFeeTests(unittest.TestCase):
    def test_good_tab(self):
        self.assertEqual(check(GOOD), (5, ""))

    def test_errors_block_the_send(self):
        self.assertTrue(check(GOOD + [["#REF!"]])[1])
        thu, sun = dt.date(2026, 12, 24), dt.date(2026, 12, 27)
        self.assertTrue(check([["Indeed", "$0.00"], ["Week ending"]], thu)[1])
        self.assertEqual(check([["Indeed", "$0.00"], ["Week ending"]], sun)[1], "")
        self.assertTrue(check([["Indeed", "-$5.00"], ["Week ending"]], sun)[1])
        self.assertTrue(check([["Week ending"]])[1])
        self.assertTrue(check([["Indeed", "$5.00"]])[1])
        self.assertTrue(check([])[1])

    def test_bulletin_weeks(self):
        rows = [[" ALL ORG ", " Total Overrides 2026 ", " 12.13.26 ", " 1.3.27 ", " 12.6.26 "],
                [" Nicolas Murrugarra ", "$999.00", "$939.39", "", "$1,661.02"]]
        self.assertEqual(nico_weeks(rows), {dt.date(2026, 12, 13): 939.39, dt.date(2026, 12, 6): 1661.02})
        self.assertEqual(nico_weeks([]), {})

    def test_second_icd_is_noticed(self):
        a = {1: 100.0, 2: 200.0, 3: 300.0}
        self.assertTrue(all_from_atef({1: 326.1, 2: 652.2, 3: 978.3}, a))
        self.assertFalse(all_from_atef({1: 326.1, 2: 652.2, 3: 1500.0}, a))
        self.assertFalse(all_from_atef({1: 5.0}, {}))

    def test_only_carlos_and_nico(self):
        self.assertEqual(GROUP, ["U046G04P5LG", "U047D64M0RW"])


if __name__ == "__main__":
    unittest.main()
