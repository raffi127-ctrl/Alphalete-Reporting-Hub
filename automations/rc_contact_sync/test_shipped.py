import datetime as dt
import unittest

from automations.rc_contact_sync import inbox
from automations.rc_contact_sync import shipped as S

TODAY = dt.date(2026, 12, 17)
HDR = ["Order Date", "Delivered", "Rep", "Line", "Line Status", "Customer", "Device", "DSI #",
       "Wireless Order #", "Shipping Status", "Tracking Number", "Notes", "Being worked on"]
A, B = "386000000001", "1Z1WE1020000000002"


def row(**kw):
    base = {"Order Date": "12/15/2026", "Rep": "Sam Seller", "Line": "1", "Customer": "Pat Example",
            "Device": "iPhone 18 Pro", "Wireless Order #": "99-1", "Shipping Status": "Out for delivery",
            "Tracking Number": A}
    base.update(kw)
    return [base.get(h, "") for h in HDR]


def pick(*rows, sent=None):
    return S.pick_targets(HDR, rows, sent or {}, today=TODAY)


class Picking(unittest.TestCase):
    def test_one_text_per_order_both_packages(self):
        t = pick(row(), row(Line="2"), row(Line="3", **{"Tracking Number": B}))
        self.assertEqual(len(t), 1)
        self.assertEqual((t[0]["numbers"], t[0]["phones"]), ([A, B], 3))

    def test_a_package_is_texted_once_and_a_new_one_again(self):
        sent = {S.sent_key("99-1", A): {}}
        self.assertEqual(pick(row(), sent=sent), [])
        self.assertEqual(pick(row(**{"Tracking Number": A + ", " + B}), sent=sent)[0]["numbers"], [B])

    def test_only_a_package_on_its_way(self):
        for word in ("Delivered Dec 16", "Returning to shipper", "Not shipped yet", "Label Created",
                     "Delivery attempt failed", "Held for pickup", "Not checked", "",
                     "Out for delivery (as of 12/16)", "In transit (as of 12/12)"):
            self.assertEqual(pick(row(**{"Shipping Status": word})), [], word)
        for word in ("Shipped", "In transit (as of 12/16)", "Currently in Arlington, TX", "Delayed"):
            self.assertEqual(len(pick(row(**{"Shipping Status": word}))), 1, word)

    def test_line_status(self):
        for st in ("Active", "Delivered", "Cancelled", "Disconnected", "Returned"):
            self.assertEqual(pick(row(**{"Line Status": st})), [], st)
        # the carrier could not be read, but the feed says it shipped
        self.assertEqual(len(pick(row(**{"Line Status": "Shipped", "Shipping Status": "Not checked"}))), 1)
        self.assertEqual(pick(row(Delivered="12/16/2026")), [])

    def test_no_number_sim_only_or_old(self):
        self.assertEqual(pick(row(**{"Tracking Number": ""})), [])
        self.assertEqual(pick(row(Device="BYOD - Motorola")), [])
        self.assertEqual(pick(row(**{"Order Date": "11/20/2026"})), [])

    def test_new_year(self):
        r = row(**{"Order Date": "12/30/2026", "Shipping Status": "In transit (as of 12/31)"})
        self.assertEqual(len(S.pick_targets(HDR, [r], {}, today=dt.date(2027, 1, 1))), 1)


class Wording(unittest.TestCase):
    def test_english_and_spanish(self):
        one = S.build_text("Pat", [A], 1, "en")
        self.assertTrue(one.startswith("Hey Pat, this is Taylor with AT&T. Your phone shipped already!"))
        self.assertTrue(one.endswith("\n\nTracking Number: " + A))
        self.assertIn("Tracking Numbers: %s, %s" % (A, B), S.build_text("Pat", [A, B], 2, "en"))
        self.assertIn("Sus teléfonos ya fueron enviados", S.build_text("Pat", [A], 2, "es"))

    def test_the_inbox_knows_it_is_ours(self):
        for lang in ("en", "es"):
            for n in (1, 2):
                self.assertIn("rc_shipped_text", inbox.template_of(S.build_text("Pat", [A], n, lang)))

    def test_number_already_texted_by_hand(self):
        self.assertEqual(S.already_told([A, B], [{"subject": "here it is " + A}]), [A])


class AlreadyTexting(unittest.TestCase):
    def _in(self, days_ago, number="+12145550101", direction="Inbound"):
        at = dt.datetime.combine(TODAY - dt.timedelta(days=days_ago), dt.time(12)).astimezone(dt.timezone.utc)
        return {"direction": direction, "from": {"phoneNumber": number},
                "creationTime": at.strftime("%Y-%m-%dT%H:%M:%S.000Z")}

    def test_two_days_back_and_no_further(self):
        for days, want in ((0, "12/17"), (2, "12/15"), (3, "")):
            self.assertEqual(S.texted_us(["2145550101"], [self._in(days)], TODAY), want, days)

    def test_the_newest_text_decides(self):
        self.assertEqual(S.texted_us(["2145550101"], [self._in(1), self._in(9)], TODAY), "12/16")

    def test_only_their_own_texts_count(self):
        msgs = [self._in(0, direction="Outbound"), self._in(0, number="+12145550199")]
        self.assertEqual(S.texted_us(["2145550101"], msgs, TODAY), "")

    def test_any_of_their_numbers(self):
        names = {"2145550101": "Pat Example", "2145550102": "Pat  Example - Line 2", "2145550103": "Pat Examples"}
        self.assertEqual(S.own_numbers("PAT EXAMPLE", "(214) 555-0104", names),
                         ["2145550104", "2145550101", "2145550102"])


if __name__ == "__main__":
    unittest.main()
