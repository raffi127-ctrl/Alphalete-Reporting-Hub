import unittest

from automations.nds_metrics import customer_email as E


class EmailColumn(unittest.TestCase):
    GRID = ["Order ID", "Order Date", "Salesperson", "User Name", "ATT UID", "User Email",
            "Badge Number", "Customer Name", "Phone", "Email", "Street Address"]

    def test_customer_email_not_the_reps(self):
        # 11/11: "User Email" (the rep) sits before "Email" (the customer); the
        # first harvest took the first match and put every rep's address on
        # their customers
        self.assertEqual(E._email_column(self.GRID), self.GRID.index("Email"))
        self.assertEqual(E._email_column(["Order ID", "User Email", "Customer E-mail"]), 2)
        self.assertIsNone(E._email_column(["Order ID", "User Email"]))
        self.assertIsNone(E._email_column(["Order ID", "Phone"]))

    def test_row_is_matched_by_its_id_columns_only(self):
        # 11/11: Nelson Guerra's DSI sat in another row's notes and that row's
        # (rep's) address was taken; with id columns present the row must BE the order
        hdr = ["Order ID", "Customer Name", "Order Notes", "Email"]
        ids = E._id_columns(hdr)
        self.assertEqual(ids, [0])
        self.assertEqual(E._row_dsi(["DSI1", "Nelson", "", "n@x.com"], ids, {"DSI1"}), "DSI1")
        self.assertEqual(E._row_dsi(["DSI2", "Other", "see DSI1", "rep@x.com"], ids, {"DSI1"}), "")
        self.assertEqual(E._row_dsi(["x", "Other", "see DSI123456", "rep@x.com"], [], {"DSI123456"}), "DSI123456")

    def test_pick_email_prefers_the_labelled_field(self):
        found = [{"where": "input", "value": "rep@example.com", "label": "Entered by", "id": "a"},
                 {"where": "input", "value": "cust@example.com", "label": "E-mail Address", "id": "b"},
                 {"where": "text", "value": "alphaletegp@gmail.com", "label": "", "id": ""}]
        self.assertEqual(E.pick_email(found, "alphaletegp@gmail.com"), "cust@example.com")
        self.assertEqual(E.pick_email(found[2:], "alphaletegp@gmail.com"), "")

    def test_windows_cover_the_dates_newest_first(self):
        import datetime as dt
        today = dt.date(2026, 11, 11)
        w = E.windows([dt.date(2026, 10, 20), dt.date(2026, 11, 8)], today)
        self.assertEqual(w[0], (dt.date(2026, 11, 5), today))
        self.assertEqual(w[-1][0], dt.date(2026, 10, 20))
        self.assertTrue(all((e - s).days <= 6 for s, e in w))


class PickAddress(unittest.TestCase):
    """12/21: --address reads the customer's address off the card."""

    def test_address_boxes_in_order_no_email(self):
        from automations.nds_metrics import customer_email as E
        fields = [{"label": "First Name", "id": "fn", "value": "Pat"},
                  {"label": "Street Address", "id": "a1", "value": "123 Fake St"},
                  {"label": "Apt / Unit", "id": "a2", "value": "4"},
                  {"label": "City", "id": "c", "value": "Dallas"},
                  {"label": "State", "id": "s", "value": "TX"},
                  {"label": "Zip Code", "id": "z", "value": "75201"},
                  {"label": "E-mail Address", "id": "em", "value": "pat@example.com"}]
        self.assertEqual(E.pick_address(fields), ["Street Address: 123 Fake St", "Apt / Unit: 4",
                                                  "City: Dallas", "State: TX", "Zip Code: 75201"])

    def test_empty_search_boxes_left_out(self):
        from automations.nds_metrics import customer_email as E
        fields = [{"label": "City", "id": "c", "value": "Dallas"},
                  {"label": "Address", "id": "q1", "value": "Street Address"},
                  {"label": "Apt/Suite", "id": "q2", "value": "Apt/Suite"},
                  {"label": "State", "id": "q3", "value": "Select"},
                  {"label": "Zip Code", "id": "q4", "value": "Zip Code"}]
        self.assertEqual(E.pick_address(fields), ["City: Dallas"])

    def test_nothing_address_like(self):
        from automations.nds_metrics import customer_email as E
        self.assertEqual(E.pick_address([{"label": "Phone", "id": "p", "value": "214-555-0101"}]), [])


if __name__ == "__main__":
    unittest.main()
