import json
import unittest

from automations.verizon_office import sale_leads as SL

HEAD = ["Office", "Order #", "Day", "Rep", "Disposition", "Fields JSON", "Field Names",
        "Received At", "Local Time", "Agent"]


def _row(office, order, fields, rep="Diego Chacon", names=None):
    return [office, order, "2026-12-02", rep, "Sale Made - Wireless - %s" % order,
            json.dumps(fields), json.dumps(names or list(fields)), "", "", "lucy-optix-ext/1.0.3"]


class PickTest(unittest.TestCase):
    def test_street_city_state_zip_phone_by_name_pattern(self):
        got = SL.pick({"address1": "123 Main St", "address2": "Apt 4", "city": "DALLAS",
                       "stateCode": "tx", "zipCode": "75201-1234", "phoneNumber": "(214) 555-0100",
                       "customerName": "JANE D", "agent": "Diego Chacon"})
        self.assertEqual(got, {"Address": "123 Main St, Apt 4, Dallas TX", "Zip": "75201", "Phone #": "2145550100"})

    def test_whole_address_in_one_field(self):
        got = SL.pick({"fullAddress": "9 Elm Rd", "zip": "75001"})
        self.assertEqual(got, {"Address": "9 Elm Rd", "Zip": "75001"})

    def test_no_phone_field_means_no_phone(self):
        got = SL.pick({"streetAddress": "9 Elm Rd", "city": "Plano", "state": "TX"})
        self.assertNotIn("Phone #", got)
        self.assertEqual(got["Address"], "9 Elm Rd, Plano TX")

    def test_noise_values_dropped(self):
        self.assertEqual(SL.pick({"address1": "N/A", "phone": "null", "zip": "-"}), {})

    def test_eleven_digit_phone_loses_the_one(self):
        self.assertEqual(SL.pick({"mtn": "12145550100"})["Phone #"], "2145550100")


class ParseTest(unittest.TestCase):
    def test_rows_by_order_for_the_office_only(self):
        vals = [HEAD,
                _row("nicolas", "281630024", {"address1": "1 A St", "city": "Frisco", "state": "TX", "zip": "75034"}),
                _row("someone", "281630025", {"address1": "2 B St", "zip": "75035"}),
                _row("nicolas", "281630026", {"address1": "3 C St"}, rep="Will Bautista")]
        got = SL.parse(vals, "nicolas")
        self.assertEqual(sorted(got), ["281630024", "281630026"])
        self.assertEqual(got["281630024"], {"Address": "1 A St, Frisco TX", "Zip": "75034", "Rep": "Diego Chacon"})
        self.assertEqual(got["281630026"]["Rep"], "Will Bautista")

    def test_header_resolved_and_bad_json_skipped(self):
        shuffled = ["Fields JSON", "Order #", "Office"]
        vals = [shuffled, [json.dumps({"zip": "75001"}), "'281630024", "nicolas"],
                ["{not json", "281630027", "nicolas"]]
        self.assertEqual(SL.parse(vals, "nicolas"), {"281630024": {"Zip": "75001"}})
        self.assertEqual(SL.parse([], "nicolas"), {})
        self.assertEqual(SL.parse([["Something", "Else"]], "nicolas"), {})

    def test_field_names_are_names_only(self):
        vals = [HEAD, _row("nicolas", "1", {"address1": "x"}, names=["agent", "address1", "zipCode"]),
                _row("nicolas", "2", {"address1": "y"}, names=["agent", "phoneNumber"])]
        self.assertEqual(SL.field_names(vals, "nicolas"), ["agent", "address1", "zipCode", "phoneNumber"])


if __name__ == "__main__":
    unittest.main()
