"""Expected Fiber Sales math in opt_phase (2026-10-20).

The Focus Report's 'Expected Fiber Sales (120 days, 17wks)' and '... Weekly'
rows are the 2% penetration goal: Total Leads x 2%, and that / 17. The bulk
Fiber crosstab pull was writing its 'Fiber Sales (Fixed)' column (ACTUAL
sales) into Expected instead, so every tab's Weekly came out low. Loom from
the field, 2026-10-20: 143,250 x 2% / 17 = 168.5 -> 169; 62,696 -> 74.

Run:  python -m automations.recruiting_report.test_opt_phase_fiber_expected

3.9-safe — the mini runs Python 3.9.
"""
from __future__ import annotations

import unittest

# Same heavy-dep stubs as the crosstab tests (gspread / patchright).
from automations.recruiting_report import test_opt_phase_crosstab  # noqa: F401
from automations.recruiting_report import opt_phase  # noqa: E402


class ExpectedIsLeadsTimesGoal(unittest.TestCase):
    def test_loom_example_one(self):
        self.assertEqual(opt_phase._fiber_expected(143250), 2865)
        self.assertEqual(opt_phase._fiber_weekly(143250), 169)

    def test_loom_example_two(self):
        self.assertEqual(opt_phase._fiber_weekly("62,696"), 74)

    def test_half_rounds_up_not_to_even(self):
        # 168.5 must be 169 — Python's round() would give 168.
        self.assertEqual(opt_phase._round_half_up(168.5), 169)
        self.assertEqual(opt_phase._round_half_up(2.5), 3)

    def test_zero_and_blank(self):
        self.assertEqual(opt_phase._fiber_weekly(0), 0)
        self.assertIsNone(opt_phase._fiber_weekly(""))


class RafRowsLoom1127(unittest.TestCase):
    """Raf's Loom 2026-11-27: Weekly at 3% / 1.5% / 1% + zip counts."""

    def test_other_goals(self):
        # 123,634 leads (Kash on the Loom): x3%/17 = 218.2, x1.5% = 109.1, x1% = 72.7
        self.assertEqual(opt_phase._fiber_weekly(123634, 0.03), 218)
        self.assertEqual(opt_phase._fiber_weekly(123634, 0.015), 109)
        self.assertEqual(opt_phase._fiber_weekly(123634, 0.01), 73)

    def test_zip_counts(self):
        head = ["Office Lead Penetration (Fixed)", "Account_Owner_Name__c",
                "Customer Zip", "Lead Count", "Expected Fiber Sales (copy)",
                "Total Sales", "Sales Needed", "Days Since Last Sale",
                "Assigned Fiber Lead Penetration"]
        rows = [
            ["1.1%", "Kash Rai", "75126", "100", "2", "0", "2", "4 Days", "0.00%"],
            ["1.1%", "Kash Rai", "75054", "1,483", "30", "8", "22", "4 Days", "0.99%"],
            ["1.1%", "Kash Rai", "75002", "7,360", "147", "120", "27", "1 Days", "1.00%"],
            # same zip twice (one stray lead in another state) counts once
            ["1.1%", "Kash Rai", "75002", "1", "0", "0", "0", "N/A", "0.00%"],
            ["2.0%", "Ozzy Centeno", "53007", "169", "3", "4", "0", "12 Days", "2.37%"],
            ["", "Total", "", "", "", "", "", "", ""],
        ]
        text = "\n".join("\t".join(r) for r in [head] + rows)
        got = opt_phase._fiber_zip_counts(text)
        self.assertEqual(got[opt_phase._norm("Kash Rai")], (3, 2))
        self.assertEqual(got[opt_phase._norm("Ozzy Centeno")], (1, 0))


if __name__ == "__main__":
    unittest.main()
