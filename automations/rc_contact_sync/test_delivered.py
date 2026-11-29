import datetime as dt
import unittest

from automations.rc_contact_sync import delivered as D

TODAY = dt.date(2026, 10, 29)
HDR = ["Week Ending", "Rep", "Customer", "Order Date", "DSI #", "Wireless Order #", "BAN",
       "Line", "Type", "Device", "Plan", "Line Status", "Ship Date", "Delivered", "Port Status",
       "Last Updated", "Notes", "Being worked on", "Delivered Message Sent"]


def row(**kw):
    base = {"Week Ending": "10/25/2026", "Rep": "Aaron De La Torre", "Customer": "Jerry Jackson",
            "Order Date": "10/24/2026", "DSI #": "DSI1", "Wireless Order #": "99-1", "BAN": "B1",
            "Line": "1", "Type": "Port", "Device": "945-392-8474", "Plan": "AT&T Premium 2.0",
            "Line Status": "Delivered", "Ship Date": "10/26/2026", "Delivered": "10/28/2026",
            "Port Status": "", "Last Updated": "10/29/2026", "Notes": "", "Being worked on": "",
            "Delivered Message Sent": ""}
    base.update(kw)
    return [base[h] for h in HDR]


class PickTargets(unittest.TestCase):
    def test_one_text_per_order_only_delivered_lines(self):
        rows = [row(Line="1"), row(Line="2", **{"Line Status": "Active"}),
                row(Line="3", **{"Line Status": "Shipped", "Delivered": ""}), row(Line="4")]
        t = D.pick_targets(HDR, rows, {}, today=TODAY)
        self.assertEqual(len(t), 1)
        self.assertEqual([l["line"] for l in t[0]["lines"]], ["1", "4"])
        self.assertEqual([l["sheet_row"] for l in t[0]["lines"]], [2, 5])
        self.assertEqual(t[0]["customer"], "Jerry Jackson")

    def test_status_word_not_date_column(self):
        # a Port line whose Delivered DATE is junk but whose status is Active: left alone
        rows = [row(**{"Line Status": "Active", "Delivered": "3/17/2025"})]
        self.assertEqual(D.pick_targets(HDR, rows, {}, today=TODAY), [])
        # and a Delivered status with an empty date still counts
        rows = [row(**{"Line Status": "DELIVERED", "Delivered": ""})]
        self.assertEqual(len(D.pick_targets(HDR, rows, {}, today=TODAY)), 1)

    def test_delivered_date_while_still_on_the_way_triggers(self):
        # 11/9: Georgeatte Mcdonald's port lines carried Delivered 10/31 but the
        # status went Shipped -> Active, never "Delivered" -> no text ever went out
        for status in ("Shipped", "Pending", "Pending Shipment", "Port Approved", ""):
            rows = [row(**{"Line Status": status, "Delivered": "10/28/2026"})]
            t = D.pick_targets(HDR, rows, {}, today=TODAY)
            self.assertEqual(len(t), 1, status)
            self.assertEqual(t[0]["lines"][0]["why"], "date")
        # a status-word hit says so
        t = D.pick_targets(HDR, [row()], {}, today=TODAY)
        self.assertEqual(t[0]["lines"][0]["why"], "status")

    def test_nonsense_delivered_date_is_taken_at_face_value(self):
        # 11/11: Jose Deleon's lines read Delivered 3/17/2025 on a 10/26/2026
        # ship -- Carlos: assume the date you see and text them anyway
        rows = [row(**{"Line Status": "Shipped", "Delivered": "3/17/2025"})]
        t = D.pick_targets(HDR, rows, {}, today=TODAY)
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]["lines"][0]["why"], "date")

    def test_delivered_date_never_fires_on_done_or_junk(self):
        # in use / gone / never shipped: the date alone must not text them
        for status in ("Active", "Disconnected", "Cancelled", "BYOD"):
            rows = [row(**{"Line Status": status, "Delivered": "10/28/2026"})]
            self.assertEqual(D.pick_targets(HDR, rows, {}, today=TODAY), [], status)
        # a date in the future, or no date at all, on a Shipped line
        for d in ("11/2/2026", "", "n/a"):
            rows = [row(**{"Line Status": "Shipped", "Delivered": d})]
            self.assertEqual(D.pick_targets(HDR, rows, {}, today=TODAY), [], d)
        # date-triggered lines still honour column S / state
        rows = [row(**{"Line Status": "Shipped", "Delivered": "10/28/2026",
                       "Delivered Message Sent": "Yes"})]
        self.assertEqual(D.pick_targets(HDR, rows, {}, today=TODAY), [])

    def test_already_sent_skipped_by_column_s_or_state(self):
        rows = [row(Line="1", **{"Delivered Message Sent": "Yes"}), row(Line="2")]
        t = D.pick_targets(HDR, rows, {}, today=TODAY)
        self.assertEqual([l["line"] for l in t[0]["lines"]], ["2"])
        state = {D.line_key("99-1", "2"): {"at": "x"}}
        self.assertEqual(D.pick_targets(HDR, rows, state, today=TODAY), [])

    def test_two_customers_two_targets_grouped_by_order(self):
        rows = [row(), row(Customer="Jose Deleon", **{"Wireless Order #": "99-2", "DSI #": "DSI2"}),
                row(Line="2", Customer="Jose Deleon", **{"Wireless Order #": "99-2", "DSI #": "DSI2"})]
        t = D.pick_targets(HDR, rows, {}, today=TODAY)
        self.assertEqual([x["customer"] for x in t], ["Jerry Jackson", "Jose Deleon"])
        self.assertEqual(len(t[1]["lines"]), 2)

    def test_old_orders_age_out(self):
        rows = [row(**{"Order Date": "09/01/2026"})]
        self.assertEqual(D.pick_targets(HDR, rows, {}, today=TODAY), [])

    def test_header_resolved_not_positional(self):
        shuffled = list(reversed(HDR))
        rows = [[dict(zip(HDR, row()))[h] for h in shuffled]]
        t = D.pick_targets(shuffled, rows, {}, today=TODAY)
        self.assertEqual(t[0]["customer"], "Jerry Jackson")

    def test_missing_column_s_refuses(self):
        hdr = HDR[:-1]
        with self.assertRaises(RuntimeError):
            D.pick_targets(hdr, [row()[:-1]], {}, today=TODAY)


class Phone(unittest.TestCase):
    def test_match_by_wireless_order_then_dsi(self):
        custs = [{"wireless_order": "99-1", "order_id": "DSI1", "phone": "214-555-0001"},
                 {"wireless_order": "", "order_id": "DSI9", "phone": "214-555-0009"}]
        self.assertEqual(D.customer_phone({"wireless_order": "99-1", "dsi": "x"}, custs), "214-555-0001")
        self.assertEqual(D.customer_phone({"wireless_order": "", "dsi": "DSI9"}, custs), "214-555-0009")
        self.assertEqual(D.customer_phone({"wireless_order": "99-7", "dsi": "DSI7"}, custs), "")


class Text(unittest.TestCase):
    def test_done_never_texted_lines_get_no(self):
        rows = [row(Line="1", **{"Line Status": "Active"}),                      # -> No
                row(Line="2", **{"Line Status": "Disconnected"}),                # -> No
                row(Line="3", **{"Line Status": "Cancelled"}),                   # -> No
                row(Line="4", **{"Line Status": "Active", "Delivered Message Sent": "Yes"}),
                row(Line="5", **{"Line Status": "Active", "Delivered Message Sent": "No"}),
                row(Line="6", **{"Line Status": "Shipped"}),                     # still pending
                row(Line="7"),                                                   # Delivered: the Yes path
                row(Line="8", **{"Line Status": "Active"})]                      # texted, mark failed
        state = {D.line_key("99-1", "8"): {"at": "x"}}
        got = D.pick_done_unmarked(HDR, rows, state)
        self.assertEqual([g["line"] for g in got], ["1", "2", "3"])
        self.assertEqual([g["sheet_row"] for g in got], [2, 3, 4])

    def test_spanish_name_gets_spanish_text(self):
        self.assertIs(D.text_for("Yesenia Cordero"), D.TEXT_ES)
        self.assertIs(D.text_for("Thomas Blake"), D.TEXT)
        self.assertTrue(D.TEXT_ES.startswith("¡Hola!"))
        self.assertIn("24 horas", D.TEXT_ES)

    def test_is_carlos_wording(self):
        self.assertTrue(D.TEXT.startswith("Hello! This is Taylor with AT&T. I see that your device(s) have been delivered!"))
        self.assertIn("auto-activate within 24hrs", D.TEXT)
        self.assertIn("don't have the new phone on you when it activates", D.TEXT)   # Carlos 11/9
        self.assertIn("con usted cuando se active", D.TEXT_ES)
        self.assertTrue(D.TEXT.endswith("please let me know!"))



class ByTracking(unittest.TestCase):
    """11/27, Carlos: "lets send it once the tracking number shows delivered or
    once tableau shows delivered. Of course if its already listed as active,
    cancel, or disconencted then they don't need the text"."""
    H = HDR + ["Shipping Status"]

    def r(self, ship, **kw):
        return row(**kw) + [ship]

    def test_tracking_delivered_triggers_before_the_status_catches_up(self):
        rows = [self.r("Delivered Nov 25 (as of 11/27)", **{"Line Status": "Shipped", "Delivered": ""})]
        t = D.pick_targets(self.H, rows, {}, today=TODAY)
        self.assertEqual(len(t), 1)
        self.assertEqual(t[0]["lines"][0]["why"], "tracking")

    def test_no_text_once_active_cancelled_or_disconnected(self):
        for st in ("Active", "Cancelled", "Canceled", "Disconnected"):
            rows = [self.r("Delivered Nov 25", **{"Line Status": st, "Delivered": ""})]
            self.assertEqual(D.pick_targets(self.H, rows, {}, today=TODAY), [], st)

    def test_tracking_not_delivered_waits(self):
        for ship in ("No record yet", "In transit (as of 11/27)", ""):
            rows = [self.r(ship, **{"Line Status": "Shipped", "Delivered": ""})]
            self.assertEqual(D.pick_targets(self.H, rows, {}, today=TODAY), [], ship)

    def test_already_texted_is_never_texted_again(self):
        rows = [self.r("Delivered Nov 25", **{"Line Status": "Shipped", "Delivered": "",
                                              "Delivered Message Sent": "Yes"})]
        self.assertEqual(D.pick_targets(self.H, rows, {}, today=TODAY), [])


if __name__ == "__main__":
    unittest.main()


class Nov29Holds(unittest.TestCase):
    def test_do_not_text_hold_and_not_saveable_are_held(self):
        header = ["Customer", "Line", "Line Status", "Taylor's Notes", "Notes", "Being worked on"]
        rows = [["Pat Example", "1", "Delivered", "", "DO NOT TEXT -- cancelled", ""],
                ["Sam Example", "1", "Delivered", "HOLD TEXTS -- asked about bill", "", ""],
                ["Lee Example", "1", "Delivered", "", "", "Not saveable"],
                ["Kim Example", "1", "Delivered", "11/19 reached out", "", "Yes"]]
        h = D.holds(header, rows)
        self.assertEqual(set(h), {"pat example", "sam example", "lee example"})

