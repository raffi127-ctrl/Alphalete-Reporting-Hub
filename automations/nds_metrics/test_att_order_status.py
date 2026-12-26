import datetime as dt
import unittest

from automations.nds_metrics import att_order_status as A

TODAY = dt.date(2026, 11, 11)
HDR = ["Week Ending", "Rep", "Customer", "Zip", "Email", "Order Date", "DSI #",
       "Wireless Order #", "BAN", "Line", "Type", "Phone #", "Device", "Plan",
       "Line Status", "Ship Date", "Shipping Notes", "Delivered", "Activation Date", "Port Status",
       "Last Updated", "Notes", "Being worked on", "Delivered Message Sent", "Shipping Status"]


def row(**kw):
    base = {h: "" for h in HDR}
    base.update({"Rep": "Jacob Isaiah Ortega", "Customer": "Rajeshkanna Chandrakasan",
                 "Zip": "75063", "Email": "raj@example.com", "Order Date": "10/20/2026",
                 "DSI #": "DSI280405775", "Wireless Order #": "99-717053512695236",
                 "Line": "2", "Line Status": "Shipped", "Ship Date": "10/21/2026", "Phone #": "817-673-3727"})
    base.update(kw)
    return [base[h] for h in HDR]


class StaleOrders(unittest.TestCase):
    def test_shipped_three_days_with_no_delivered_date_is_stale(self):
        out = A.stale_orders(HDR, [row()], today=TODAY, days=3)
        self.assertEqual(len(out), 1)
        o = out[0]
        self.assertEqual((o["order"], o["zip"], o["email"], o["why"]),
                         ("99-717053512695236", "75063", "raj@example.com", ""))
        self.assertEqual(o["lines"][0]["row"], 2)          # sheet row: header is 1

    def test_every_shipped_line_by_default_even_without_a_ship_date(self):
        # 11/11 pm: "whenever something is shipped, you're always checking the
        # status updates once a day" -- no age threshold, no ship date needed
        self.assertEqual(len(A.stale_orders(HDR, [row(**{"Ship Date": "11/09/2026"})], today=TODAY)), 1)
        self.assertEqual(len(A.stale_orders(HDR, [row(**{"Ship Date": ""})], today=TODAY)), 1)
        self.assertEqual(A.stale_orders(HDR, [row(Delivered="10/26/2026")], today=TODAY), [])
        for st in ("Active", "Delivered", "Pending Shipment", "Cancelled", ""):
            self.assertEqual(A.stale_orders(HDR, [row(**{"Line Status": st})], today=TODAY), [], st)
        # with --days 3: exactly 3 days old counts, 2 does not, undated not
        self.assertEqual(len(A.stale_orders(HDR, [row(**{"Ship Date": "11/08/2026"})], today=TODAY, days=3)), 1)
        self.assertEqual(A.stale_orders(HDR, [row(**{"Ship Date": "11/09/2026"})], today=TODAY, days=3), [])
        self.assertEqual(A.stale_orders(HDR, [row(**{"Ship Date": ""})], today=TODAY, days=3), [])

    def test_missing_zip_or_email_is_listed_as_blocked(self):
        out = A.stale_orders(HDR, [row(Email="")], today=TODAY)
        self.assertEqual(out[0]["why"], "no email on the tab")
        out = A.stale_orders(HDR, [row(Zip="", Email="")], today=TODAY)
        self.assertEqual(out[0]["why"], "no zip / email on the tab")

    def test_lines_group_by_order_and_zip_apostrophe_dropped(self):
        rows = [row(Line="2", Zip="'07030"), row(Line="3", Zip="'07030"),
                row(Line="1", **{"Wireless Order #": "99-2", "Customer": "Other"})]
        out = A.stale_orders(HDR, rows, today=TODAY)
        self.assertEqual([o["order"] for o in out], ["99-2", "99-717053512695236"])
        self.assertEqual(out[1]["zip"], "07030")
        self.assertEqual([l["line"] for l in out[1]["lines"]], ["2", "3"])

    def test_lines_carry_the_shipping_notes_cell_not_notes(self):
        out = A.stale_orders(HDR, [row(**{"Shipping Notes": "11/10 AT&T: x", "Notes": "hand note"})], today=TODAY)
        self.assertEqual(out[0]["lines"][0]["notes"], "11/10 AT&T: x")

    def test_header_resolved(self):
        shuffled = list(reversed(HDR))
        r = dict(zip(HDR, row()))
        out = A.stale_orders(shuffled, [[r[h] for h in shuffled]], today=TODAY)
        self.assertEqual(out[0]["customer"], "Rajeshkanna Chandrakasan")


PAGE = """Skip Navigation
Order status
Order 99-717053512695236
Shipped
Your order shipped on Oct 21, 2026 and is on its way.
Estimated delivery: Nov 13, 2026
Carrier: UPS
Tracking number 1Z999AA10123456784
Track your package
Feedback
"""


DETAILS = """Look up another order
Print
My order details
Ordered on:
Tue, Oct 20, 2026
Order:
99-717053512695236
Shipping address:
Sign in to see
Wireless order
Order status
Number of items: 4
Shipped on: Wed, Oct 21, 2026
Ordered
Shipped
Delivered
Shipped
Your order is on the way! Check the tracking info to confirm delivery details.
Line 4: xxx.xxx.4914
Apple iPhone 18 Pro - 256GB - Burgundy
Device protection:Not enrolled | Learn more
FedEx tracking:879024018564
Shop again
Shipped on: Mon, Nov 2, 2026
Your order is on the way! Check the tracking info to confirm delivery details.
Line 1: xxx.xxx.5740
FedEx tracking:879615850332
"""


UPS_PAGE = """My order details
Ordered on:
Mon, Nov 9, 2026
Order:
99-1
Order status
Number of items: 2
Shipped on: Mon, Nov 9, 2026
Ordered
Shipped
Delivered
Shipped
Your order is on the way! Check the tracking info to confirm delivery details.
Line 1: xxx.xxx.1111
UPS tracking:1ZH4K6532936244036
Delivered on: Tue, Nov 10, 2026
Delivered
Your order arrived\u2014it's unboxing time!
Line 2: xxx.xxx.2222
UPS tracking:1Z1WE1020321622114
Cancel my order
"""


# 12/19: line 2 is backordered under "Ordered on:", line 4 is waiting below the
# last number with no head of its own
PART_SHIPPED = """Ordered on:
Wed, Nov 4, 2026
Order:
99-3
Line 2: xxx.xxx.2222
Samsung Galaxy Z Fold8 - 256GB - Cream
Shipped on: Thu, Nov 5, 2026
Your order is on the way! Check the tracking info to confirm delivery details.
Line 1: xxx.xxx.1111
Apple iPhone 18 Pro - 256GB - Black
Line 3: xxx.xxx.3333
FedEx tracking:386000000001
Line 4: xxx.xxx.4444
Apple iPhone 18 Pro - 256GB - Burgundy
"""


class PartShipped(unittest.TestCase):
    FX = ["FedEx 386000000001: Delivered 11/9/2026"]

    def test_a_waiting_line_is_in_no_box(self):
        self.assertEqual(A.waiting_lines(PART_SHIPPED), {"2222", "4444"})
        self.assertEqual(A.shipments(PART_SHIPPED)[0]["lines"], ["1111", "3333"])
        self.assertEqual(A.numbers_for_line(PART_SHIPPED, "214-555-1111"), ["386000000001"])
        self.assertEqual(A.numbers_for_line(PART_SHIPPED, "214-555-2222"), [])
        self.assertEqual(A.numbers_for_line(PART_SHIPPED, "214-555-9999"), ["386000000001"])   # not named: as before
        self.assertEqual(A.waiting_lines(UPS_PAGE), set())
        self.assertEqual(A.waiting_lines("Ordered on:\nWed, Nov 4, 2026\nLine 1: xxx.xxx.1111\n"), set())

    def test_a_number_without_a_shipped_head_is_still_a_package(self):
        page = PART_SHIPPED.replace("Cream\n", "Cream\nUPS tracking:1Z1WE1020000000002\nLine 5: xxx.xxx.5555\n")
        self.assertEqual(A.waiting_lines(page), {"4444", "5555"})
        self.assertEqual(A.numbers_for_line(page, "214-555-2222"), ["1Z1WE1020000000002"])
        self.assertEqual(A.numbers_for_line(page, "214-555-1111"), ["386000000001"])
        fx = self.FX + ["UPS 1Z1WE1020000000002: Returning to Sender"]
        pk, body = A.package_lines(page, TODAY, fx), A.short_text(page, TODAY, fx)
        self.assertEqual(A.status_for_line(body, pk, "214-555-2222"), "Returning to shipper")
        self.assertEqual(A.status_for_line(body, pk, "214-555-1111"), "Delivered Nov 9")
        # the same below another box's number
        page = PART_SHIPPED + "UPS tracking:1Z1WE1020000000002\n"
        self.assertEqual(A.numbers_for_line(page, "214-555-4444"), ["1Z1WE1020000000002"])
        self.assertEqual(A.numbers_for_line(page, "214-555-1111"), ["386000000001"])

    def test_the_note_keeps_the_status_the_next_morning(self):
        pk = A.package_lines(PART_SHIPPED, TODAY, self.FX)
        body = A.short_text(PART_SHIPPED, TODAY, self.FX)
        late = A.note_for_line(body, pk, "214-555-2222", A.waiting_lines(PART_SHIPPED))
        self.assertEqual(late, "11/11: Not shipped yet")
        rows = [row(**{"Shipping Notes": late, "Shipping Status": s}) for s in ("Not shipped yet", "Delivered Nov 10", "")]
        self.assertEqual(A.status_sync(HDR, rows), [{"row": 4, "status": "Not shipped yet"}])

    def test_the_note_puts_the_lines_own_box_first(self):
        fx = ["UPS 1Z1WE1020321622114: Delivered 11/10/2026"]
        pk, body = A.package_lines(UPS_PAGE, TODAY, fx), A.short_text(UPS_PAGE, TODAY, fx)
        self.assertTrue(body.startswith("11/11: Delivered Nov 10"))
        self.assertTrue(A.note_for_line(body, pk, "214-555-1111", set()).startswith("11/11: Shipped Nov 9"))
        self.assertEqual(A.note_for_line(body, pk, "214-555-2222", set()), body)


class LookedUpAgain(unittest.TestCase):
    H = HDR + ["Tracking Number"]

    def _r(self, line, status, word="Delivered Nov 9", number="386000000001"):
        return row(**{"Line": line, "Line Status": status, "Shipping Status": word, "Delivered": ""}) + [number]

    def test_a_phone_that_has_not_left_is_still_looked_up(self):
        rows = [self._r("1", "Shipped"), self._r("2", "Backordered")]
        got = A.stale_orders(self.H, rows, today=TODAY, until_delivered=True)
        self.assertEqual([[l["line"] for l in o["lines"]] for o in got], [["2"]])
        self.assertEqual(A.stale_orders(self.H, rows[:1], today=TODAY, until_delivered=True), [])

    def test_the_box_that_came_is_not_asked_about_again(self):
        rows = [self._r("1", "Shipped"), self._r("2", "Backordered", word="Not shipped yet")]
        self.assertEqual(A.known_delivered(self.H, rows, TODAY),
                         {"386000000001": "FedEx 386000000001: Delivered 11/9/2026"})
        for other in ("In transit", "Delivered Nov 8"):              # lines disagree: ask the carrier
            self.assertEqual(A.known_delivered(self.H, rows + [self._r("3", "Shipped", word=other)], TODAY), {})
        self.assertEqual(A.known_delivered(self.H, [self._r("1", "Shipped", word="Delivered May 14")], TODAY), {})


class ShortCell(unittest.TestCase):
    def test_one_line_per_package_newest_first(self):
        sh = A.shipments(UPS_PAGE)
        self.assertEqual([x["kind"] for x in sh], ["shipped", "delivered"])
        cell = A.short_text(UPS_PAGE, TODAY)
        # UPS is never looked up, so AT&T's word stands and says so; the Nov 10 delivery leads
        self.assertEqual(cell, "11/11: Delivered Nov 10 · UPS …2114 (per AT&T) | Shipped Nov 9, UPS not checked · UPS …4036 (per AT&T)")

    def test_fedex_word_and_date_lead(self):
        # Christopher Cardinal 11/12: AT&T "on the way", FedEx delivered 11/3
        page = "Shipped on: Mon, Nov 2, 2026\nYour order is on the way! Check the tracking info to confirm delivery details.\nLine 1: xxx\nFedEx tracking:879000000001\n"
        cell = A.short_text(page, TODAY, ["FedEx 879000000001: Delivered / Tuesday 11/3/2026 at 2:14 pm / Signed for by: J.DOE"])
        self.assertEqual(cell, "11/11: Delivered Nov 3 · FedEx …0001")
        cell = A.short_text(DETAILS, TODAY, ["FedEx 879024018564: The package couldn't be delivered and is returning to the shipper / Currently in Irving, TX",
                                              "FedEx 879615850332: Your package is still on the way and we\u2019re actively working to get you a new delivery date."])
        self.assertEqual(cell, "11/11: Delayed, shipped Nov 2 · FedEx …0332 | Returning to shipper, could not be delivered · FedEx …8564")

    def test_not_checked_is_said_and_yesterday_survives(self):
        cell = A.short_text(DETAILS, TODAY)
        self.assertEqual(cell, "11/11: Shipped Nov 2, FedEx not checked · FedEx …0332 (per AT&T) | Shipped Oct 21, FedEx not checked · FedEx …8564 (per AT&T)")
        prev = "11/11: Delayed, shipped Nov 2 · FedEx …0332 | Returning to shipper, could not be delivered · FedEx …8564"
        today = "11/12: Shipped Nov 2, FedEx not checked · FedEx …0332 (per AT&T) | Shipped Oct 21, FedEx not checked · FedEx …8564 (per AT&T)"
        self.assertEqual(A.keep_fedex_from(today, prev),
                         "11/12: Delayed, shipped Nov 2 · FedEx …0332 (as of 11/11) | Returning to shipper, could not be delivered · FedEx …8564 (as of 11/11)")
        self.assertEqual(A.keep_fedex_from(today, ""), today)

    def test_no_record_today_does_not_erase_a_real_reading(self):
        prev = "11/11: Delivered Nov 3 · FedEx …8080"
        today = "11/12: Shipped Nov 2, FedEx has no record yet · FedEx …8080"
        self.assertEqual(A.keep_fedex_from(today, prev), "11/12: Delivered Nov 3 · FedEx …8080 (as of 11/11)")
        # but a real reading today replaces a "no record" from yesterday
        self.assertEqual(A.keep_fedex_from("11/12: Delivered Nov 3 · FedEx …8080", today.replace("11/12", "11/11")),
                         "11/12: Delivered Nov 3 · FedEx …8080")

    def test_ordered_only_page(self):
        cell = A.short_text("Ordered on:\nWed, Nov 11, 2026\nOrder:\n99-2\nUPS tracking:1Z1WE1020321622114\n", TODAY)
        self.assertEqual(cell, "11/11: Ordered Nov 11, not shipped yet · UPS …2114")
        self.assertEqual(A.short_text("nothing here", TODAY), "")

    def test_fedex_delivered_read_off_the_page_shape(self):
        # Christopher Cardinal 11/12: FedEx's page = "Delivered" over "Tuesday 11/3/2026 at 2:48 pm"
        page = "Shipped on: Mon, Nov 2, 2026\nYour order is on the way!\nLine 1: xxx\nFedEx tracking:879000000080\n"
        fx = "FedEx 879000000080: Delivered Tuesday 11/3/2026 at 2:48 pm / Signed for by: C.CARDINAL / Irving, TX US"
        self.assertEqual(A.short_text(page, TODAY, [fx]), "11/11: Delivered Nov 3 · FedEx …0080")

    def test_fedex_no_record_is_a_status_not_a_blank(self):
        page = "Shipped on: Mon, Nov 9, 2026\nYour order is on the way!\nLine 1: xxx\nFedEx tracking:879000000300\n"
        cell = A.short_text(page, TODAY, ["FedEx 879000000300: No record at FedEx yet (label not scanned)"])
        self.assertEqual(cell, "11/11: Shipped Nov 9, FedEx has no record yet · FedEx …0300")
        self.assertTrue(A.FEDEX_NOT_FOUND_RE.search("We can\u2019t find that tracking number. Please check with the shipper"))

    def test_shipping_status_per_line(self):
        # AT&T names the lines in each package ("Line 4: xxx.xxx.4914"); the
        # status cell follows the line's own package
        pk = A.package_lines(DETAILS, TODAY, ["FedEx 879024018564: The package couldn't be delivered and is returning to the shipper",
                                               "FedEx 879615850332: Delivered Tuesday 11/10/2026 at 9:02 am"])
        self.assertEqual(A.line_status(pk, "945-233-4914"), "Returning to shipper")   # line 4 rode …8564
        self.assertEqual(A.line_status(pk, "817-296-5740"), "Delivered Nov 10")      # line 1 rode …0332
        self.assertEqual(A.line_status(pk, "000-000-0000"), "Delivered Nov 10")      # unnamed: newest package
        self.assertEqual(A.line_status(A.package_lines(DETAILS, TODAY), "945-233-4914"), "Not checked")
        self.assertEqual(A.line_status([], "x"), "")
        o = A.stale_orders(HDR, [row(**{"Shipping Status": "Delayed"})], today=TODAY)
        self.assertEqual((o[0]["lines"][0]["status"], o[0]["lines"][0]["phone"]), ("Delayed", "817-673-3727"))

    def test_status_follows_the_final_notes_cell(self):
        body = "11/12: Delivered Nov 3 · FedEx …8080 (as of 11/11)"
        self.assertEqual(A.status_from_clause(body.split(": ", 1)[1]), "Delivered Nov 3 (as of 11/11)")
        self.assertEqual(A.status_from_clause("11/03/2026 at 2:48 pm, shipped Nov 2 · FedEx …8080 (as of 11/12)"),
                         "Delivered Nov 3 (as of 11/12)")
        self.assertEqual(A.status_from_clause("Returning to shipper, could not be delivered · FedEx …8564"), "Returning to shipper")
        self.assertEqual(A.status_from_clause("Shipped Nov 9, FedEx has no record yet · FedEx …0300"), "No record yet")
        self.assertEqual(A.status_from_clause("Shipped Nov 9, UPS not checked · UPS …4036 (per AT&T)"), "Not checked")
        self.assertEqual(A.status_from_clause("Ordered Nov 11, not shipped yet · UPS …2114"), "Not shipped yet")
        pk = A.package_lines(DETAILS, TODAY, ["FedEx 879024018564: The package couldn't be delivered and is returning to the shipper",
                                               "FedEx 879615850332: Delivered Tuesday 11/10/2026 at 9:02 am"])
        body = A.short_text(DETAILS, TODAY, ["FedEx 879024018564: The package couldn't be delivered and is returning to the shipper",
                                             "FedEx 879615850332: Delivered Tuesday 11/10/2026 at 9:02 am"])
        self.assertEqual(A.status_for_line(body, pk, "945-233-4914"), "Returning to shipper")
        self.assertEqual(A.status_for_line(body, pk, "817-296-5740"), "Delivered Nov 10")

    def test_status_sync_follows_notes_without_downgrading(self):
        rows = [row(**{"Shipping Notes": "11/11: Delivered Nov 10 (UPS …4810)", "Shipping Status": "", "Line Status": "Active"}),
                row(**{"Shipping Notes": "11/12: Delivered Nov 10 · FedEx …8491", "Shipping Status": "No record yet"}),
                row(**{"Shipping Notes": "11/12: Shipped Oct 31, FedEx has no record yet · FedEx …0260", "Shipping Status": "Delivered Oct 25"}),
                row(**{"Shipping Notes": "", "Shipping Status": ""}),
                row(**{"Shipping Notes": "11/12: In transit, shipped Nov 9 · FedEx …4300", "Shipping Status": "In transit"})]
        fixes = A.status_sync(HDR, rows)
        self.assertEqual(fixes, [{"row": 2, "status": "Delivered Nov 10"}, {"row": 3, "status": "Delivered Nov 10"}])

    def test_status_sync_leaves_a_dated_delivery_alone(self):
        note = "11/09: Out for delivery, shipped Nov 8 \u00b7 FedEx \u20264300"
        rows = [row(**{"Shipping Notes": note, "Shipping Status": "Delivered Nov 10", "Delivered": "11/10/2026"}),
                row(**{"Shipping Notes": note, "Shipping Status": "Delivered Nov 10", "Delivered": ""})]
        self.assertEqual([f["row"] for f in A.status_sync(HDR, rows)], [3])

    def test_fedex_date_forms(self):
        self.assertEqual(A._fedex_date("Delivered / Tuesday 11/3/2026 at 2:14 pm"), "Nov 3")
        self.assertEqual(A._fedex_date("Delivered / November 3, 2026"), "Nov 3")
        self.assertEqual(A._fedex_date("Currently in Irving, TX"), "")


class Summaries(unittest.TestCase):
    def test_real_details_page(self):
        # Rajeshkanna's page, read by hand on 11/11
        s = A.summarize(DETAILS)
        self.assertFalse(s["failed"])
        self.assertIn("Shipped on: Wed, Oct 21, 2026", s["lines"])
        self.assertIn("Your order is on the way! Check the tracking info to confirm delivery details.", s["lines"])
        self.assertEqual(s["trackings"], ["879024018564", "879615850332"])
        self.assertNotIn("Shipped", s["lines"])
        note = A.note_text(s, TODAY, ["FedEx 879024018564: returning to the shipper"])
        self.assertIn("tracking 879024018564; tracking 879615850332; FedEx 879024018564: returning", note)
        self.assertNotIn("FedEx tracking:", note)
        self.assertTrue(A.DETAILS_URL.startswith("https://www.att.com/acctmgmt/order/details?"))


    def test_status_lines_and_tracking(self):
        s = A.summarize(PAGE)
        self.assertFalse(s["failed"])
        self.assertEqual(s["tracking"], "1Z999AA10123456784")
        self.assertIn("Your order shipped on Oct 21, 2026 and is on its way.", s["lines"])
        self.assertIn("Estimated delivery: Nov 13, 2026", s["lines"])
        self.assertNotIn("Feedback", s["lines"])
        note = A.note_text(s, TODAY)
        self.assertTrue(note.startswith("11/11 AT&T: "))
        self.assertTrue(note.endswith("tracking 1Z999AA10123456784"))

    def test_lookup_form_itself_is_not_a_status(self):
        # 11/11: the first live run wrote "Check my status; Confirm the status
        # for orders, claims..." -- the lookup form's own words -- on 4 lines
        form = ("Check my status\nSearch as a guest\nFind an order or claim\nOrder or claim\n"
                "ZIP Code\nStart search\nSign in\nView all my orders or claims\n"
                "Confirm the status for orders, claims, store purchases, and returns.\n")
        s = A.summarize(form)
        self.assertTrue(s["failed"])
        self.assertEqual(s["lines"], [])

    def test_not_found_page_fails(self):
        s = A.summarize("We couldn't find an order with that information. Please try again.")
        self.assertTrue(s["failed"])
        self.assertEqual(s["lines"], [])


class PageOutline(unittest.TestCase):
    def test_a_cancelled_line_or_payment_note_is_shown(self):
        from automations.nds_metrics.att_order_status import page_outline
        page = "Hi there\nOrdered on: Dec 18\niPhone 18 Pro\nThis item was canceled\nPayment needed\nme@example.com cancel"
        self.assertEqual(page_outline(page), ["Ordered on: Dec 18", "iPhone 18 Pro", "This item was canceled", "Payment needed"])


class BlankCustomerHeading(unittest.TestCase):
    def test_only_a_blank_right_after_line_status_is_named(self):
        from automations.nds_metrics.att_order_status import name_blank_customer as n
        self.assertEqual(n(["Line", "Line Status", " ", "Device"]), ["Line", "Line Status", "Customer", "Device"])
        self.assertEqual(n(["Line Status", "Device", ""]), ["Line Status", "Device", ""])
        self.assertEqual(n(["Line Status", "", "Customer"]), ["Line Status", "", "Customer"])


if __name__ == "__main__":
    unittest.main()


class ProbeAnyStatus(unittest.TestCase):
    """11/20: Nelson Martinez's six lines read Pending Shipment while Carlos
    thought the phones had arrived -- the probe looks an order up whatever
    its Line Status says."""

    def test_any_status_picks_a_pending_shipment_order(self):
        import datetime as dt
        hdr = ["Line Status", "Ship Date", "Delivered", "Wireless Order #", "Zip", "Email",
               "Shipping Notes", "Shipping Status", "Customer", "Line", "Phone #", "Rep"]
        rows = [["Pending Shipment", "", "", "99-7", "75040", "a@b.c", "", "", "NELSON M", "1", "206-555-0101", "R"],
                ["Pending Shipment", "", "", "99-7", "75040", "a@b.c", "", "", "NELSON M", "2", "206-555-0102", "R"]]
        self.assertEqual(A.stale_orders(hdr, rows, today=dt.date(2026, 11, 20)), [])
        got = A.stale_orders(hdr, rows, today=dt.date(2026, 11, 20), any_status=True)
        self.assertEqual([(o["order"], len(o["lines"])) for o in got], [("99-7", 2)])


class UntilDelivered(unittest.TestCase):
    """11/27, Carlos: "lets check the status of all orders until they're
    marked delivered. On column Z you need to mark that column with one of
    these Status" -- every line not Delivered yet, whatever its Line Status."""

    def test_open_lines_are_looked_up_until_delivered(self):
        for st in ("Shipped", "Pending Shipment", "Backordered", "BYOD", "Port Approved", ""):
            got = A.stale_orders(HDR, [row(**{"Line Status": st})], today=TODAY, until_delivered=True)
            self.assertEqual(len(got), 1, st)

    def test_active_delivered_cancelled_disconnected_need_no_check(self):
        # "once its active the shipping status doesnt matter ... Cancelled or
        # disconnected same thing"
        for st in ("Active", "Delivered", "Cancelled", "Disconnected", "Returned"):
            self.assertEqual(A.stale_orders(HDR, [row(**{"Line Status": st})], today=TODAY,
                                            until_delivered=True), [], st)

    def test_delivered_status_or_date_stops_the_checks(self):
        self.assertEqual(A.stale_orders(HDR, [row(**{"Shipping Status": "Delivered Nov 9 (as of 11/12)"})],
                                        today=TODAY, until_delivered=True), [])
        self.assertEqual(A.stale_orders(HDR, [row(Delivered="11/09/2026")], today=TODAY, until_delivered=True), [])

    def test_oldest_check_first(self):
        rows = [row(**{"Wireless Order #": "99-B", "Customer": "Pat Newer",
                       "Shipping Notes": "11/10: Shipped Nov 1, on the way"}),
                row(**{"Wireless Order #": "99-C", "Customer": "Pat Older",
                       "Shipping Notes": "11/03: Shipped Nov 1, on the way"}),
                row(**{"Wireless Order #": "99-D", "Customer": "Pat Never", "Line Status": "Pending Shipment"})]
        got = A.stale_orders(HDR, rows, today=TODAY, until_delivered=True)
        self.assertEqual([o["order"] for o in got], ["99-D", "99-C", "99-B"])

    def test_delivered_column_fills_the_status_without_a_lookup(self):
        rows = [row(Delivered="11/25/2026"),
                row(Delivered="11/25/2026", **{"Shipping Status": "Delivered Nov 24"}),
                row()]
        self.assertEqual(A.delivered_from_column(HDR, rows), [{"row": 2, "status": "Delivered Nov 25"}])

    def test_checked_on_reads_the_notes_date(self):
        self.assertEqual(A._checked_on("11/03: Shipped", TODAY), dt.date(2026, 11, 3))
        self.assertEqual(A._checked_on("12/30: Shipped", TODAY), dt.date(2025, 12, 30))
        self.assertEqual(A._checked_on("", TODAY), dt.date.min)


class RememberedNotes(unittest.TestCase):
    """12/10, Carlos: "lets just remove the shipping notes column" -- the
    readings live in a file and are laid over the tab's rows in memory."""

    def test_file_round_trip_and_overlay(self):
        import tempfile
        from pathlib import Path
        from unittest import mock
        hdr = [h for h in HDR if h != "Shipping Notes"]
        full = row(**{"Shipping Notes": "11/10: In transit, shipped Nov 9 · FedEx …4300"})
        bare = [v for h, v in zip(HDR, full) if h != "Shipping Notes"]
        with tempfile.TemporaryDirectory() as d, mock.patch.object(A, "NOTES_FILE", Path(d) / "x" / "n.json"):
            self.assertEqual(A.load_notes(), {})
            A.save_notes(A.notes_on_tab([HDR, full, row(Line="3", **{"Shipping Notes": "typed by a person"})]))
            self.assertEqual(len(A.load_notes()), 1)
            vals = A.with_notes([hdr, bare])
            self.assertEqual(vals[0][-1], "Shipping Notes")
            out = A.stale_orders(vals[0], vals[1:], today=TODAY, until_delivered=True)
            self.assertEqual(out[0]["checked"], dt.date(2026, 11, 10))
            self.assertIn("4300", out[0]["lines"][0]["notes"])
            self.assertEqual(A.with_notes([HDR, full]), [HDR, full])     # a tab that still has the column

    def test_out_for_delivery_and_shipped_have_a_status(self):
        self.assertEqual(A.status_from_clause("Out for delivery, shipped Nov 27 · FedEx …1234"),
                         "Out for delivery")
        self.assertEqual(A.status_from_clause("Shipped Nov 27 · FedEx …1234"), "Shipped")


class FedexRecheck(unittest.TestCase):
    def test_picks_orders_left_on_no_record(self):
        from automations.nds_metrics.att_order_status import needs_fedex_recheck
        self.assertTrue(needs_fedex_recheck({"lines": [
            {"notes": "12/04: Shipped Nov 19, FedEx has no record yet · FedEx …1891", "status": "Shipped"}]}))
        self.assertTrue(needs_fedex_recheck({"lines": [{"notes": "", "status": "No record yet"}]}))
        self.assertFalse(needs_fedex_recheck({"lines": [
            {"notes": "12/04: Delivered Nov 23 · FedEx …5984", "status": "Delivered Nov 23"}]}))


UPS_DELIVERED = """Tracking Details
Tracking No. or Delivery Notice
Delivered check_circle
1Z1WE1000000000001
content_copy
Copy Tracking Number

Saturday, December 05
Left at the Residential
at
3:34 P.M.
Delivered To
IRVING, TX US
"""
UPS_ATTEMPT = """Tracking No. or Delivery Notice
Final Delivery Attempt Made
1Z1WE1000000000002
content_copy
Latest Update

We were unable to deliver your package on our final delivery attempt.

Last Location:

ARLINGTON, TX, United States, 12/05/2026, 1:46 P.M.
Label Created
completed
"""


class UpsReading(unittest.TestCase):
    """12/6: UPS numbers are read on UPS's page (they were skipped, and a
    package UPS had out for delivery kept AT&T's "not shipped yet")."""
    DAY = dt.date(2026, 12, 6)

    def test_delivered_with_date(self):
        got = A.parse_ups(UPS_DELIVERED, "1Z1WE1000000000001", self.DAY)
        self.assertEqual(got, "UPS 1Z1WE1000000000001: Delivered 12/5/2026 / Left at the Residential")

    def test_failed_attempt(self):
        got = A.parse_ups(UPS_ATTEMPT, "1Z1WE1000000000002", self.DAY)
        self.assertTrue(got.startswith("UPS 1Z1WE1000000000002: Final Delivery Attempt Made / We were unable"))
        self.assertIn("Last location ARLINGTON, TX", got)

    def test_blank_page_reads_nothing(self):
        self.assertEqual(A.parse_ups("Tracking Details\n", "1Z1WE1000000000001", self.DAY), "")

    def test_ups_reading_beats_att_not_shipped(self):
        page = "Ordered on:\nWed, Dec 2, 2026\nOrder:\n99-2\nUPS tracking:1Z1WE1000000000001\n"
        ups = A.parse_ups(UPS_DELIVERED, "1Z1WE1000000000001", self.DAY)
        cell = A.short_text(page, self.DAY, [ups])
        self.assertEqual(cell, "12/06: Delivered Dec 5 · UPS …0001")
        self.assertEqual(A.status_for_line(cell, A.package_lines(page, self.DAY, [ups]), "214-555-0101"),
                         "Delivered Dec 5")

    def test_failed_attempt_status(self):
        page = "Shipped on:\nMon, Nov 30, 2026\nUPS tracking:1Z1WE1000000000002\n"
        ups = A.parse_ups(UPS_ATTEMPT, "1Z1WE1000000000002", self.DAY)
        cell = A.short_text(page, self.DAY, [ups])
        self.assertEqual(cell, "12/06: Delivery attempt failed, shipped Nov 30 · UPS …0002")
        self.assertEqual(A.status_from_clause(cell.split(": ", 1)[1]), "Delivery attempt failed")
