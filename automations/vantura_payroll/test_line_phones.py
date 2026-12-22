"""Line phone in Description Detail (Carlos 2026-12-22)."""
import unittest

from automations.vantura_payroll import line_phones as LP


class LinePhones(unittest.TestCase):
    def test_spe_key_and_phone_format(self):
        self.assertEqual(LP.spe_key("SPE-09660065"), "9660065")
        self.assertEqual(LP.spe_key("9660065"), "9660065")
        self.assertEqual(LP.fmt_phone("(945) 399-3099"), "945-399-3099")
        self.assertEqual(LP.fmt_phone("19453993099"), "945-399-3099")
        self.assertEqual(LP.fmt_phone("12345"), "")

    def test_with_phone_keeps_detail_and_never_doubles(self):
        self.assertEqual(LP.with_phone("", "945-399-3099"), "945-399-3099")
        self.assertEqual(LP.with_phone("4 Threshold", "945-399-3099"), "4 Threshold · 945-399-3099")
        self.assertEqual(LP.with_phone("4 Threshold · 945-399-3099", "945-399-3099"),
                         "4 Threshold · 945-399-3099")
        self.assertEqual(LP.with_phone("4 Threshold", ""), "4 Threshold")

    def test_phone_map_uses_spe_tn_not_tn_type(self):
        hdr = ["Owner & Office", "spe.TN Type", "spe.Name", "spe.TN"]
        rows = [["X", "port", "SPE-00012", "9453993099"], ["X", "port", "SPE-00012", "9453993099"],
                ["X", "new", "SPE-00013", ""]]
        self.assertEqual(LP.phone_map(hdr, rows), {"12": "945-399-3099"})

    def test_phones_for_and_fifo_match(self):
        pmap = {"1": "111-111-1111", "2": "222-222-2222"}
        data = [["SPE-1"], ["SPE-2"], ["SPE-9"]]
        ph = LP.phones_for(data, 0, pmap)
        self.assertEqual(ph, ["111-111-1111", "222-222-2222", ""])
        k = ("cust", "oof", "port line", "res-att-oof", 213.0)
        got = LP.match_rows([k, k, ("x",)], ph, [k, k, ("y",)])
        self.assertEqual(got, ["111-111-1111", "222-222-2222", None])


if __name__ == "__main__":
    unittest.main()
