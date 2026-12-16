# -*- coding: utf-8 -*-
"""The Verizon rep order log keeps its own layout (Carlos 2026-12-16 changed the NDS one only)."""
import datetime as dt
import unittest

from automations.nds_metrics import rep_order_log as NDS
from automations.verizon_office import rep_order_log as RL

TODAY = dt.date(2026, 12, 16)


def _line(**kw):
    base = {"rep": "Pat Example", "order": "A1", "line": "1", "Customer Name": "Sam T", "Order Date": dt.date(2026, 12, 7),
            "Activation Date": None, "Approval Date": None, "Device": "Phone X 256GB", "Phone Number": "2145550100",
            "Zip Code": "75060", "Plan": "Unlimited Plus", "Status": "Pending", "sold": dt.date(2026, 12, 7),
            "activated": None, "approved": None, "autopay": True, "protect": False, "Tier": "", "Est. Revenue": 285}
    base.update({c: 285 * p / 100.0 for c, p in zip(RL.PAYOUT_COLS, RL.PAYOUT_PCTS)})
    base.update(kw)
    return base


class Layout(unittest.TestCase):
    def test_not_the_nds_heading(self):
        self.assertNotEqual(RL.DEVICE_COL, NDS.DEVICE_COL)
        page = RL.html_for("Pat Example", [_line()], TODAY, 4, "why", {})
        self.assertIn("<th>Device \u00b7 Phone \u00b7 Zip</th><th>Plan</th><th>Tier</th><th>Est. Revenue</th>", page)
        self.assertIn('Phone X 256GB<br><span class="dz">214-555-0100 \u00b7 75060</span>', page)
        self.assertIn(">Unlimited Plus + AutoPay</td>", page)
        self.assertNotIn("Tracking Number", page)


if __name__ == "__main__":
    unittest.main()
