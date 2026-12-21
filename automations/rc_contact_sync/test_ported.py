import unittest

from automations.rc_contact_sync import ported as P

ACCT = "(214) 555-0100"
L1, L2 = "214-555-0111", "214-555-0122"


class Extra(unittest.TestCase):
    def test_account_phone_not_ported_adds_every_ported_number(self):
        lines = [{"type": "Port", "phone": L1}, {"type": "Port", "phone": L2}]
        self.assertEqual(P.extra_numbers(ACCT, lines), ["2145550111", "2145550122"])

    def test_account_phone_is_one_of_the_ported_numbers_adds_nothing(self):
        lines = [{"type": "Port", "phone": "214-555-0100"}, {"type": "Port", "phone": L2}]
        self.assertEqual(P.extra_numbers(ACCT, lines), [])

    def test_no_port_line_adds_nothing(self):
        self.assertEqual(P.extra_numbers(ACCT, [{"type": "New", "phone": L1}]), [])

    def test_new_lines_on_a_port_order_stay_out(self):
        lines = [{"type": "Port", "phone": L1}, {"type": "New", "phone": L2}]
        self.assertEqual(P.extra_numbers(ACCT, lines), ["2145550111"])

    def test_no_account_phone_or_unreadable_numbers_add_nothing(self):
        self.assertEqual(P.extra_numbers("", [{"type": "Port", "phone": L1}]), [])
        self.assertEqual(P.extra_numbers(ACCT, [{"type": "Port", "phone": "IMEI"}]), [])

    def test_a_number_on_two_lines_is_added_once(self):
        lines = [{"type": "Port", "phone": L1}, {"type": "Port", "phone": L1}]
        self.assertEqual(P.extra_numbers(ACCT, lines), ["2145550111"])


HDR = ["Customer", "Line", "Type", "Phone #", "DSI #", "Wireless Order #"]


def row(line, kind, phone, dsi="NG1", wo="99-1"):
    return ["Pat Example", line, kind, phone, dsi, wo]


class FromTheTab(unittest.TestCase):
    def test_looked_up_by_wireless_order_then_dsi(self):
        by = P.tab_lines(HDR, [row("1", "Port", L1), row("1", "Port", L2, dsi="NG2", wo="")])
        self.assertEqual(P.for_order(ACCT, "99-1", "NG1", by), ["2145550111"])
        self.assertEqual(P.for_order(ACCT, "", "NG2", by), ["2145550122"])
        self.assertEqual(P.for_order(ACCT, "99-9", "NG9", by), [])

    def test_columns_found_by_name_in_any_order(self):
        hdr = list(reversed(HDR))
        by = P.tab_lines(hdr, [list(reversed(row("1", "Port", L1)))])
        self.assertEqual(P.for_order(ACCT, "99-1", "", by), ["2145550111"])


class Group(unittest.TestCase):
    def test_account_then_ported_then_rep_each_once(self):
        rep = "+1 (972) 555-0199"
        self.assertEqual(P.recipients(ACCT, ["2145550111", "2145550100"], rep),
                         [ACCT, "2145550111", rep])

    def test_no_extra_is_the_old_group(self):
        self.assertEqual(P.recipients(ACCT, [], "9725550199"), [ACCT, "9725550199"])


if __name__ == "__main__":
    unittest.main()
