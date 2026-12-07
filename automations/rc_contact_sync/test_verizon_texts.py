"""python -m unittest automations.rc_contact_sync.test_verizon_texts"""
import datetime as dt
import unittest

from automations.rc_contact_sync import verizon_texts as V

TODAY = dt.date(2026, 12, 7)


def line(order, **kw):
    base = {"Order #": order, "Customer": "Pat E", "Rep": "Rep One", "Line Status": "Active",
            "Phone #": "", "Approval Date": "", "Activation Date": "", "Cancel Date": "",
            "Notes": "", "Being worked on": ""}
    base.update(kw)
    return base


class PickTargets(unittest.TestCase):
    def pick(self, rows):
        return V.pick_targets(rows, TODAY)

    def test_approved_since_1117_gets_checkin(self):
        t = self.pick([line("1", **{"Approval Date": "11/17/2026", "Phone #": "(555) 010-0001"})])
        self.assertEqual([x["order"] for x in t["checkin"]], ["1"])
        self.assertEqual(t["checkin"][0]["phone"], "5550100001")
        self.assertEqual(t["checkin"][0]["first"], "Pat")
        self.assertEqual(t["activate"], [])

    def test_approved_before_1117_gets_nothing(self):
        t = self.pick([line("1", **{"Approval Date": "11/16/2026", "Phone #": "5550100001"})])
        self.assertEqual(t, {"checkin": [], "activate": []})

    def test_disconnected_only_order_gets_no_checkin(self):
        t = self.pick([line("1", **{"Approval Date": "11/20/2026", "Line Status": "Disconnected"})])
        self.assertEqual(t["checkin"], [])

    def test_activation_without_approval_gets_activate(self):
        t = self.pick([line("2", **{"Activation Date": "12/01/2026", "Phone #": "5550100002"})])
        self.assertEqual([x["order"] for x in t["activate"]], ["2"])

    def test_activation_older_than_35_days_or_cancelled_is_skipped(self):
        t = self.pick([line("3", **{"Activation Date": "10/01/2026"}),
                       line("4", **{"Activation Date": "12/01/2026", "Cancel Date": "12/03/2026"}),
                       line("5", **{"Activation Date": "12/01/2026", "Line Status": "Cancelled"})])
        self.assertEqual(t["activate"], [])

    def test_any_approval_keeps_an_order_off_the_activate_list(self):
        t = self.pick([line("6", **{"Activation Date": "12/01/2026", "Approval Date": "11/01/2026"})])
        self.assertEqual(t["activate"], [])

    def test_hold_and_not_saveable_are_honoured(self):
        t = self.pick([line("7", **{"Approval Date": "11/20/2026", "Notes": "HOLD TEXTS -- x"}),
                       line("8", **{"Approval Date": "11/20/2026", "Being worked on": "Not saveable"})])
        self.assertEqual(t["checkin"], [])

    def test_phone_from_a_live_line_first(self):
        t = self.pick([line("9", **{"Approval Date": "11/20/2026", "Line Status": "Cancelled",
                                    "Phone #": "5550100009"}),
                       line("9", **{"Approval Date": "11/20/2026", "Phone #": "5550100010"})])
        self.assertEqual(t["checkin"][0]["phone"], "5550100010")

    def test_wording(self):
        self.assertEqual(V.KINDS["checkin"].format(first="Pat"),
                         "Hey Pat, this is Taylor with Verizon! Just checking in, "
                         "has everything been good with your service?")
        self.assertIn("help activating them?", V.KINDS["activate"])


if __name__ == "__main__":
    unittest.main()
